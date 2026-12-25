# Change Log (fork)

Changes on the fork branch `smart-craft-early-game`
(<https://github.com/AidanP771/Idle-Obelisk-Miner-Bot-public>), based on
upstream `main` at `7aec193`. Newest first. Each entry names the commit, what
changed for the user, and how it was verified. Game facts and research behind
the changes are in [DEVELOPMENT_NOTES.md](DEVELOPMENT_NOTES.md); behavior is in
[PROJECT_CONTEXT.md](PROJECT_CONTEXT.md).

Local, unversioned changes (`config/user_workflows.json`,
`config/user_settings.json`) are listed separately because git ignores them.

## 2026-12-26
### The `prestige` preset put the Veinmorpher on auto-fire (branch `runtime`)

- Owner 2026-12-26: "Veinmorpher should definitely not be on. Not only is plenty
  prioritised, exp upgrade threshold is also met. So it should be exp and vein is
  way off." Also, earlier: "Switch off the changing to exp bomb based off the
  buff."
- The active preset had changed from `pets` to `prestige` (`/api/strategy` ->
  `active: prestige`, floor mode still `pets`) when the prestige target was
  raised to 190/220. Every bomb setting tuned on `pets` earlier in the night was
  scoped to that preset and so no longer applied. Three separate causes:
  1. `activities.vein_spend: True` in the `prestige` preset fired the vein-spend
     activity row, which sits ahead of the value order
     (`vein spend: the Veinmorpher is in excess`). Set false live for `prestige`
     via `/api/strategy/field`; the row stopped at once (`climb floor 68`).
  2. `PRESTIGE_BOMB_ORDER` puts the Veinmorpher *second*, ahead of the resource
     bombs, so the value order still chose it (`value order: veinmorph ->
     veinmorph` at floor 68). The preset now uses the `pets` ordering: exp,
     resource excess, veinmorph, destruct.
  3. `EXP_ORDER_DEFAULT` carries `after_exp_gain: 24`, an Exp Gain upgrade gate
     that cannot open: `EXP_GAIN_TARGET 0` makes `buy.decide()` always answer
     `buy_all`, so the `exp_gain` step never runs, `note_exp_gain()` is never
     called, `econ.exp_gain_level()` stays None and `_exp_gate` blocks on the
     unknown level. Set to 0 so the preset's own floor tiers (44, 38 in excess)
     gate the Exp Bomb instead. The owner reports the in-game threshold is met,
     so the gate was blocking on unreadability rather than on the real level.
- Separately, `EXP_BUFF_AUTOFIRE` set false live (registry `LIVE_KEYS`, no
  restart): the 3x Experience buff no longer puts the Exp Bomb on auto-fire
  (`features/policy/autofire.py` `_buff_row`, `features/policy/guards.py` guard 7).
- Verified: 525 tests green (`test_strategy_store`, `test_strategy_api`,
  `test_policy_autofire`, `test_veinmorph`, `test_policy_prestige`,
  `test_policy_activities`, `test_autoplay`). The live effect of the order and
  gate change is not yet confirmed in game - it needs the restart below.

### Buy All runs a second arm+buy pass (branch `runtime`)

- Owner 2026-12-26: "When the workflows run a buy all for upgrades, have them
  send the command twice consecutively. It seems like not all are purchased in
  a single click."
- The existing `clicks: 2` is one buy, not two: the first tap arms the button
  (it turns orange) and the second confirms. So a second full arm+buy cycle was
  added after the first, at both Buy All sites in `config/config_workflows.py`:
  `craft_and_buy` (the periodic buy) and `prestige` (the last buy before the
  gold is wiped).
- Added as a repeated `click_template` step rather than `clicks: 4`, because the
  repeat re-matches the template and so confirms the page is still the Upgrades
  page before tapping again; four blind taps at a remembered point would arm and
  buy regardless of what had moved under them. The second pass is `optional` at
  both sites: the first pass is the one that must land, and a missed bonus pass
  must not fail the workflow.
- The `before_buy_all` / `after_buy_all` gold metrics bracket both passes, so
  `gold_spent_buy_all` now measures the pair.
- Verified: `load_workflow_definitions()` loads both workflows and each shows two
  Buy All taps; 335 tests green (`test_workflow_engine`, `test_workflow_safety`,
  `test_autoplay`, `test_prestige_safety`, `test_config_safety`,
  `test_workflow_auto_seed`). Not yet verified in game that the second pass buys
  anything the first missed - that needs a live gold reading over a few cycles.


### Every two-line contract row label was mis-cut, not just the first (branch `fix/contract-two-line-templates`)

- Owner 2026-12-26: "Do the updated captures for all the contracts."
  Scoring all 19 contract row templates against a fresh capture found four
  below the 0.85 `buy_rows` threshold: `super_crit_chance` 0.667,
  `bomb_damage_per_contract` 0.557, `ultra_crit_chance` 0.665 and
  `base_game_speed` 0.568.
- Two hypotheses were tested and rejected before the right one. Brightness:
  locked rows render dim (text maxes at 102, not 255), but every template is
  cut bright (glyph means 177-192) and 15 of them still match dim rows at
  0.906-0.998, so `TM_CCOEFF_NORMED` absorbs it. Absence: only
  `base_game_speed` was genuinely absent - its 0.568 was a false peak on
  Super Star Spawn Rate's row, so it needs no fix.
- The real split is **line count**. Every failing row has a two-line label
  (`Pickaxe Super / Crit Chance`, `Bomb Damage Per / Contract Complete`,
  `Pickaxe and Bomb / Ultra Crit Chance`); every single-line label matches.
  The game renders the two lines at a different spacing than when the
  templates were cut, so no rigid two-line crop aligns both - the same
  defect already fixed for `pickaxe_damage_per_contract`, present in all
  four two-line rows at once.
- All three are re-cut to their second label line only, excluding the
  variable `+0% > +N%` line. Verified in **both** renderings, which is what
  caught the previous attempt: live 1.000 for each, and against the test
  fixtures 0.973, 0.913 and 0.916. `tests.test_autoplay` and the other
  template-sensitive modules stay green (266 tests).
- Also this session, applied live with no restart (local config, git does
  not track `config/user_settings.json`): `PRESTIGE_HOLD_MAX_MIN` 8 -> 4 ->
  **0**, the owner disabling the prestige buff hold outright.

### Shorter prestige cycles: min_run_s 300 and the buff hold 4 min (branch `tweak/min-run-300`)

- Owner 2026-12-26, confirmed directly: lower `min_run_s`, and lower the
  buff hold too. Evidence was six measured pets cycles. Each prestige buys
  permanent upgrades that speed the next climb, so durations fell
  31.1 -> 15.4 -> 13.1 -> 11.9 min while level-ups above 100 rose
  2.57 -> 6.80/min. Against the 9.9-day run that preceded them: ~300-700x
  the level-ups above 100 per hour and ~120-320x the World 2 upgrade levels
  per hour, which are the owner's actual pet-quest goals (PP/h is not).
- `auto_prestige`'s `prestige_check` step: `min_run_s` 600 -> 300. At 600 the
  floor was about to decide cycle length instead of the level-180 target,
  since runs had reached 11.9 min. A run under 5 min now means the floor is
  binding again and is worth reporting.
- `PRESTIGE_HOLD_MAX_MIN` 8 -> 4, patched live (it is in `LIVE_KEYS`, so no
  restart): a due prestige waited up to 8 min for a 3x Experience or star
  buff, which was the other half of the delay. Recorded in the local config
  table below because git does not track `config/user_settings.json`.
- Not changed, deliberately: `prestige.mode_level` 163 vs `prestige.at_level`
  180 stays as it is. The watcher wakes at 163 and the decision needs 180, so
  every run passes through a band of correct refusals; the owner has been
  told and chose to leave it.
- Measurement caveat worth keeping: the run tracker does **not** discount
  paused time. Run 01:45 ran 20.5 min with 15 of them paused, so its
  4.15 levels/min understates by about 4x. Any run table needs that filter
  or it will mix paused and unpaused durations - which would look exactly
  like a plateau.

### Plenty ahead of the Veinmorpher on pets runs, and the contract template matches both renderings (branch `tweak/pets-plenty-bomb`)

- Owner 2026-12-26: "Why is veinseeker the bomb currently? Set to plenty.
  Plenty is the needed bomb currently, until exp starts." The reason it was
  not: after a prestige the run restarts on World 1, and the
  `Plenty until Exp Gain` row only applies from `WORLD2_FIRST`. Below that
  the inherited `PRESTIGE_BOMB_ORDER` put `resource` last, behind
  `veinmorph`, so an in-excess Veinmorpher (22.6k charges) took the slot:
  `[DECIDE] pets | vein spend floor 3 | veinmorph`.
- The `pets` preset now sets its own `bombs.order`:
  `(exp, resource@excess, veinmorph, destruct)`. Exp stays first, so Plenty
  yields the moment Exp can fire ("until exp starts"), and Plenty in excess
  now outranks the Veinmorpher instead of trailing it. `happybot` extends
  `pets` and inherits it; Exp is first in both, so only the no-Exp case
  changes. `PLENTY_FIRST` cannot do this: `_plenty_first` requires
  `not f.prestige`, so it never applies to a pets run.
- The contract row template is re-cut again, to the second label line only
  (`Contract Complete +1%`). The first fix matched the live game but not the
  stored fixtures - the game renders the row's two label lines at a
  different spacing than when the fixtures were captured, so a two-line
  template can only match one of them (0.697 live with the old file, 0.701
  against the fixture with the new one). The second line is identical in
  both, so a line-2 template scores 1.000 on the live game AND 1.000 on
  `contracts_after_prestige_locked.png` and `contracts_first_row_bought.png`,
  while still scoring 0.521 when the row is genuinely maxed and hidden.
  That restores `tests.test_autoplay` (194 OK), which the two-line fix broke.
- Verified live before this change: the template fix produced the first
  contract purchases in any log - `pickaxe_damage_per_contract (unlock) ->
  tap`, `triple_craft_chance (unlock) -> tap`, `2 purchase(s)`. The ladder
  now stops at `super_crit_chance`, whose template has the same
  bright-vs-grey mismatch and is next.

### Contracts bought nothing: the first row's label template no longer matched (branch `fix/contract-row-template`)

- Owner 2026-12-26: "Contracts purchasing seems to not be occurring."
  Every `contracts_buy` run logged the same pair:
  `buy_rows: 'pickaxe_damage_per_contract_tpl' not shown (maxed, hidden)`
  then `0 purchase(s), 0 scroll(s); stopped: 'triple_craft_chance_tpl'
  locked`. 15 occurrences, no successful contract purchase in any log.
- Read live (agent job, read-only): Contract 1127 with **30,090 points**
  banked, and row 1 "Pickaxe Damage Per Contract Complete" sitting at
  **0/6 for 4 points**. Every row below it read "Need 1 of Previous
  Upgrade", so the whole ladder was locked behind one 4-point purchase.
- The row was on screen; the template scored **0.697** against it, under
  `buy_rows`' 0.85. Same glyphs and brightness, but the live row's two
  label lines sit at a slightly different spacing, so no rigid alignment
  fits both. `hidden_maxed: True` then turned the miss into "maxed", which
  silently skipped the one row that unlocks everything.
- Lowering the threshold cannot fix this and was rejected on measurement:
  the true match is 0.697 while noise peaks from other row templates reach
  0.706 and 0.712 at the same position, so no threshold separates them.
- The template is re-cut from the current rendering, label lines only (the
  variable `+0% > +1126%` line is excluded). It scores **1.000** where the
  row is and <=0.50 elsewhere. Checked against both game states: 1.000 when
  the row is present and buyable, 0.390 when it is genuinely maxed and
  hidden, so `hidden_maxed` still reads correctly.
- No restart needed: `core/vision._load_template_gray` calls
  `core/image_io.read_image` on every match with no cache, so a template
  file change takes effect on the next match.
- Not verified yet: that the next `contracts_buy` run actually buys the row
  and unlocks the ladder. `super_crit_chance_tpl` also scores below
  threshold (0.667) but only because that row is greyed while locked; it
  should match once it unlocks, and is being watched rather than changed.

### Star chasing parked on maxed stars, because a star's level was read as run data (branch `fix/star-maxed-permanent`)

- Owner 2026-12-26: "Look into star tracking behaviour. Seems to be chasing a
  maxed out star. There is only 1 new star to be tracked." Correct on both
  counts. Floor 41 carried Cancer at 21/21 and the bot parked on it at
  02:31:14 (`[DECIDE] pets | star park floor 41`); of the fourteen stars only
  Orion (level 2 of 21) still had levels to gain.
- Cause: `zodiac.maxed_signs()` and `cap_bonus()` read the star levels through
  `game_data.export_with_mtime()`, and `export()` withholds any export taken
  before the last prestige (owner 2026-12-19: data from before it counts as
  missing). That rule is right for run values and wrong for a star's level,
  which a prestige does not reset. With the export withheld, `maxed_signs()`
  returned an empty set, `pick_sign()` filtered nothing, and every star floor
  looked worth parking on.
- A latent trap that the prestige work made permanent: the export is hourly
  and the pets runs to level 180 prestige every 15-30 minutes, so the filter
  was off for most of every run. Before those runs the account went 9.9 days
  without a prestige and the filter always worked. Confirmed against the live
  00:50 export and the 02:25:50 prestige: `maxed_signs()` empty, while the
  permanent read named all thirteen maxed signs and left only Orion.
- `levels()` and `cap_bonus()` now read through the new
  `game_data.export_permanent()`, which counts a pre-prestige export. Star
  *buying* was never affected: `features/star_levels.py` already read
  `permanent_levels()`, which is why it kept collecting for Orion correctly
  throughout. Those two functions stay as the names that feature reads, now
  thin wrappers, so the two paths can no longer disagree.
- `web/resources.py` shows star levels from the same reader, so the dashboard
  stops blanking them after every prestige as well.
- Verified: `tests/test_zodiac.py` gains `PreviousRunsExportTest`, which
  writes the real 00:50 array behind a pre-prestige export and asserts the
  thirteen are maxed, floor 41 is skipped and Orion's floor 67 is taken. It
  fails without the change (`sign_maxed(41)` returns False, 2 failures and 1
  error). `tools/run_tests.sh tests.test_zodiac tests.test_game_data
  tests.test_star_levels` (90 tests) and ten further files covering floors,
  targets, archaeology and resources (436 tests) are green.
- Not verified yet: that the live bot stops parking on maxed floors. It needs
  the deploy, and then a run where a star floor and an Orion floor are both in
  reach.

### Archaeology: the accrual tick defers while the game is resetting after a prestige (branch `fix/arch-prestige-guard`)

- Live 2026-12-26 both timer ticks landed in the seconds after a prestige and
  neither did its job: 00:18:24 came 18 s after one, completed, but read both
  fragment balances as `'?'`; 00:49:26 came 14 s after one and failed with
  "Archaeology Upgrades list did not show". A prestige resets the game to
  floor 1 and the menus are not reachable while it happens.
- New, because the account had not prestiged for 9.9 days: a 1800 s timer
  never collided with anything. Pets prestige cycles are now 21-31 minutes,
  close enough to 30 that the tick keeps landing just after one. The automator
  found it from the timings and it is their prestige work that created the
  conditions.
- `due()` now defers for `PRESTIGE_QUIET_S` (150 s) after
  `run_tracker.prestiged_at()`. The check sits **before** the accrual checks,
  because "no run yet" and "the plan changed" return True unconditionally -
  the 00:49 tick was due on "the plan changed" and walked straight into a
  resetting game, so a guard placed after them would have left that path open.
- A manual Run is unaffected: the step only consults `due()` on the timer
  path, so an operator asking explicitly still goes ahead.
- `since_prestige()` returns None - "no reason to wait", never "wait" - when
  no prestige has been seen or `run_tracker` cannot answer, so a fresh install
  or an unreadable run state can never hold the plan for ever.
- A future `prestiged_at` is unanswerable too, and that was a real bug the
  review found: the elapsed time was clamped with `max(0.0, ...)`, which
  turned a negative into "a prestige 0 seconds ago" and deferred - failing
  **closed** on nonsense, the opposite of this guard's contract. Clock skew
  or a restored run state would have held the tick back with nothing to
  explain why. It now returns None.
- The guard's ordering gave every existing `due()` test a new dependency on
  machine state, because `due()` now consults `run_tracker.prestiged_at()`
  on every path including the two unconditional ones. CI cannot see it: a
  runner has no `temp/run_tracker.json`, so the real tracker answers 0.0 and
  an unpatched call looks patched. On the live saturn checkout, which is also
  a development host, four tests went red with no obvious cause. `DueTests`
  and `ApiTests` now patch `prestiged_at` in `setUp`, at class level so a new
  test cannot acquire the dependency by forgetting.
- Verified: 80 tests in `tests/test_arch_plan.py`, five new, 113 with
  `test_archaeology`, green **both** with and without a real
  `temp/run_tracker.json` in place - the second condition is the one CI runs
  and the first is the one that found this. Two of the new tests fail with
  the guard removed, including the one that pins the ordering against a
  changed plan.

## 2026-12-26

### Agent jobs are the advice now, not a pause (docs only)

- Owner 2026-12-26: "Replace the advice to using this mechanic as needed for
  information."
- Every place that told an agent to pause the bot in order to *look* at a
  screen now points at an agent job first: `AGENTS.md` (the live-checks rule
  agents read before touching the bot), `docs/PROJECT_CONTEXT.md` (feature
  list and the verification guidance), `docs/DEVELOPMENT_NOTES.md` (the
  verification methods list, where a pause is now named as the last resort
  rather than the first move), `docs/ARCHAEOLOGY.md` (the optimizer re-run
  recipe, which told the reader to pause and send adb taps at coordinates;
  it now runs `arch_read` through a job, or asks for the screens with
  `look archaeology --tap ...`), and `docs/GRPC_MODE.md` (where pausing was
  advised only because scrcpy clicks are dropped during a gRPC touch).
- Left alone on purpose: the places where a pause is the right answer anyway
  (a rollback, a deploy, the restart script), and the dated records of
  readings that were taken with the bot paused, which are history and not
  advice.
- `docs/PROJECT_CONTEXT.md` also gained an "Agent jobs" entry in the feature
  list, which it was missing.
- Review (CodeRabbit on PR #176) found the Archaeology recipe disagreeing with
  itself, which predates this change: steps 4-6 ran the optimizer on the
  hand-edited profile block while step 2 said the read file was what it used,
  and nothing told the reader to check that the read job had actually
  succeeded (`--from-game` loads the previous read without noticing). The
  steps now pass `--from-game`, step 3 covers only what a read cannot see
  (`CARDS`, `AXOLOTL`, `BLOCK_BONKER`, `ARCH_ABILITY_CARD`), and step 2 says
  to check the job said `done` first. Verified against the tool by running
  `--from-game check` on saturn: it prints `profile from <path>` and
  `profile read <timestamp> (game): ...`, which is the line the recipe now
  tells the reader to check.

## 2026-12-25

### A target held the prestige after its workflow was switched off (branch `fix/target-hold-toggle`)

- The owner switched the pets prestige on. Auto-Prestige fired on every
  timer tick and every `prestige_level` watcher hit, and refused all of
  them: `[WF] prestige_check: held - targeted upgrade
  workshop_w3_morph_chance`, about 40 refusals an hour from 23:04, with
  `target_upgrade` and `build_targets` both switched off in the dashboard.
- `target_queue.workflows_running_it()` read the `build_targets` step's own
  `_disabled` flag and never the workflow's `enabled` toggle, although its
  docstring and `targets._still_wanted`'s both say "switched off" means
  either. So `targets.restore_after_restart()` republished
  `state.target_hold` from `temp/targets.json` at the 23:01 restart, and
  `workflows._step_prestige_check` reads that in-memory hold *before*
  `_saved_target_enabled()`, the one function that did apply the toggle.
- The rule now lives in `workflows_running_it()` alone: a workflow counts
  only while its step is enabled *and* its toggle is on.
  `_saved_target_enabled()` drops its duplicate check. An empty runtime
  registry still means "the engine has not started", not "everything is
  off", so a cold start never disarms a target that is still wanted.
- Verified: 194 tests in `test_build_targets`, `test_upgrade_targets` and
  `test_targets`, plus 384 in `test_prestige_safety`, `test_prestige_hold`,
  `test_policy_prestige`, `test_veinmorph`, `test_autoplay`,
  `test_workflow_engine` and `test_registry`. With the two source files
  reverted the new tests fail with the live symptom
  (`AssertionError: 'omega_crit' != ''`, the hold republished). Not yet
  verified in game: that the first prestige after the restart runs its
  Craft All / Sell All / Buy All / drone-point chain cleanly.

### Archaeology: a locked row in the Upgrades list aborted the run (branch `fix/arch-locked-row`)

- Live 2026-12-25 23:08 the plan run came back `aborted: KeyError: 'row'`
  and bought nothing. `features/archaeology.read_rows` appends a locked row
  as `{"top", "locked_stage", "text"}` with **no `row` key at all**, and
  both passes of `features/arch_actions` indexed `r["row"]` directly, so any
  frame holding a wholly visible locked row raised `KeyError`.
- It had been latent through every earlier run, including the 14 levels
  bought at 21:22, because the buying walk stops as soon as the allowance is
  spent: row 36 was the last planned row and was affordable, so the walk
  ended there and never scrolled to the locked row below. At 23:08 row 36
  sat at 12/20 with 2.68 mythic, got no allowance, and the walk ran to the
  bottom of the list for the first time. The owner's own buying is what
  unmasked it.
- Both call sites now ask with `r.get("row")` and skip a row without one. An
  unidentified row (`row` is None) is skipped explicitly too, rather than
  relying on `None not in allowance`.
- The stat half of that run was unaffected and did its work: Agility 8 -> 13
  in 5 verified taps, no failures.
- Verified: 75 tests in `tests/test_arch_plan.py`, two new. `FakeList` can
  now put a locked row and unidentified rows in the list, the way the real
  reader does. **Both new tests fail with the fix reverted and pass with it**,
  so they exercise the change and not the fixture.

### Archaeology: the buy press that works, the plan order that binds, the timer on (branch `fix/arch-ladder`)

- The first live plan run (2026-12-25 20:21) bought nothing: a lit button,
  222 epic against a cost of 19, the tap 3 px from the button centre, and
  "a tap at level 5 changed nothing". PR 166 added a 320 ms retry to find
  out why. The 21:16 run answered it:
  `temp/archaeology/apply_frames/20261225_211639/note.json` reads "row 22:
  the 320 ms press bought level 6 after the normal one did not". The
  Archaeology buy buttons do not take the adb minimum press (100 ms), so
  `BUY_HOLD_MS` 320 is now the **first** press and `BUY_RETRY_HOLD_MS` 640
  the retry. No level now pays for a press that cannot work. The stat +/-
  buttons are not affected: the 21:34 run moved a point on one plain press.
- The plan's order did not bind. `allocate()` handed out the run budget in
  plan order but nothing reserved the fragments, and the buying pass walks
  the list top to bottom, so in the 21:22 run row 20 (last in the plan)
  spent 230 of the 308 epic on one level of Flat Damage and row 21, which
  the plan put ahead of it and which would have **maxed** a +3% Exp / +2%
  Fragment row for 160, was recorded "cost not affordable". `allocate()` now
  also reserves the fragments in plan order, from the plan's own cost
  estimates and the balances the header was just read for. The lit button is
  still the only thing that spends, so a high estimate only delays a row to
  a later run and a low one only returns the old behaviour.
- The accrual gate could not see mythic or gems. `features/archaeology`
  names the fifth tier `slot5`, so `next_due()`'s `balances[currency]` read
  0 for a mythic row and the gate believed one could never be afforded; the
  income rates were keyed the same way and never matched either. New
  `BALANCE_KEYS` and `have()` map the plan's currency names to the header's
  keys, and return None (unknown, not zero) for gems, which the Archaeology
  header does not show.
- `arch_apply` is `enabled_default` **True**. The owner asked for the
  accrual mode on 2026-12-25 ("On demand + accrual check", "Arm fully") and
  it was shipped off only until a live buy was proven. The step is still
  inert while the plan is switched off, or while it has **neither** buys nor
  a stat split — which is how it ships, so the switch alone changes nothing.
  A plan with no buys but a split set is not inert: it still sets the split.
- Verified: 72 tests in `tests/test_arch_plan.py` (4 new, covering the
  reservation, the purse-limited allowance, the mythic slot and an unknown
  purse), 128 across `test_arch_plan`, `test_config_safety` and
  `test_archaeology`. Live before the change: 14 levels bought with no
  failures (rows 20 23->24, 22 6->9, 28 10->11, 29 0->3, 30 0->3, 36 3->6)
  and Luck 24->25, highest stage 31 -> 32. **Not verified**: the reservation
  and the single-press path have not yet run in game.
- Still open: the two rows that appeared at stages 28 and 30 ("Super Crit
  Chance +0.35%, Ultra Crit Chance +1%" and "Exp Mod Gain +0.10x, Exp Mod
  Chance +0.10%", both 0/20) have no entry in `features/archaeology.ROWS`,
  so every read since 21:21 is `complete: False` with 13 rows left
  unidentified and a plan cannot name them. Their engine row numbers come
  from the game wiki, which now answers HTTP 402, so they were not guessed.

### A close is confirmed instead of assumed, and the three poll loops become one (branch `fix/close-and-confirm`)

Owner: "Consolidate and fix close." Three incidents over 2026-12-24/25 shared a
cause: the currency panel's close (PR #160), `event_collect`'s close (PR #167)
and the star sign read (PR #168).

- The defect was not "it judged one frame". Every site already polled. The
  close steps use the workflow engine's `settle`, which is documented as read
  only: it polls a condition, logs `not seen ... (continuing)` and carries on.
  So on 2026-12-25 at 20:33:35 an `event_collect` run tapped the menu X at
  score 0.985, **logged that the page was still open**, then looked for the
  Event button behind the still-open menu (score 0.228) and collected nothing.
  The frames were never the gap; the result of looking was thrown away.
  `_settle_after` literally calls `_settle_wait(...)` and discards its bool.
- Change 1, the close now expects rather than settles. `_close_click` uses the
  engine's `expect` contract, which already does the right thing and needed no
  new machinery: it re-locates the template on a fresh frame and taps again
  (`expect_retries` 1), then fails the step and files a flight-recorder
  incident. The timeout is the old settle timeout, so a close that works is no
  slower except for the coarser poll (`EXPECT_POLL_S` 0.3 vs `SETTLE_POLL_S`
  0.1). Measured before changing it: of 63 close settles in a 1.5 h log, 59
  settled and **4 did not**, and those 4 were the only settle failures of any
  condition in the whole log. So the retry costs about four extra taps, and
  buys the frames that explain them.
- Change 2, `features/ui_nav.close_and_confirm` is the shared close: tap, poll
  with `core.poll.poll_frames` until the thing is gone, retry, and **return
  the outcome** rather than let the caller infer it. The point is not a shared
  way to look but a shared decision about what to do when the predicate never
  becomes true. `features/currency_panel._close_panel` now uses it, so its
  close is retried where before it tapped once and read whatever the next
  frame said.
- Change 3, the duplicate poll loops. `core.poll.poll_frames` is the canonical
  helper; `features/currency_panel._wait_frame` was a second hand-rolled copy.
  They were **not** redundant: `_wait_frame` judged the first frame before any
  sleep ("is the tab selected yet"), while `poll_frames` sleeps first (correct
  after a tap, since a frame taken in the same instant shows the screen before
  it). Collapsing them onto either default would have been a regression, so
  `poll_frames` gained `check_first` and `_wait_frame` is now a wrapper. Every
  existing caller keeps the sleep-first default unchanged.
- A regression this surfaced, caught by an existing test: `poll_frames`
  returned `(None, False)` on a zero timeout without capturing at all, so a
  caller that pins its timeout to 0 lost the frame it needed to report *where*
  it had ended ("the panel did not close (ended on no screenshot)" instead of
  "...(ended on currency_panel)"). `check_first` now runs before the timeout
  guard, and `close_and_confirm` takes a final frame when the poll returns
  none.
- Verified: 11 new tests (6 for `close_and_confirm`: confirmed in one tap,
  retried when the first does not take, reported rather than assumed when it
  never takes, a dropped frame never read as a closed screen, `retries=0`, and
  a cancelled close that never taps; 5 for `check_first`). Two existing
  contract tests were updated from `settle` to `expect` rather than deleted.
  With the retry and the zero-timeout fix reverted, 4 of the new tests fail.
  Full set, 18 modules.
- Two review findings (CodeRabbit), both valid and both fixed. The first
  exposed an inconsistency in the reasoning above: the retry is safe for the
  workflow step *because click_template re-locates the template on a fresh
  frame*, but `close_and_confirm` tapped a saved point without re-locating, so
  if the first tap closed the panel and every capture then failed, the second
  tap could land on the mine. It now takes a `relocate(img)` callback, taps
  only the point a frame captured *now* shows, and does not retry at all
  without one - a failed capture or a vanished target ends the attempt, which
  is the rule `back_to_mine` already follows. The second: the fallback frame
  taken when the poll never looked (a zero timeout) was captured and then
  ignored, so a confirmed close was reported as a failure; it is now judged.
- A safety policy was narrowed, deliberately, and the owner should know:
  `tests/test_verified_taps.py` enforced "only the main-menu open steps carry
  expect", under the rule *no confirm or other destructive tap is ever
  re-tapped*. The close templates now carry it too. A close X is not
  destructive - closing is the safe direction - and `click_template`'s retry
  has three guards that make it safe in practice: it re-locates the template on
  a fresh frame, re-checks the expectation immediately before the re-tap ("a
  menu that opened just after the timeout must not be toggled closed again" ->
  "expectation met late, no retry"), and refuses to tap at all when the
  template has gone. So the retry cannot tap a stale coordinate or undo a close
  that landed late. The allowance is exactly three templates and a second test
  pins that list, so a confirm or a Buy cannot become re-tappable by accident.
- Not done here, by agreement: `features/archaeology._poll` is a third copy of
  the same loop. The archaeology session asked to convert `arch_actions` and
  `arch_read` themselves once the helper existed, and they have unmerged work
  in those files, so converting it here would have conflicted with it.
- Not yet verified live: that a failed close now recovers on its retry. The
  trigger is roughly 4 in 63 closes, so the check is a `tap not taken: retry`
  line followed by the workflow continuing normally.


### Agent jobs: tap a rectangle an earlier capture shows (branch `feat/agent-jobs-tap-seen`, PR 2)

- Owner 2026-12-25, on the design's point-and-patch sketch: "Perhaps allow
  specifying the target by image rectangle? I think we do that sort of thing
  for safety elsewhere." They are right on both counts, and the rectangle also
  removes the limit the design had called hard.
- Built: the `tap_seen` step. The agent frames a rectangle in a capture it
  already has (its own job's, or an earlier job's by `<job id>/<name>`), and
  the bot cuts that rectangle out, takes a fresh frame and taps it only when it
  is still there (0.9, within 40 px of where it was), is the only place on the
  frame matching within 0.05 of the best, sits outside the page's no-tap boxes,
  and the page proved which page it is. `at` may move the tap inside the
  rectangle; the tap follows the rectangle when the list has scrolled.
- Why a rectangle beats the point-plus-fixed-crop it replaces, on
  `tests/data/archaeology/upgrades_open.png`: a row cut out bare (180x70)
  matches a second place at 0.99 and is refused, while the same row framed with
  its surroundings (280x140) has its runner-up at 0.77, is tapped, and follows
  an 8 px scroll. The agent can see the capture, so it is the one that can
  frame what makes a target unique.
- `core/vision.find_template_detail` and `find_template` now take a template
  already in memory as well as a path, which is what matching a runtime crop
  needs; `features/upgrade_rows._blurred_match` had the same idiom locally.
- Every job now reads the HUD gem count before and after and reports
  `gems_before`, `gems_after`, `gems_delta`; a fall is logged as GEMS FELL.
  The count is only on the mine, so a job that ended elsewhere, or whose count
  would not read, reports `gems_after` and `gems_delta` as null rather than a
  guess: a null delta means "not measured", not "nothing was spent". A job
  that gave way and ran again keeps its first attempt's baseline. Each
  `tap_seen` is recorded with its `why`, where it landed and how far the
  rectangle had moved.
- Review (CodeRabbit on PR #169) found five, all fixed with tests: a refused
  tap returned no picture of why (it now saves the frame as the capture
  `refused`); a tap point on the rectangle's right or bottom edge sat outside
  the pixels the crop had checked; a lookalike inside the search window could
  be tapped while the real target sat elsewhere (the match must now be the
  whole frame's best); a retry after giving way overwrote the gem baseline;
  and the changelog overstated when the count is read.
- Verified: 79 tests in `tests/test_agent_jobs.py` (`OBELISK_NO_DEVICE=1`),
  including the ambiguous row refused, the framed row tapped through a scroll,
  a covered rectangle stopping the job, prices refused at submit, an unmapped
  page limited to its header and tab strip, and the gem accounting.
- **Live** since 22:10 (runtime b580bc00, restart by the automator, pid 36237).
  First taps 22:42: a `tap_seen` on the Idols tab matched 1.00 and tapped it
  (the next capture shows the tab open, 1.5 s of lock), and a `tap_seen` on a
  rectangle that only exists on that tab, run while the job was on Upgrades,
  scored 0.25, was refused, saved its `refused` frame and came back to the
  mine (0.8 s). Both `gems_delta` 0. The first job was submitted at 22:32
  during an owner pause, waited 588 s and started itself at the auto-resume,
  which is the pause rule working as the owner asked. These runs are also what
  exercised the in-memory template path of `core/vision.find_template` live.

### Event ores: a wasted visit is retried, and a near-full field is no longer silent (branch `fix/event-missed-visit`)

Two residual causes of lost event ore, found while verifying the 100 s
interval ([below](#the-event-ore-field-no-longer-fills-up-collect-every-100-s-branch-tweakevent-collect-interval)).
Neither was the interval.

- Problem 1, a wasted visit cost a whole interval. At 20:33:35 an
  `event_collect` run found a menu open, tapped its X at (550, 1512) with
  score 0.985, and then logged `settle: not(...) not seen` - the close did not
  take. The Event button scored 0.228 behind the menu, so the visit ended on
  "event Fight page not visible -> nothing collected". The next successful
  visit was 202 s later and found 19 of 20 slots occupied. 1 missed visit in
  30 runs. Note that the step already polled and already knew: `_close_click`
  uses `settle` to *shorten* the old fixed wait, not to decide, so a close
  known to have failed was continued past.
- Change 1: when the visit does not reach the Fight page,
  `_step_event_collect` queues one more run through the existing
  `workflows.queue_run` instead of leaving the field to fill for a whole
  interval. Bounded by `_EVENT_MISS_RETRIES` (1) and a counter that resets on
  a visit that reached the page, so an event that has ended asks for one extra
  run and then stops. `queue_run` coalesces, waits its turn behind the lock and
  respects a pause, so the retry cannot outrun the queue or tap into whatever
  is open. The step option `retry_on_miss` turns it off.
- Problem 2, the error under-reported. The 15-minute pause earlier that day
  produced a 1064 s gap - room for roughly 95 ores - and the visit read **19**
  of 20, so `arrived >= field_cap` was false and nothing at all was logged
  despite heavy loss. The check measures the field at one instant, not ore
  lost, so a saturated field that has shed a single slot reads just under the
  cap and stays silent.
- Change 2: `collect()` also reports a field at `NEAR_FULL_FRAC` (0.9) of the
  cap when the visit arrived more than `LATE_GAP_FACTOR` (1.5) times later
  than the workflow's own interval, which it now receives as
  `expected_gap_s`. Lateness is what separates a saturated field from a lucky
  burst on a punctual visit, so a near-full field on time still logs nothing.
  With no interval known (`expected_gap_s` 0) behaviour is exactly as before.
  The new message names the lateness and says the visit, not the interval, is
  the fault - the old text told the reader to shorten the interval, which
  would have been the wrong response to both of these.
- Verified: 194 tests in `test_autoplay`, including 6 new cases for the retry
  (one run queued, no second run, a reached visit resets the budget,
  `retry_on_miss` false, nothing queued on success, and the interval passed
  through from the trigger) and 5 for the reporting (late near-full reported,
  punctual near-full silent, late half-empty silent, no-interval fallback,
  and a genuinely full field still reporting the cap error). With both fixes
  disabled 3 of them fail, so they exercise the change rather than the
  fixture. Full set: `test_autoplay`, `test_workflow_engine`,
  `test_workflow_safety`, `test_workflow_auto_seed`,
  `test_workflow_hit_accounting`, `test_registry`, `test_agent_jobs`,
  `test_settings_patch_api`, `test_policy_activities`.
- Not yet verified live: that a stuck menu now recovers within one retry
  rather than a full interval. The trigger is rare (1 in 30 runs), so the
  check is a `[EVENT] the visit reached nothing` line followed by a
  collection well inside 100 s.
- Not fixed here: the close itself. `_close_click`'s settle knows when a close
  failed and continues anyway, which is the shared root cause with the
  currency panel's close (PR #160). `core/poll.poll_frames` is the canonical
  "decide from frames, not one frame" helper, but `features/archaeology._poll`
  and `features/currency_panel._wait_frame` are both hand-rolled copies of it,
  so a `close_and_confirm` in `features/ui_nav` built on `poll_frames` would
  replace three implementations at once. Proposed, not built.

### Archaeology plan: the first live buy did not take; a longer retry and frames (branch `fix/arch-buy-tap`)

- First live `arch_apply` run, 20:21: one level of row 22 (Flurry), 19 epic
  against 222 on hand. **The buy did not take.** The design held: zero levels
  bought, nothing else touched, ended on the mine, and the result file said
  why. An agent-job capture (1225-2022-e1f) confirmed row 22 still 5/10 and
  rows 21 and 28 untouched, so the press did not land on a neighbour.
- Ruled out: the coordinate (tap at 730,490; the live button box is
  x 658-801, y 445-541, centre 729,493), the lit test (mean red 141, cost
  18.66 against 222 epic), the list still moving (still for ~1.5 s) and the
  tap mechanism (navigation taps in the same run worked). An Archaeology run
  was in progress (Stage 21), but the owner confirms a dig always is and buys
  these rows by hand during one, so that is not a candidate. A plain tap does
  buy elsewhere (`star_levels`), so it is particular to these rows.
- Change: a row that does not take is pressed once more at
  `BUY_RETRY_HOLD_MS` 320 ms (the adb minimum is 100 ms) and then left alone,
  and the frames of both attempts are saved to
  `temp/archaeology/apply_frames/<time>/` with a note. Without the frames,
  "the press was too short" and "the press opened something" are
  indistinguishable. `features/workflows._step_arch_apply` now passes a tap
  that takes `hold_ms`.
- Nothing else changes: at most two presses per row instead of one, both
  verified by reading the level box, and the plan stays inert while switched
  off.
- Verified: `tools/run_tests.sh tests.test_arch_plan` 64 tests OK (3 new: the
  two-press limit, a game that ignores the short press, and the frames being
  kept). **Not verified in game**: whether the longer press buys. That is
  what the next live run is for.
### Star signs: wait for the floor panel tab to finish drawing (branch `fix/sign-read-settle`)

- Problem (seen live 2026-12-25 after Orion went in): the sign read reported
  unread glyphs, e.g. 17:49:24 `signs on [...] (6 ?, 8 ?, 17 ?, 23 ?, 50 ?,
  51 ?, 58 ?, 59 ?)`. 10 of 43 reads that day had at least one "?", 7 of them
  in the 23 reads that follow a rotation within 30 s.
- Cause: `_show_tab` returns the first frame whose tab button is green, but the
  tab's list is still being drawn. On such a frame the saved crops show the
  right glyph with another element drawn over the box (best score 0.61-0.76
  against the right sign, where a settled glyph scores >= 0.97), or the box
  clipped to a 9-15 px sliver, and sometimes a box missing altogether: two of
  those reads listed 13 star floors instead of 14. The Currencies panel has the
  same behaviour and already waits (`currency_panel.settled_frame`).
- Change: `floors.settled_sign_frame` takes fresh frames until the two sign
  columns are drawn identically twice in a row, before `sign_floors` and
  `sign_map` read them; used for every tab. After `SIGN_SETTLE_S` (1 s) it logs
  and reads the last frame anyway, so a panel that never stands still is read
  exactly as before.
- Impact while it was broken: a "?" floor counts as maxed only when every sign
  that could be on it is maxed (`_floor_maxed`, plus `zodiac.SIGHTING_FLOORS`),
  which is what kept the bot parking on the uncapped star. What it could still
  cost: a clipped box drops the floor out of the star floor list altogether,
  and a "?" on one of the uncapped star's own sighting floors can send the
  miner to a floor that carries a capped star.
- Verified: `tests/test_zodiac.py` replays two crops the live bot saved (a
  clipped Aquarius, an overlaid Leo) pasted into a real World 2 panel; the
  three new tests fail without the change (51 and 58 read `None`) and pass with
  it. Not seen live yet.

### The event ore field no longer fills up: collect every 100 s (branch `tweak/event-collect-interval`)

- Problem: `[EVENT] ERROR: the field was full on arrival (20 occupied, cap 20)
  ... ores were lost` was logged six times over 2026-12-24 and 2026-12-25. The
  field holds 20 (Max On Field) and anything spawned past that is lost.
- Cause: not a one-off. Measured from the 21 visits in the live log, the event
  spawns ore at 0.088 /s, which is 13.1 per the old 150 s interval against a
  cap of 20 - the field was designed to arrive about two thirds full. Spawns
  behave like a Poisson count, so an ordinary upward fluctuation reached 20.
  `WF_INTERVAL_VARIANCE_PCT` (15 % globally) made the real gap 127-173 s, and
  the worst case is what overflows, not the mean. The owner had raised the
  interval 60 -> 150 on 2026-12-14 because spawns had slowed; they have since
  risen again, so this returns it to the middle of the two known rates.
- Change: `event_collect` trigger `every_s` 150 -> 100 in
  `config/config_workflows.py`. That puts the mean at 8.8 of 20 and the +15 %
  worst case at 10.1, so the headroom absorbs a burst instead of just fitting
  the average. Cost is 36 visits an hour instead of 24; a visit takes about
  2 s under the workflow lock, so lock use rises from ~1.7 % to ~2.5 %.
- No watcher can replace the interval: the ore grid is only visible inside the
  event's Fight page, so nothing on the mine HUD can signal "nearly full".
  The interval is also the only lever - `temp/workflow_auto.json` stores on/off
  only, and this install has no `config/user_workflows.json`, so the shipped
  definition is what runs and a restart is required.
- `tests/test_autoplay.py` pinned the old interval by name
  (`test_workflow_visits_every_150_s_and_polls_for_the_page`); it is now
  `..._every_100_s_...` and asserts 100, with the measurement in the class
  docstring. CI caught this, not the local run: the assertion lives in
  `test_autoplay`, not in any `test_workflow_*` module.
- Verified: `load_workflow_definitions()` returns `[{'every_s': 100}]` for
  `event_collect` with its 4 steps intact; tests `test_autoplay`,
  `test_agent_jobs`, `test_workflow_engine`, `test_workflow_safety`,
  `test_workflow_auto_seed`, `test_workflow_hit_accounting`, `test_registry`
  (341 tests). Live after the deploy: `/api/state` interval_s 100.0 and the
  first three visits at 7, 11 and 10 of 20 on arrival (gaps 99, 110, 111 s),
  no full field, 0 tracebacks.
- Not yet verified: that no full field is logged again. At 100 s the model puts
  a full field at roughly one per 12 h, where the old interval gave one per
  1.5 h observed, so a long quiet stretch in the log is the real check.

### The bot enacts an Archaeology plan: stats and upgrade buys (branch `feat/arch-plan`)

- Owner: "Create the ability to adjust stats and do upgrades according to a
  plan or schedule. This should allow an occasional check for resources,
  perhaps based on estimated accrual time. ... It should be able to be
  configured or run by an agent simply." Decisions the same day: fragment
  buys, stat reassignment and gem buys are all in scope, but a plan must set
  `allow_gems` before it may name a gem row and none does yet; armed from the
  first run (no shadow period); on demand **and** an accrual-gated tick.
- New: `config/arch_plan.py` (+ the local `config/arch_plan.json`) holds the
  plan — target split, ordered `{row, level}` buys, optional costs, caps,
  intervals — with the same validate-or-keep-the-last-good-one contract as
  `build_targets.py`. `features/arch_actions.py` enacts it on the screens
  `features/archaeology.py` already reads: buy button at
  `(730, panel top + 83)`, stat minus/plus at `(190|310, stat base + 157)`,
  and the button's mean red (lit >= 125) says whether the cost is affordable,
  so an unaffordable row is never tapped. Every tap is verified by reading the
  level box or the stat value again; a tap that changes nothing stops that row
  or stat.
- New workflow `arch_apply` ("Archaeology: enact the plan"), off by default
  and inert while the plan's `enabled` is false. Its half-hourly trigger does
  nothing until the income measured between the last two runs says the
  cheapest unfinished buy is affordable (a changed plan is due at once); the
  gate returns before any screenshot or lock. A manual Run enacts immediately.
- For agents: `GET/PUT/PATCH /api/arch/plan` (`web/arch_api.py`) and
  `tools/arch_plan.py show|set|run`. Each run saves
  `temp/archaeology/apply_latest.json` with what it bought, what it skipped
  and why, the balances and the next worthwhile check.
- Docs: new [ARCH_PLAN.md](ARCH_PLAN.md), linked from AGENTS.md and
  ARCHAEOLOGY.md.
- Verified: `tools/run_tests.sh tests.test_arch_plan tests.test_archaeology
  tests.test_workflow_engine tests.test_workflow_safety
  tests.test_workflow_auto_seed tests.test_settings_patch_api
  tests.test_targets tests.test_build_targets` — 334 tests, OK. The 54 new
  tests cover the plan file and its refusals, the lit/dark reading of real
  buy and stat buttons on the frames of 2026-12-25 (rows 20/21/28 dark,
  22/29/30 lit, Intellect's minus dark at 0), the tap loops on a fake list
  that follows the taps, the accrual arithmetic and the API.
- **Not verified in game**: no plan has been enacted on the live account yet.
  The first live run should be a short plan (one cheap row) watched in the
  log. Unknowns it will settle: whether a stat minus refunds a point with no
  dialog, and whether a buy tap ever opens a confirmation.

### Orion, the fourteenth star (branch `feat/star-orion`)

- Owner: "There is a new star unlocked. Do what is necessary to incorporate. +
  Add to bot drop down."
- Orion joined the signs: *Star sign* choice (`STAR_SIGN`), floor panel glyph,
  base cap 20 ("Lvl 1/21" with one cap bonus), level costs (from 125e3, x1.27),
  Currencies panel row and Resources icon. Star chasing and Star Levels use it
  without further settings.
- Its floors are 65, 67, 69, 73 and 75, so the sign read now also looks at the
  World 3 tab once this run is known to have reached floor 73 and
  `veins_unlocked_to` allows it. An unread glyph counts as a possible Orion only
  on those five floors, else every smudged sign would stop looking capped.
- Verified on frames taken in game 16:26-16:30 (Stars page, Currencies panel,
  World 2 tab with Orion on 67, World 3 tab up to 91). Orion beside a World 3
  floor is tested with a pasted icon, not seen yet.
- `tests/test_zodiac.py` now checks that every sign has a glyph, a cap, costs, a
  panel row and a choice: add a new star to `zodiac.SIGNS` and it lists what is missing.

### Star chasing: two orders that rank by the star's own level (branch `feat/star-prefer-levels`)

- Owner 2026-12-25: "Add most levels remaining and least curent levels as two
  more options on the list. But leave deepest set."
- Change: `STAR_PREFER_ZONE` gains `most_left` (the sign with the most levels
  still to gain, cap minus level) and `least_level` (the sign at the lowest
  level). Every other choice selects by floor range; these two ignore the zone
  and rank the usable star floors by the stats export instead. The deepest
  floor breaks a tie. `features/floors.py` `star_rank_mode()` and
  `_rank_by_level()`, hooked into `pick_sign()` after the `STAR_SIGN` check;
  `star_prefer()` returns no range for them, so no zone is preferred.
- Order of precedence, unchanged apart from the new step: a star at its cap is
  dropped first, then `STAR_SIGN` wins if a usable floor carries it, then the
  level order, then the zone, then the deepest.
- Falls back rather than failing: a floor whose glyph is unread, a sign with no
  base cap, or no export at all leaves the floor unrankable, and when nothing
  can be ranked the old zone and deepest rules pick as before.
- The live setting is unchanged: `deepest` stays selected, so this ships with
  no behaviour change until the owner switches it. The key is already in
  `LIVE_KEYS`, so switching needs no restart.
- Review (CodeRabbit): the level order could drag `platinize` off the Stone
  floors, because `star_prefer()` returns platinize's own
  `StarPrefer(lowest=True)` whatever the setting says while `pick_sign()`
  ranked first. The ranking now runs only when nothing stronger asked for a
  range (`if mode and not prefer`). Also corrected the tooltip (an unread
  glyph is skipped by the ranking; the old rules pick only when NO floor can
  be ranked) and made the new tests patch `maxed_signs` too, so they do not
  depend on whatever stats export happens to sit on the machine.
- Verified: 553 tests pass (`test_zodiac`, `test_policy_activities`,
  `test_veinmorph`, `test_autoplay`, `test_registry`, `test_settings_patch_api`,
  `test_targets`, `test_build_targets`, `test_drone_pause`), including seven
  new cases covering both orders, the tie-break, `STAR_SIGN` still winning,
  platinize keeping its Stone floors, and the fallbacks. The platinize case
  fails without the fix (`40 != 4`). Not verified in the live game: neither
  order has been selected yet.

### Currencies panel: a fade frame at close time is waited out (branch `fix/currency-panel-close`)

- Problem: twice (2026-12-24 20:13:33, 2026-12-25 14:34:29) a read ended
  "the panel did not close (ended on unknown)" and the panel was left open.
  `craft_and_buy` then tapped the main-menu button, hit the still-open panel
  instead, and aborted with an incident bundle; the bot was off the mine for
  about 30 s and lost one craft_and_buy cycle.
- Cause: `_close_panel()` read a single frame. A frame caught while the panel
  fades matches no page template, so `ui_nav.locate()` named it "unknown" and
  the function returned that at once, without tapping anything. The incident's
  last frame shows the panel still open on ores_w2 with all 20 rows drawn and
  the whole panel dimmed under the fade. ores_w2 is the fullest tab (20 of 20
  slots), so it takes the longest to draw and is the likeliest to be sampled
  mid-animation, which is why both occurrences were that tab.
- Change: when the first frame names no page, wait up to `CLOSE_TIMEOUT_S` for
  one that does, then close as before. It still never taps on an unknown
  screen, and a fade that never clears reports "unknown" exactly as before
  instead of hanging. `ui_nav.back_to_mine()` already learned this lesson in
  December ("a transition frame reads 'unknown' and ended it early"); this is
  the same fix in the one place that opens the panel most often.
- The read itself was never at fault: refusing a frame whose rows have not
  settled is PR #151 working as intended, and is kept.
- Verified: the new test reproduces the production symptom, failing with
  `'unknown' != 'mine'` without the fix. 225 tests pass (`test_currency_panel`,
  `test_resources`, `test_ui_nav`, `test_targets`, `test_workflow_engine`,
  `test_workflow_safety`).

### Agent jobs: agents look at a game page through the normal queue (branch `feat/agent-jobs`, PR 1)

- Owner 2026-12-25 accepted [AGENT_JOBS.md](AGENT_JOBS.md) and its three
  decisions: agents may submit jobs without asking, may tap new tabs ("can
  adjust and experiment as needed"), and a job waits out an owner pause
  instead of running through it ("paused operation would be separate").
- Built: `config/screens.py` (22 pages: how to open each, its marker, named
  taps, scroll strip and no-tap boxes), `features/agent_jobs.py` (the job list,
  files and the step interpreter), the shipped workflow **Agent jobs**
  (`agent_jobs`, on, no triggers, `yield_urgent`) with its `agent_job` step,
  `web/agent_jobs_api.py` and the standard-library CLI `tools/agent_job.py`
  (`pages`, `look`, `read`, `run`, `wait`, `list`, `cancel`). The skill is
  `skills/obelisk-agent-jobs/SKILL.md`.
- A job runs as an ordinary workflow run: it takes the action lock through
  `take_lock`, holds it for at most `max_s` (45 s by default), gives way to an
  urgent workflow between its steps, always returns to the mine, and writes
  its captures and `result.json` to `temp/agent_jobs/<id>/`. Jobs look only:
  there is no raw tap step, buy columns are no-tap boxes, and Cloud, the
  obelisk and the event are out of reach. A page without a marker of its own
  is reported `page_confirmed: false` and never tapped.
- Found while building: an empty trigger-queue entry is falsy, so `pump()`
  compared the wrong way and would have queued a second run; and a tab template
  proves the page, not which tab is selected, so the Archaeology tab taps carry
  no marker.
- Found in review (CodeRabbit on PR #159): restart recovery read "a result file
  exists" as "it finished", but `submit` writes one as soon as it queues, so a
  job interrupted by a restart stayed `queued` for ever; a repeated submit of
  an id that had already run started it again; and the workflow's Auto switch
  did not stop jobs, because a feature-origin trigger skips the engine's Auto
  check. Also: a failed scroll read as "the end of the list", `max_s` was only
  checked between steps (a `wait` or a poll could overrun it), the CLI treated
  a 500 or 503 as an empty answer, and `run FILE` waited for the wrong id when
  the file carried its own. All fixed, with tests.
- Verified: 46 tests in `tests/test_agent_jobs.py` on recorded frames
  (`OBELISK_NO_DEVICE=1`), plus `test_workflow*`, `test_triggers`,
  `test_settings_patch_api`, `test_dashboard_security` and `test_config_safety`
  green, and the routes against the real Flask app.
- **Live** since 16:29 (runtime fast-forwarded to `22d227ec`, bot restarted,
  pid 40936; deployed together with #158, #160 and #161 from other sessions,
  no dependency change). First job 16:30:37, `look archaeology --tap idols
  --scroll`: 0.0 s wait, 9.1 s of action lock, 6 captures, every one
  `page_confirmed`, ended on the mine, and `star_levels` and `floor_manager`
  took their next turn in the same second. The Idols capture shows the idol
  balances and unlock rows. The scroll frames were named after the page
  instead of the tab (`archaeology-1` on the Idols tab); fixed in #162 and
  #163 — the bot's rule needed the tab carried through the job, and the CLI
  had to stop sending a name of its own, which overrode the rule and kept the
  old name visible in a second live run.


### Design: agent jobs (docs only, nothing built)

- Owner request: agents should queue ad hoc clicks and captures in the bot's
  normal queue and lock instead of asking for a pause.
- Added [AGENT_JOBS.md](AGENT_JOBS.md): one `agent_jobs` workflow working through
  a job list, a CLI that waits and prints capture paths, page list, tap rules,
  build plan and a skill draft. The owner accepted it the same day and answered
  its three decisions with yes (submit without asking, `tap_seen` on new tabs,
  jobs wait out a pause instead of running through it).
- A page with no marker of its own is reported `page_confirmed: false` and may
  only be captured, never tapped: the tile tap proves a menu page is open, not
  which one (CodeRabbit on PR #155).
- Checked offline: patch matching for `tap_seen` and `targets.buy_lit` as a tap
  guard, on recorded frames (`tests/data`); queue waits and pauses from the live
  `bot.log`. The design itself is unverified until built.

### Star levels are bought once enough stars are collected (branch `feat/star-levels`)

- Owner: "Add the ability to collect the star upgrades when a star had collected
  enough for a level. Don't poll/check the page. Base the calculation off the
  resources and open when needed."
- Change: new workflow **Star Levels** (`star_levels`, on by default, step
  `star_levels`, `features/star_levels.py`). Every minute it only calculates:
  level from the stats export, cap from `zodiac`, cost from the new
  `game/star_costs.py`, balance from the Currencies panel's stars tab. The
  Stargazing page is opened only when a balance covers a cost. The balance tab
  is read again when a star is expected to have enough at its measured rate,
  5 to 30 minutes after the last read (`min_read_s` / `max_read_s` of the
  step), and not at all while every star is capped.
- On the page each tap needs two equal fresh frames, the row's own name, a lit
  button and have >= cost; a purchase counts once the level rose (or the capped
  star's row is gone). Rows under the fixed header are ignored: its "Discover
  New Star" button costs gems. A star that looks affordable but is not sold is
  left for an hour.
- Also: a level seen on the page reaches star chasing at once
  (`zodiac.note_level`), and the Currencies panel names the Ophiuchus row.
- Verified: `tests/test_star_levels.py` on frames taken in game 2026-12-25 14:26
  (one Libra level bought by hand to see the page's reaction). PR #156, live
  since 14:53 (runtime `4a4227d8`). First live run 15:08:49: balances read, page
  opened for Libra and Aquarius, both levels had just been bought by hand, so it
  read Aquarius 10/11 off the page, found no Libra row (capped), bought nothing
  and closed the page in 6 s. Not seen live yet: a purchase by the bot itself.
- Fix the same day: at 15:24 Aquarius had 64470 of 61983, but the bot reported
  "no row on the page". Two equal frames were wanted including the balance, and
  auto-catch raises that many times a second on the star's own floor. The
  balance is no longer compared. Reproduced by a test; every star is capped
  since, so the fix is not seen live yet.
- Not covered: stars after Ophiuchus (no label yet; they are skipped), and the
  far more expensive levels above base cap + 2.

### Archaeology: level 50 splits, the stage-26 damage row, the push question (docs only)

- `docs/ARCHAEOLOGY.md`: new section "Level 50, Stage 27". The 2026-12-25
  `arch_read` (complete, no failures) shows level 50, highest stage 27 and the
  new row 36 "Damage +2%, Armor Penetration +3" at 3/20. The engine matches
  every popup stat with the hand-set externals unchanged, so no tool change
  was needed.
- New split recommendation 18/8/1/0/23 (mythic +17%, XP +6%, stage 28 in 23%
  of runs instead of 3%, at -8% epic), upgrade order with the next-level costs
  read off the saved frames, and an answer to the high-stamina question: about
  half an hour on 18/32/0/0/0 banks stage 30, which is worth a permanent
  +1-4% through Block Bonker, but the stage-28/30 rows themselves are poor
  mythic sinks next to row 36.
- **Open:** `features/archaeology.py` has no entry for the rows that unlock at
  stages 28, 30 and 32, so the first `arch_read` after reaching stage 28 will
  report an unidentified row and fail. Rows 37/38/39 need adding to `ROWS`
  (and the positional card map is still wrong, see 2026-12-24).

## 2026-12-24

### Archaeology: Block Bonker and the level-48 splits (docs and tool only)

- `tools/arch_optimizer.py`: new hand-set `BLOCK_BONKER` (skill-tree externals
  12/13/14) and `ARCH_ABILITY_CARD` (external 20), and the card levels from the
  2026-12-24 read. With them the engine matches every popup value except atk
  speed, which was 2/sec because a Speed Mod buff was running.
- `docs/ARCHAEOLOGY.md` "Level 48, Stage 24": splits, upgrade values, and the
  card-row mismatch below.
- Verified: `check` against the 12:09 read; 7,500 simulated runs per split.
- Cards read in game (owner taps, same day): the Archaeology row is dirt1,
  dirt2, com1, com2, rare1, epic1, leg1, so three of the reader's four names
  are wrong. `tools/arch_optimizer.py` now ignores the read's card block
  (`--game-cards` to use it) and keeps `CARDS` hand-set; the splits above are
  the corrected run.
- Open: `features/archaeology.py` still maps card positions 1-4 to dirt1,
  com1, rare1, epic1. It needs to identify a card, not count its position.

### Lootbug rewards: set or clear each gem reward's checkbox (branch `feat/lootbug-reward-ticks`)

- Problem (owner): the bot bought whatever the game's remembered checkboxes said;
  changing one (now: clear Star Spawn Rate 2x) meant pausing the bot and waiting
  for a lootbug.
- Change: new live settings `LOOTBUG_REWARD_*` (Settings > Strategy > Lootbug
  rewards), one per reward: `ignore` (default, unchanged behavior), `check`,
  `uncheck`. Just before Buy Checked, `features/lootbug.py` reads the rows (icon
  template plus checkbox) and taps the wrong ones, each on a fresh frame. No Buy
  while an `uncheck` reward is still ticked or its checkbox is unreadable; a row
  whose icon is not recognised (new reward, long loot message) is left as it is.
- Verified: 83 of 84 rows on 68 saved popup frames read correctly, the other
  (mid-animation) as unreadable; `tests/test_lootbug.py` replays the toggles on
  real frames. Live 2026-12-24 (runtime `2324212a`, `LOOTBUG_REWARD_STAR_SPAWN`
  = `uncheck`, local setting): the 11:32 popup offered Star Spawn ticked, one tap
  cleared it, the next frame read it unticked and Buy followed. Not seen live yet:
  a `check` tap.

### Star caps: the bought cap level is read, and Ophiuchus joins the signs (branch `fix/stars-caps-ophiuchus`)

- Owner 2026-12-24: "There is a new star. Stars also got an extra max level.
  Ensure that the maxed out stars continue to be excluded from star tracking."
- Problem, both halves of it:
  - `zodiac.BASE_CAPS` was compared to the level directly, and the comment
    still said no cap bonus had been seen. The super star upgrade "Star Level
    Caps" is now at 1/2, so every cap is one higher and five stars at their
    *base* cap (Aries 20, Taurus 20, Leo 3, Virgo 25, Pisces 2 before it
    levelled) were skipped although they could still level. The bot was
    skipping nine stars where only five were maxed.
  - `SIGNS` held twelve signs, so Ophiuchus (index 12 of the export array,
    discovered in game, Stargazing "Lvl 1/3", sighting floor 52) was never
    read, could never be in `maxed_signs()`, and would have been chased for
    ever once maxed.
- Change: `cap_bonus()` reads the "Star Level Caps" level from
  `stars_super_star_upgrades_array` (index 5) and `maxed_signs()` compares
  against base + bonus, so buying a cap level un-maxes every star at once and
  a star is skipped again when it reaches the new cap. Ophiuchus added to
  `SIGNS`, `BASE_CAPS` (base 2) and the `STAR_SIGN` choices, with its glyph
  labelled as `images/floors/signs/ophiuchus.png` from a crop the bot had
  already saved in `temp/zodiac_unknown` (floor 52).
- Verified in game 2026-12-24 07:51 (paused, read-only apart from the menu
  taps): the Stargazing Stars tab and the computed set agree for all thirteen
  stars. Shown there, so not maxed: Aries 20/21, Taurus 20/21, Leo 3/4, Virgo
  25/26, Libra 17/21, Scorpio 45/51, Aquarius 8/11, Ophiuchus 1/3. Hidden, so
  maxed: Gemini 21, Cancer 21, Sagittarius 16, Capricorn 21, Pisces 3. The new
  code returns exactly those five against the 07:47 export; the old code
  returned nine. The new template classifies a *different* capture of the
  glyph (floor 48) as ophiuchus at 0.983, against MATCH_MIN 0.80.
- Also: `web/resources.py` now calls the new `zodiac.levels()` instead of the
  private `_read_levels()`.
- Tests: `tests.test_zodiac` (three new cases), plus `test_sign_rotation`,
  `test_star_parity`, `test_policy_activities`, `test_resources`,
  `test_registry`, `test_settings_patch_api`, `test_floor_priority_api`,
  `test_detect_floor`, `test_buff_no_park_log`, `test_veinmorph` — 322 tests.
- Note: a star floor whose glyph is unread ("?") no longer counts as maxed by
  elimination unless Ophiuchus is maxed too, because a "?" floor may now be
  Ophiuchus. With the glyph labelled this only applies to a genuinely new,
  unlabelled sign. `tests.test_zodiac` covers it.
- Open: the other cap upgrades the wiki lists ("Aries, Gemini, Cancer Cap +2",
  "Virgo, Aqua, Ophi Cap +1") are not owned and are not read; if one is
  bought, those signs' caps would be too low again. The remaining ten stars of
  the 23 are undiscovered (Telescope 14 needed) and have no base caps yet.

### Starburst skip: the auto-catch challenge note is gone, the rule stays (docs only)

- Owner 2026-12-24: "Remove the challenge note, it was completed
  successfully. Code sounds fine as is."
- The skip had two stated reasons: the drone's fuel catches stars itself, so
  the bot's star logic is redundant, and our taps would have taken super stars
  from the challenge "Collect 1,000 super stars via auto catch". The challenge
  is done, so only the redundancy is left; `BUFF_ZONE_DETECTOR.md` and
  `DEVELOPMENT_NOTES.md` now say so. The 2026-12-18 entry below is left as it
  was, because it records why the rule was built at the time.
- No code change. Checked first, after the hourly watcher reported star taps
  silent for an hour: `buff_zone.starburst_detect` already judges only on the
  HUD icon (`floors.starburst_buff`, template match in ROI 0-80 x 500-1000)
  and never reads the suit or the equipped state, which is what the owner
  asked for. The icon is a real buff with a real countdown (2h30m at 07:51,
  1h19m at 09:00 on 2026-12-24) that ends when the drone comes off, so the
  detector was right every time.
- Known consequence, recorded in the development notes rather than changed: a
  star park wearing Starburst (`el_bear_plus`) turns the bot's own star taps
  and tracking off for the length of the park. Auto-catch keeps collecting
  (zone counter 126e3 -> 149e3 over that hour).
- Small open point, not touched: `state.starburst_buff_on` only updates on
  mine frames, so the flag can stay on for a few seconds after the fuel runs
  out while a menu is open.

## 2026-12-23

### Currencies panel: a tab is read only once its rows stand still (branch `fix/currency-settle`)

- Problem (automator, live 20:01): a `target_upgrade` read logged
  "ores_w3: 10 of 17 slots filled, 10 rows" and published a World 3 tab without
  Tricerastone and Duelysium, the bar its own active target needed. 17 slots
  instead of 20 means the grid itself was misread, on a frame caught while the
  panel faded in. `/api/resources` served the short list while it stood. The
  read 2 min later was 12 of 20 again, as were the two before it.
- Why it got through: `_wait_frame` returns as soon as the tab *button* looks
  selected, and that settles before the list below it; `read_rows` cannot tell
  a half-drawn list from a shorter one; `_publish` replaces the whole tab, so a
  dropped row reads as a resource that is gone, not one that was not read.
- Change: `grid_regular` (first box at y 218, every box 28-36 px tall, pitch
  31-37; 218/31-32/33-34 on all five fixtures) and `settled_frame`. Every tab
  is now read from a frame whose grid is regular and unchanged from the frame
  before it (`SETTLE_TIMEOUT_S` 1.5 s). A tab that never settles is not read:
  it keeps its earlier rows and age, loses its freshness stamp and is read
  again by the next reader, as a tab that fails to select already was.
- Cost, measured live after the deploy (automator 2026-12-23 20:26): a
  five-tab read went from 2.0-2.1 s to 2.9-3.2 s, about +0.2 s per tab. The
  estimate of "one extra capture (7 ms over gRPC)" was wrong by ~30x: nearly
  all of it is the `POLL_S` wait (0.15 s) between the two frames the stability
  check compares, not the capture. Kept as it is: a manual "Read all now" and
  a target's one-tab read (0.6-0.8 s before) can afford it, and shortening the
  gap would compare two frames close enough in time to miss a slow animation,
  which is the failure this change exists to stop.
- Confirmed, not changed: a dropped row is unknown to a target, never the
  value from before it, so the target opens its page and reads the row there.
  That is what the live log did at 20:01:16 (Duelysium 3.19e9 off the page).
  Both paths now have a regression test.
- Verified: named Python and all JavaScript tests, including a half-drawn
  frame built from the ores_w3 fixture. Not reproduced live.

### Currencies panel: World 3 ores and Pisces (branch `feat/currency-world3`)

- Follow-up to the Resources tab: the reader treated tab 4 as locked, and the
  13th stars row was unnamed (`row12`).
- Change: tab 4 is read as `ores_w3` (Omeletite to Equinine; the later World 3
  ores have empty slots until found), and the stars tab names Pisces. Icons and
  name templates are cut from frames of 2026-12-23 18:05 (approved by the
  owner), which replace the chests and stars fixtures.
- Behaviour: `game_data.balance` now knows World 3 bars, so targets that cost
  them are judged from the panel like World 1 and 2 targets. While a bar is
  known to be short, the upgrade page stays closed (rechecked every
  `PAGE_RECHECK_S`).
- Verified: Python and JavaScript tests, dashboard preview. Not verified live.

### New suit protocol `el_bear_plus` (owner 2026-12-23)

- Elixir + Bomb Bear always; the third suit is Starburst on a star floor,
  Veinseeker while a target farms veins, and Frogger otherwise. The star row
  comes first. The bomb in use does not matter: there is no Plenty row, so a
  golden clear does not put on Chain Bomber + Midas under this protocol.
- Local change: `drones.protocol` of the live strategy (`deep`) set to
  `el_bear_plus`.
- Verified: `tests/test_suits_pulse.py`, `tests/test_policy_chain_drones.py`,
  `tests/test_drone_suits.py`.

### Build targets: mark one as done (owner 2026-12-23)

- Request: "Allow marking as done. Eg. the platinizing in the queue is done."
  An upgrade bought by hand was invisible to the bot: the target kept
  collecting for a level the game already had, held the prestige, and a target
  that waits for it (platinize waits for gild 9) could wait for ever.
- Change: *Mark as done* in the target's options, and
  `PUT /api/targets/<upgrade>/progress {"done": true}`. It counts the target's
  level (`level_this_prestige`, or the whole level of a target that takes
  turns) as reached, so the target finishes on its next pass: the hold is
  released, `when_done` settings are applied and the next target farms.
  Correcting the level by hand stays the way to undo it.
- Per-prestige upgrades: done for this run; the next run reads the game again.
- Verified: `tests/test_build_targets.py`, `tests/test_dashboard_targets.cjs`,
  and in `tools/dashboard_preview.py` with a copy of the live list (Gild
  Statues 0 -> 9, moved to Done).
- Review (CodeRabbit, crq): a level held by a stepper is sent first, in order,
  so a late write cannot take a target off done; the question no longer names a
  level, because a pending goal edit could still change it.
- Live since 2026-12-23 19:00 (PR #150, `runtime` 640bb818). Not used in anger
  yet: no target has been marked done on the live bot.

### Build targets: one list, its own view and API (branch `feat/build-targets`)

- Problem: every target was a hand-written workflow step (45 of them) whose
  name was also its progress key. Reordering, raising a level or pausing one
  meant a code change, and a rename could orphan an armed target.
- Change: the targets are the list `config/build_targets.json`, edited on the
  new **Targets** view, by hand or through `/api/targets`, live within a minute
  ([BUILD_TARGETS.md](BUILD_TARGETS.md)). One entry per upgrade: the statues
  and Super Star 10x are one target each with costs per level, and the 20
  Workshop World 3 batches are three targets that take turns every 5 levels.
- New: `collect_only`; per-prestige upgrades have a level for one run and can
  be switched to one run only; a new order takes over from the armed target.
- Behaviour changes: a target short of gems always farms its bars first (was
  opt-in, `gems_short_ok`); a target without bar costs (Super Star 10x) no
  longer waits for a bomb bank; a cancelled page check keeps the prestige hold;
  the lootbug leaves gems alone for every target that costs gems.
- Removed: the `target_upgrade` step type and its 20 fields. Saved workflows
  with such steps get the new step instead, with a warning; their targets are
  not converted.
- Migration: on the first pass `temp/targets.json` moves to a level per upgrade
  id (the old file is kept as `temp/targets.before_upgrade_ids.json`) and
  `config/build_targets.json` is written.
- Verified: migration and run order on a copy of the live progress and stats
  export, the Python and JavaScript suites, and the view in
  `tools/dashboard_preview.py` at 390 and 1400 px.
- Review fixes (crq): an edit elsewhere in the list no longer releases the armed
  target; a prestige during a broken hand edit is applied after the repair;
  adding a target without a current level keeps the counted one; answers are
  not drawn under a finger; two f-strings that Python 3.10 cannot parse.
- Live since 2026-12-23 16:41 (PR #147, `runtime` c6fa5034): the saved progress
  was converted, Super Star 10x Chance stayed armed at 16 of 20 and went on
  farming floor 66, the others queued in the same order as before. No purchase
  through the new list yet.
- Unverified in game: a purchase, `collect_only`, `buy_only` on the
  Upgrades page, and the World 2 rows not targeted before (Bomb Damage, P.Dmg
  Per Statue, Exp Gain, both Ultra Crits, Bar Output, Omega Crit).

### Dashboard: Resources tab (owner; branch `feat/resources-tab`)

- Request: a tab that shows resources and other useful state, with the in-game
  icons and names.
- Change: new view **Resources**: gold, gems, level and XP, bomb charges,
  chests, points and veins, World 1 and 2 ores and bars, stars. It shows what
  the bot last read, with its age, and never opens a menu by itself; **Read all
  now** runs the existing `currency_panel` workflow once. Details:
  `PROJECT_CONTEXT.md` "Dashboard Layout and Live Settings".
- 137 icons in `web/static/images/game/`, cut from the test fixtures by the new
  `tools/cut_resource_icons.py`.
- Currencies panel: the 18th chests row, logged as `row17` (unnamed), is
  "Jurassic Veins" (live frame of 2026-12-23 15:18), so
  `game_data.balance("Jurassic veins")` now reads too.
- Verified: Python and JavaScript tests; `tools/dashboard_preview.py` at 390 px
  and 1400 px with a copy of the live state.
- Not verified live: the tab on the running bot and **Read all now**.
- Open: World 3 ores are missing. Tab 4 of the panel is unlocked in game, but
  the reader has no frame of it to cut names and icons from.

### Archaeology: a maxed row no longer makes every read incomplete

- Problem: row 23 (Max Stamina +4 / Stamina Mod Gain +1) reached 5/5, the game
  hides maxed rows, and `arch_read` then reported "upgrade row 23 not read" on
  every run, so no read was complete.
- Change: rows 21, 22 and 23 count as maxed when they are missing above their
  unlock stage (10, 11, 12), as rows 8-26 already did. Row 20 is unchanged
  because its unlock stage is unknown.
- Verified: `tools/run_tests.sh tests.test_archaeology` (33 tests, new
  `test_rows_hidden_once_maxed`); the level is confirmed by the stats popup
  (Max Stamina 321, Stamina Mod Gain +8 fit only 5/5).

### Archaeology: level 47 splits (docs and tool only)

- `docs/ARCHAEOLOGY.md` "Level 47": 20/1/3/0/23 recommended; upgrade values
  with the maxed Perception buff. Three wrong statements in "Level 45" fixed.
- `tools/arch_optimizer.py`: Axolotl rank 8.
- Verified: engine against the popup, all values explained (Enrage was running).
- Open: `arch_read` reports row 23 as not read now that it is maxed and hidden.

### Dashboard: usable at once when opened or returned to (branch `fix/optimistic-reconnect`)

- Problem: every return to the tab, and every fresh open, showed *Offline* and
  a blocked Pause button until the socket had reconnected.
- Change: the page carries the current state, returning to it reconnects at
  once, and the normal view stays usable meanwhile. Commands wait for the
  connection. *Offline* appears only after 8 s without success; waiting
  commands are then dropped with a message.
- The page is `no-store` and carries the state only for a peer that may read
  it (`/` is outside the `/api/` access guard), from the review of PR #143.
- Verified: dashboard connection, status and security tests; the preview
  dashboard in headless Chromium through a proxy that hung, froze and dropped
  the connection.

### `catch_stars` and the workflow field `inactive` removed (owner 2026-12-23; branch `cleanup/catch-stars-inactive`)

- Problem: `catch_stars` was superseded by the `stars` watcher and stayed off;
  `inactive` said the same as an empty `triggers` list, so every reader had to
  check both.
- Change:
  - Removed the `catch_stars` workflow, its `catch_moving` step (no other
    workflow used it; `event_collect` taps snowflakes with its own code) and
    `catcher.catch`.
  - Removed `inactive` from the definitions, validation, scheduler, watcher
    hits, dashboard state and list, and the editor (checkbox, **Hide
    Inactive** button, labels). A workflow without triggers runs on demand
    only, as before.
  - Old saved collections still load: `inactive: true` leaves the workflow
    without a timer (old form) or without triggers (`triggers` form), the key
    is dropped, and a saved `catch_stars` is dropped.
- Behaviour differences for a saved collection: an enabled step of a formerly
  inactive workflow must now be complete (use the step's own disabled flag for
  a draft), and a custom workflow with a `catch_moving` step, or one that calls
  `catch_stars`, is rejected. As for any invalid file, the whole collection is
  then ignored at startup with a warning and the built-in workflows run; the
  file is not overwritten. The live bot has no saved collection.
- Verified: named Python tests (417) and all JavaScript tests, simulated only.

### PR #142 review round 3 (code through `9ed265ef`; branch `frame-loop/7-audit`)

- Problem: round 2 found a yielded retry could spend its two retries while
  the urgent entry it gave way to was still in busy or no-game backoff; an
  expired yielded retry stayed `yielded`, left run count 0 and lost its
  carried hits and a newer coalesced request; and the `yield_urgent` help
  text did not warn that a queued feature or manual run repeats from step 1.
  The review also noted a requeued rotation can run twice back to back.
- Change:
  - **P2 yielded retry timing:** a requeued feature or manual run now waits
    until the latest retry time of the urgent entries it gave way to that are
    still queued, capped by its own expiry. Before each drain the wait is
    recalculated, so an entry that ran, expired, was cancelled or was dropped
    by a reload no longer holds it back. Tests cover the reviewer's staggered
    table (busy at 0/3, lock free, then 10/11/12/13), the 30 s no-game delay
    and cancelling the urgent entry while the retry waits. `5e118b73`.
  - **P3 expired yielded retry:** expiry of a requeued yielded entry now
    finishes the first pass as `ok`, adds one to the run count and records
    its carried hits once. A newer coalesced request is kept queued and runs;
    ordinary trigger expiry still drops as before. `0c53d592`.
  - **P3 help and docs:** the editor hint, workflow schema docstring,
    `PROJECT_CONTEXT` and `WATCHERS_PROPOSAL` now say queued feature and
    manual runs restart from step 1 after the urgent one, at most twice, and
    warn against setting `yield_urgent` on a workflow with a step that must
    not be repeated. `9ed265ef`; editor test added.
  - **P3 double pass (accepted):** a newer coalesced request during a
    requeued rotation can still give it a back-to-back second pass. Kept as
    accepted because it only fires extra bombs; answered on the thread, no
    code change.
- Verified:
  - Changed Python modules alone: `test_triggers` (69),
    `test_workflow_engine` (52), `test_workflow_safety` (22), `test_autoplay`
    (182), `test_config_safety` (22); also run in parallel with Node tests.
  - JavaScript: `test_dashboard_editors` (19) and `node --test tests/*.cjs`
    (112 passed).
- Unverified / open: simulated tests only; no live bot or device check.
  Previous open items remain: P3-8 (`catch_stars`), P3-10, and the
  `sign_rotation` detector pending owner choice.

### PR #142 review round 2 (code through `24617d25`; branch `frame-loop/7-audit`)

- Problem: a second review round found watcher error limits still spammed when
  the error text varied, input-sent accounting counted a pass abandoned for a
  rerun, self-recording steps lost their hit decisions, a yielded feature or
  manual run ended as `ok` after only part of its work, the drone-suit doc
  overstated the two-slot rules, the watch-list how-to missed a test table,
  switches lost keyboard focus when disabled, and the Statistics card header
  wrapped its buttons inside the card toggle. A live regression also showed a
  Founders-queued `bomb_basic_rotation_all` yielding to an overlapping
  `floor_manager` and reporting `ok` without finishing. Separately, live
  `sign_rotation` hits immediately after crate claims were investigated.
- Change:
  - **Watcher error logs:** log one error line per watcher per minute
    regardless of message text, naming the latest error and how many were
    skipped; error counters still count every failure. `16c87ead`; docs updated.
  - **Input accounting:** count an input only after pause, lock and rerun
    checks pass; clear abandoned-pass input state before rerunning. `fdb1350c`.
  - **Self-recording hits:** keep a self-recording step's own hit decision
    instead of overwriting it with the watcher or fallback text. `576b7318`.
  - **Yielded feature/manual runs:** a queued feature or manual run that yields
    to urgent workflow work stays queued and retries after it, at most twice
    and never past expiry; its origin, priority, claim token, expiry and hit
    decisions are preserved and hits are recorded once on the final pass.
    Timer/watcher runs keep their existing `ok` behavior. `39d5c484`; tests and
    docs updated.
  - **Drone suit docs:** limit the Elixir-every-row and one-suit-swap claims to
    three slots; two-slot runs wear the first two suits. `8deffa4c`.
  - **Watch-list how-to:** consolidate `ORDER`, `EVERY_S`, `NEEDS_MINE`,
    `CHECKS` and `SPEC` into one `TABLE` and update the how-to accordingly.
    `15cbb46c`; throwaway add-a-watcher copy passes 18 tests.
  - **Statistics card header:** make only the title (with its collapse marker)
    the toggle button; Gem, Actions and the info control sit beside it, not
    inside it. Native buttons handle Enter/Space without a duplicate key
    handler. `b538d8b6`; checked at 360 px.
  - **Switch debounce:** use `aria-disabled` instead of the native `disabled`
    property, keeping keyboard focus while the existing per-command 1.5 s
    debounce suppresses repeated taps. `24617d25`.
  - **Sign-rotation investigation (no detector change):** six live
    `sign_rotation` hits fell within 4 s of Founders taps/claims, and before
    and after star-panel reads show unchanged signs; recorded in
    `docs/DEVELOPMENT_NOTES.md` as false hits from the crate reward animation.
- Verified:
  - Python modules alone: `test_watchers` (11), `test_watch_list` (18),
    `test_triggers` (65), `test_workflow_engine` + `test_workflow_safety`
    (74), `test_autoplay` (182); how-to throwaway copy `test_watch_list`
    (18).
  - JavaScript: `node --test tests/*.cjs` (111 passed), including new card and
    title-button tests.
  - Dashboard preview: 360 px layout has no horizontal overflow, title and
    controls are separate; a visited workflow switch keeps focus through the
    debounce and row re-render (`aria-disabled` true, native `disabled` false).
- Unverified / open: simulated tests, probes and preview only; no live bot,
  device or live dashboard check. P3-8 (`catch_stars`) awaits the owner;
  P3-10 (test-only refusal in production save) is intentionally kept. The
  `sign_rotation` detector is left unchanged until the owner chooses a fix.

## 2026-12-23

### Watcher redesign: live results, and a test that depended on the order

- All seven pull requests of [WATCHERS_PROPOSAL.md](WATCHERS_PROPOSAL.md) are
  live. `runtime` equals `main` since 08:31 (`40f7ec6b`); no deploy was rolled
  back. Each had one watched hour or more: no prestige start, no false new run, no
  traceback, no watcher error, frame spacing about 0.434 s.

  | Deploy (2026-12-22/23) | Star tap checks, "star gone" | Other |
  | --- | --- | --- |
  | day before | 568 of 579 (98.1 %) | Lootbug about 11 to 14 an hour |
  | PR 1, 23:22 | 34 of 35 | - |
  | PR 2, 01:29 | - (Starburst) | same runs per workflow as the hour before |
  | PRs 3 and 4, 02:50 | 118 of 122 | 20 watchers |
  | PRs 5 and 6, 06:00 | 26 of 27 | Lootbug 13 bought, 1 banked; first Store visit clean |
  | PR 7, 08:31 | 69 of 69 | 13 Lootbug hits, 13 runs |

- The bomb rotation that gives way after a Founders claim and comes back (PR 7)
  was seen live on 2026-12-23, 10:01:12 to 10:01:20: it gave way to
  `floor_manager`, was queued again (retry 1 of 2) and fired battery, gem,
  cherry, battery and D20 once.
- `tests/test_bot_app_startup.py` failed when it ran in one process with
  `test_freebies` and `test_stars`: it patched the package attribute, while
  `bot_app` imports from `sys.modules`. It now takes its modules with
  `importlib.import_module`. Checked alone and in three groups and orders.

## 2026-12-22

### Final frame-loop audit fixes (code `c0612267`; branch `frame-loop/7-audit`, PR #142)

- Problem: the final Opus audit found inactive workflows still fired from
  watcher hits, triggered runs that only acted recorded no hit text, two
  level misreads could start a false new run, repeated watcher exceptions
  logged every frame, four new editor step types showed raw names, dead
  names and old Freebies settings remained, and several specification and
  how-to passages were stale. Review follow-ups also covered workflow
  condition fields, keyboard card headers, focus retention, queued inactive
  helpers and the dashboard preview's single running workflow.
- Change:
  - **Item 1, runtime commits:** cherry-picked the owner's three live drone
    suit commits (`e2a9a8b3`, `04b1a67f`, `3219bb2f`) and kept both sides of
    the doc conflicts. Behavior is unchanged.
  - **Item 2, P2-1:** `on_watcher_hit` now skips an `inactive` workflow, as
    timers do; manual Run still works. Commit `cc1480ba`.
  - **Item 3, P2-2:** a watcher-started run that ends ok, sent an input and
    noted no hit records the watcher's hit text in `_run_queue`. Commit
    `b1654e13`; tests cover `stats_panel_open`, `challenge_claim` and
    `buff_totem`.
  - **Item 4, P3-1:** level-drop detection requires all three readings below
    `best_level - 5`, so two misreads do not reset the run while three real
    low reads still do. Commit `4ccd6d29`.
  - **Item 5, P3-9:** watcher exceptions log at most once a minute per
    watcher, plus once when the error text changes; error counters still
    count every error. Commit `597ae305`.
  - **Item 6, P3-6/F6:** the editor's step list includes the four watcher
    steps with labels, and condition floor, level and bomb fields show only
    saved values and preserve unset fields. Commit `0ebd8908`.
  - **Item 7, P3-7:** removed the always-`None` freebies `generation`
    parameter, `challenges.TRIGGER`, `buff_zone.TOTEM_WORKFLOW` and
    `PANEL_WORKFLOW`, `screen_cache.slot_time` (and its pending helper),
    `state.star_catcher_last_check_ts`, and retired the four old
    `FREEBIES_FULL_TEMPLATE`, `FREEBIES_FULL2_TEMPLATE`,
    `FREEBIES_CLAIM_TEMPLATE` and `FREEBIES_DETECT_ROI` keys; corrected stale
    worker and thread wording in code and docs. Commit `c0612267`.
  - **Item 8, docs:** corrected the `watch_list` docstring, the AGENTS.md
    watcher-plus-trigger rule, replaced the add-a-watcher bullet with a
    complete numbered how-to, updated the watch-list row count to 23, and
    recorded the old-definition/no-timer and restored-worker rules, the 60 s
    Buy dialog silence, hit-returning rows and the runtime rebase deploy
    rule. Also merged #141 as `acdccab6` and updated PR 6 to merged.
  - **Review follow-ups:** keyboard card headers, focus retention and queued
    inactive helpers (`67974ba7`); preview keeps one running workflow with a
    token guard (`4d04a64b`).
- Verified:
  - Python modules alone: `test_triggers` (55), `test_watchers` (10),
    `test_autoplay` (182), `test_prestige_safety` (35), `test_freebies` (35),
    `test_settings_migration` (17), `test_settings_patch_api` (27),
    `test_config_safety` (22), `test_challenges` (16), `test_screen_cache`
    (72), `test_stars` (74), `test_buff_zone` (50), `test_dashboard_state`
    (7), `test_smart_craft` (88), `test_watch_display` (10),
    `test_drone_suits` (38), `test_game_data` (29), `test_drone_pause`
    (36), `test_suits_pulse` (17), `test_policy_chain_drones` (57); all
    passed.
  - JavaScript: `node --test tests/*.cjs` (109 passed); changed shell (11),
    connection (9), editors (18) and status (24) files also passed alone.
  - Audit probes: `audit_probe.py` 32 tests OK, with inactive watcher hit
    tapping 0; `p_engine.py` shows `stats_panel_open` recording
    `last_hit='HIT TEXT'` and today 1; `p_misc.py` shows both two-misread
    sequences leaving the run and best level unchanged; `p_level.py` reads
    98 mine fixtures with 0 unread. `p_hits.py` is a static step-only check
    and still lists `stats_panel_open` (now covered by the engine fallback)
    and `catch_stars` (left open).
  - Preview probe: two queued `wf_run` commands left only `founders`
    running with `workflows_running='founders'`; after its timer both
    cleared.
- Unverified / open: simulated tests, audit probes and the preview HTTP
  probe only; no live bot, emulator, device or live dashboard Save. P3-8
  (`catch_stars`) is left for the owner's decision and P3-10 (the test-only
  refusal in the production save) is intentionally kept.

### PR 6 round 2 review fixes and PR 139 merge (code `33cd979f`; merge `a8285b7b`; branch `frame-loop/6-dashboard`)

- Problem: round 2 review found that a workflow slug named `star_catcher` or
  `smart_craft` collided with the reserved feature hit keys, any touch end on
  the page cleared the workflow-list hold, and a cancelled Auto Prestige
  confirmation still disabled its switch for 1.5 s. PR 5 (#139) was also
  merged and available.
- Change:
  - Feature hits now use reserved `@stars` and `@smart_craft` keys
    (`_FEATURE_HIT_KEYS` / `_FEATURE_HITS` in `features/workflows.py`), and
    `web/state_builder.py` reads those keys. Workflow validation requires
    slugs not to start with `@`, so those keys cannot collide with workflow
    slugs; tests cover both the reserved keys and slug rejection.
  - The Workflows list hold now uses pointer events only and tracks pointer
    ids that started on `#wf-rows`. Unrelated pointers are ignored; the hold
    ends 400 ms after the last list pointer is lifted or cancelled. Hidden
    pages, window blur, tab changes and a 10 s event-free watchdog clear stuck
    pointers.
  - `cmd()` confirms before changing switch state: a cancelled confirmation
    sends nothing and does not debounce, while a sent command with a toggle
    starts the per-command 1.5 s debounce. Switch markup routes through
    `cmd(command, this)`, and cancelled confirmations leave the switch
    enabled.
  - Merged `fork/main` (`e0b8cc93`, PR #139 including `08b68256` and
    `3ca3f28e`) into the branch as `a8285b7b` without rebasing; the PR #6
    diff against `fork/main` contains only PR 6 changes.
  - Updated `docs/WATCHERS_PROPOSAL.md` and `docs/PROJECT_CONTEXT.md` for the
    on-then-off order, hold reset rules and send-only debounce.
- Verified: changed and neighboring Python modules run alone in independent
  groups all passed, including `test_config_safety` (22),
  `test_watch_display` (10), `test_dashboard_state` (7), `test_triggers`
  (51), `test_stars` (74), `test_smart_craft` (88), `test_autoplay` (179),
  `test_workflow_hit_accounting` (6), `test_arbiter` (20),
  `test_arbiter_cutover` (31), `test_buff_zone` (50), `test_econ` (56),
  `test_lootbug` (29), `test_prestige_safety` (35),
  `test_settings_migration` (17) and `test_star_parity` (23). After the
  commit, `test_dashboard_state`, `test_watch_display` and `test_config_safety`
  ran again (39 tests). JavaScript: `node --test tests/*.cjs` (104 passed);
  the four changed dashboard files together passed 57 tests. Preview probes:
  a cancelled confirmation left the switch enabled with no command or
  debounce; a proper multi-touch sequence kept the hold while finger 1 stayed
  down after finger 2 lifted; a long hold and pointercancel recovered as
  expected.
- Unverified / open: simulated tests and preview probes only; no live bot,
  emulator or device check.

### Merge PR 5 workers into PR 6 dashboard (merge `d8cc68d7`; cleanup `883dad59`; branch `frame-loop/6-dashboard`)

- Problem: PR 6 was stacked on PR 5 and had to absorb its worker-to-workflow
  conversion before review, keeping both branches' intents and the reviewed
  PR 4 facts.
- Change:
  - Merged `fork/frame-loop/5-workers` (`350d8239`) without rebasing or
    rewriting branch history. Conflict resolutions: `README.md` combines the
    workflow restore wording with the runtime line, floor progress/countdown
    and the Level tile having no countdown; `features/watch_list.py` keeps
    the star-sign wording; `tests/test_triggers.py` keeps both the origin
    start-log tests and the restored-worker workflow test.
  - Reconciled queue origin handling in `features/workflows.py` around
    `_current_run_origin(slug, fallback=...)`: start logs and Notices
    continuations use one source, while timer and queue calls keep their
    explicit fallback origin.
  - Removed the now-unused `_referenced_workflows` helper from
    `web/state_builder.py`.
  - Protected the four restored workflows (`founders`, `lootbug`, `freebies`,
    `notices`) in the workflow editor: no delete button, a `restored if
    deleted` hint, and `delWorkflow` refuses with a toast. The editor test
    checks the JS set against Python `WORKER_AUTO_SEEDS`, the hint, the
    missing delete controls and refused deletion, while a custom workflow
    remains deletable.
  - Updated the merged Level-tile status test to expect the shared
    `last detection ... ago` text without a countdown, and documented the
    merged state in `README.md`, `docs/PROJECT_CONTEXT.md` and
    `docs/WATCHERS_PROPOSAL.md`.
- Timing: `record_watch_hit("star_catcher", ...)` was measured on saturn
  with 80 writes to a scratch `TEMP_DIR`: p50 0.264 ms, p95 0.399 ms, min
  0.221 ms, max 0.542 ms. Since p95 is well below 5 ms, the write stays on
  its existing path without moving work off the tap path.
- Verified: all 26 runnable changed Python test modules, plus
  `test_dashboard_state`, run individually (27 modules; `test_bot_startup.py`
  was deleted), 894 tests passed; all JavaScript tests (`node --test
  tests/*.cjs`, 99 passed), with changed `test_dashboard_editors.cjs` (16)
  and `test_dashboard_status.cjs` (18) also run alone. Dashboard preview at
  360x800 and 1440x900: Home and Workflows screenshots captured, Level tile
  has no `.scan-countdown`/`.scan-time` and no tile overflow, and
  `document.documentElement.scrollWidth - window.innerWidth` is 0 on both
  views and widths. Screenshots are under
  `/Users/ctaylor/.jcode/scratch/frame-loop-6-screens/merged/`.
- Unverified / open: simulated tests and dashboard preview only; no live bot
  or emulator check.

### PR 6 dashboard review fixes (code `95e1cd3f71a2`; branch `frame-loop/6-dashboard`, draft PR)

- Problem: the independent review on PR #141 found eight issues (F1-F8):
  state updates reordered rows under a finger; new or morphed workflow editor
  fields omitted shown defaults; bool/select editor defaults disagreed with
  engine missing-key defaults; switch debounce lived on replaced nodes;
  destructive runs had no confirmation; Home showed a due timer as "now"
  while paused; Stars/Smart Craft "today" counters reset on restart; and the
  `helper` state field had no reader.
- Change:
  - **F1:** the Workflows list snapshots its order at page load, when the
    Workflows view opens, or when row membership changes (on rows then off
    rows, saved order within each group). Running/queued only changes the
    badge and border. While a pointer is down on the list and for 400 ms after
    release, state updates are held and the newest state renders afterwards.
  - **F2/F3:** the editor distinguishes untouched loaded fields from new,
    copied, kind-changed or added objects; the latter write their visible
    defaults, including `bomb` on `bomb_count_gt`, Plenty/Transmuter and
    event-snowflakes true. A parity test compares every editor bool/select
    default with the engine's missing-key default.
  - **F4:** switch debounce is keyed per command (1.5 s) and survives row
    re-renders, with id/legacy `onclick` fallbacks.
  - **F5:** `wf_run:prestige`, `wf_run:auto_prestige` and enabling
    `auto_prestige` ask for confirmation before sending the command.
  - **F6:** while paused, Home says the bot is paused (or finishing the named
    current action) and that runs continue after resume, without a `Next`
    timer shown as "now".
  - **F7:** Stars taps and Smart Craft cycles record into one shared
    `state.watch_hits` map, persisted with workflow hits in
    `temp/watch_hits.json` (same day/count rules, star saves throttled to
    5 s, writes serialized and always taking the latest snapshot). The old
    in-memory daily counters are removed from `app_state`, Stars and Smart
    Craft; the dashboard rows read the shared hit fields.
  - **F8:** removed `_helper_slugs` and the unused `helper` field from
    `state_builder` and the preview fixture.
- Verified: targeted Python tests
  (`tools/run_tests.sh tests.test_dashboard_state tests.test_watch_display
  tests.test_stars tests.test_smart_craft`, 176 passed); touched and adjacent
  JavaScript tests (`test_dashboard_connection`, `test_dashboard_editors`,
  `test_dashboard_status`, `test_dashboard_workflow_conditions`,
  `test_dashboard_shell`, `test_dashboard_gem_stats`, `test_dashboard_notices`,
  `test_dashboard_escaping`; all passed); a CDP touch probe against
  `tools/dashboard_preview.py` held a finger on Lootbug's switch while an
  `auto_prestige` update arrived and confirmed the rendered list and row
  order stayed unchanged, then released; preview screenshots at 390x844 and
  1440x900 reported `scrollWidth == innerWidth` (`shots141-review/`).
- Unverified / open: CI on the pushed head; no live bot or emulator check;
  no live dashboard Save. Screenshots cover Home and Workflows at phone and
  wide sizes only.

### PR 6 dashboard review fixes (code `49a31d9f`; branch `frame-loop/6-dashboard`, draft PR)

- Problem: review feedback on PR #141 covered the unified Workflows list
  ordering/folding, trigger wording, Home's single runtime line and warning
  layout, the workflow editor Save round-trip, the preview state, and queue
  start logs always saying `manual`.
- Change:
  - **Unified list:** workflows with triggers, Stars and Smart Craft sort
    together running, queued, enabled and off (saved order keeps ties). Only
    rows without triggers or inactive workflows fold under **On demand**;
    helpers with triggers stay in the main list, and folded rows keep no Auto
    switch. **On demand** uses the shared card toggle, starts closed and
    remembers its state (`cardStates['wf-demand']`). Its count reflects rows
    still in the fold.
  - **Trigger text:** shortened watcher `says` phrases and joined trigger
    parts with commas and one final "or".
  - **Home and phone layout:** removed the hero subtitle and made
    `updateRunState` refresh the one runtime line from state and connection,
    including offline (`No connection to the bot`), waiting/error and warning
    states (`has-warning`). Top-bar chips wrap on phones, the warning chip
    wraps its text, and the connection dot stays beside the run state; no
    horizontal overflow at 360, 390 or 1440 px.
  - **Workflow editor:** Save preserves every shipped definition unchanged
    through validation. Untouched default-valued fields are omitted from the
    patch, every validation condition kind and `star_floor.mode` value
    renders, and `bomb_count_gt.value` is a text field accepting a number or
    `"excess"`.
  - **Preview:** the built-in state now builds the full shipped workflow list
    and watcher diagnostics with replayed runtime instead of five example
    rows; JS tests round-trip all shipped definitions through the editor Save.
  - **Queue origin logs (item 8):** `_run_workflow` takes `origin`, queue runs
    pass their entry's origin and timer runs pass `"timer"`, so the `starting`
    line names `watcher`, `timer`, `feature` or `manual` without changing run
    semantics. Tests cover each origin.
- Verified: full Python suite (`OBELISK_NO_DEVICE=1 uv run python -B -m
  unittest discover -s tests -v`, 3063 tests passed), all JavaScript tests
  (`node --test tests/*.cjs`, 89 passed), and dashboard preview at 360x800,
  390x844 and 1440x900 with replayed runtime; every captured view reported
  `scrollWidth == innerWidth`. Screenshots are under
  `~/.jcode/scratch/shots141-fix`.
- Unverified / open: no live bot or emulator check (preview and simulated
  tests only); editor Save is covered by the JS fixture, not a live dashboard
  save.

### Dashboard list and Home line (PR 6; code `ca14fb2a`; branch `frame-loop/6-dashboard`, draft PR)

- Problem: [WATCHERS_PROPOSAL.md](WATCHERS_PROPOSAL.md) PR 6. The dashboard
  still had a Home **Features** card, a separate Workflows-tab **Watchers**
  card and old workflow rows, with no one place showing what runs now and what
  is next on Home.
- Change: the Workflows view now has one list: triggered workflows, then
  Stars and Smart Craft rows, sorted running, queued, enabled and disabled;
  workflows without triggers, helpers (`call_workflow` / `trigger_workflow`,
  including nested `if` branches, skipping disabled steps) and inactive
  workflows fold under **On demand**. Each row shows server-built
  `trigger_text` from `watch_list.watchers().says` and the timer interval,
  the next timer, and the last hit with today's count from the existing hit
  record; Stars taps and Smart Craft started cycles have new in-memory daily
  counters. Home gains one runtime line: what runs now, the next scheduled
  work (or that it waits for a trigger), and capture/input fallback or
  stale-frame warnings. The old Home Features card and Workflows-tab
  Watchers card are removed; watcher diagnostics are one folded card under
  More (last hit age, rate, cost, errors). `state_builder` adds
  `trigger_text`, `helper`, `frame_age_s` and the daily counters.
- Removed tests: the old feature-switch, Watchers-card and old workflow-row
  assertions in `tests/test_dashboard_status.cjs`; replaced by tests for the
  unified list, sorting/folding, Home warnings, daily counts, escaping and
  More diagnostics. `tests/test_dashboard_state.py` covers trigger text,
  helper detection, frame age and state fields; Stars/Smart Craft daily
  counters have regression tests. `tools/dashboard_preview.py` fixture and
  mock `wf_run:` updated.
- Verified: `tools/run_tests.sh tests.test_dashboard_state
  tests.test_smart_craft tests.test_stars tests.test_auto_resume` (178 tests
  passed); `node --test tests/*.cjs` (86 tests passed); dashboard preview at
  390x844 and 1440x900, with real mouse clicks verifying Auto/Stars switches,
  Run, On demand fold, Home line and workflow editor field edit.
- Unverified / open: no live bot or emulator check (preview and simulated
  tests only). Stars/Smart Craft daily counters reset on process restart
  (they are in memory only). Workflow editor Save in the preview still fails
  on the shipped `arch_read` definition (`sleep_after: expected finite number
  >= 0`), an existing editor/default validation mismatch; editing a field
  itself was verified without saving. Warning text can wrap the Home runtime
  line; no live layout check beyond the preview screenshots.

### Workers to workflows (PR 5; code `27d4f1e9` Founders, `bb85cbd2` Lootbug, `0236d0ca` Freebies, `279f8fef` Notices; branch `frame-loop/5-workers`, draft PR)

- Problem: [WATCHERS_PROPOSAL.md](WATCHERS_PROPOSAL.md) PR 5. Founders,
  Lootbug, Freebies and Notices still ran as independent daemon workers with
  their own timers, switches, start/wake logic and dashboard tiles, beside the
  frame loop and the workflow trigger engine.
- Change: Founders, Lootbug, Freebies and Notices are now shipped workflows
  (all off by default): `founders` on `founders_crate`, `lootbug` on
  `lootbug_visible`, `freebies` on `freebie_gauge` (300 s cooldown) plus a
  fixed 3 h timer, and `notices` on `notice_visible` (every 30 s). Each runs
  one bounded step (`claim_founders`, `buy_lootbug`, `claim_freebies`,
  `dismiss_notices`) on fresh `wf_scr` frames under the workflow lock. Founders
  queues the urgent bomb rotation after each claim; Lootbug no longer has a
  separate Founders priority; Notices uses `workflows.take_lock()` before its
  first archive attempt and queues one follow-up run when notices remain.
  `WORKER_AUTO_SEEDS` carries the old `startup_defaults` choices into missing
  workflow Auto entries before retirement. Removed worker threads, startup
  wake logic, dashboard tiles/switches/countdowns and state fields. The
  persistent Notices inbox and More badge stay; Freebie-Gems statistics follow
  the `freebies` workflow Auto switch. Updated settings descriptions, README,
  [NOTICES.md](NOTICES.md), [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md) and the
  watcher build plan.
- Retired settings (migration keeps saved files readable until the next save):
  `FOUNDERS_ENABLED`, `FOUNDERS_CHECK_INTERVAL_S`,
  `FOUNDERS_CHECK_INTERVAL_S_FIRST`, `FOUNDERS_CHECK_INTERVAL_S_SLOW`,
  `FOUNDERS_BUSY_RETRY_S`, `FOUNDERS_TEMPLATE`, `FOUNDERS_MATCH_THRESHOLD`,
  `FOUNDERS_SCREEN_REUSE_AGE_S`, `FOUNDERS_LOG_LEVEL_BUSY`;
  `LOOTBUG_CHECK_INTERVAL_S`, `LOOTBUG_INTERVAL_VARIANCE_PCT`,
  `LOOTBUG_BUSY_RETRY_S`, `LOOTBUG_LOCK_WAIT_S`,
  `LOOTBUG_SCREEN_REUSE_AGE_S`, `LOOTBUG_SHARED_SCREEN_SLOT`,
  `LOOTBUG_OWN_SCREEN_SLOT`, `LOOTBUG_TRIGGER_FOUNDERS_ON_BUY_FAILURE`,
  `LOOTBUG_FOUNDERS_LOOKAHEAD_S`; `FREEBIES_CHECK_INTERVAL_S`,
  `FREEBIES_CHECK_INTERVAL_S_FIRST`, `FREEBIES_CHECK_INTERVAL_S_SLOW`,
  `FREEBIES_SAFETY_INTERVAL_S`; `NOTICES_ENABLED`,
  `NOTICES_CHECK_INTERVAL_S`, `NOTICES_INTERVAL_VARIANCE_PCT`,
  `NOTICES_RETRY_S`.
- Decisions: the action lock is still taken at the first workflow input, so
  watcher scans stay lock-free and Smart Craft yields via
  `workflows_waiting`; failed taps never count; the Notices archive must be
  saved before its tap; no local configuration files were changed.
- Review round 1 (`bac2614d` PR 3 merge; `4031ae61` startup import;
  `2f9b4d05` watcher real-frame checks and 30 s `notice_visible`; `60b7edb3`
  Lootbug normal step outcomes; `1284a932` Freebies leave-after-tap and
  context restore; `a54830e4` restored real-frame Store/Founders/Lootbug
  tests; `15266daa` diagnostic Gem statistics tests; `cd553f81` legacy
  Founders settings migration; `cf3eb227` hit accounting; `055dddc0` legacy
  Founders Auto seeding; `3ec7ec1f` live screenshot slot lists; `7c03ecb0`
  startup test restores `state.cfg` for replay tests): fixed the bot
  startup crash, made Lootbug and other watchers read the grey shared Frame
  with real templates and let errors propagate, stopped Lootbug normal
  outcomes from being step failures, made Freebies leave the Store only after
  this run tapped and restored `_ctx` on exceptions, restored the real-frame
  Store and audited action tests, ported the two Freebies statistics
  integration tests to the workflow switch, added saved-choice seeding and
  hit-accounting tests, and replaced dead worker slots in
  `SCREENSHOT_VIEWER_FILES`, the web fallbacks, the stuck-guard frame list
  and the dashboard help text.
- Verified (simulated, targeted): feature/trigger/statistics/screenshot group
  219 tests OK; config/workflow-engine/strategy group 317 tests OK; remaining
  feature consumers 533 tests OK and `tests.test_autoplay` 178 tests OK in its
  own run (a parallel run under CPU load had timing-only Event tests fail);
  dashboard JavaScript 86 tests OK; `test_bot_startup` with `test_replay` and
  `test_incident_deep_delve_menu_retry` 20 tests OK. This branch is based on
  PR 3; at round 1 it was not yet reconciled with PR 4 and it has not been
  tested in the real game; no live bot or device action was run.
- Merge reconciliation (`fork/main` `beae1855`, PR 4 and PR #140 review
  fixes): kept `game_running`, `floor_look`, `level`, the frame-backed stuck
  guard and the notices test frame; combined both retired-settings and
  validation lists; kept the converted worker removals and workflow-era
  dashboard/docs; extended the real-frame watch-list test with real
  Freebies/Lootbug/Founders/Notices crops and open sign-rotation and star-buff
  park gates. Re-ran 212 + 476 + 197 Python tests in three named groups and
  all 87 dashboard JavaScript tests OK (simulated; no live device).
- Review round 2 (`0d011ebf`): Problem: a saved `user_workflows.json` made
  before PR 5 lacked the converted worker definitions; `seed_saved_auto`
  needed to tolerate a null or list settings document and leave unreadable
  files for the next start; a Notices continuation forgot its run origin; an
  open Lootbug Buy dialog kept the watcher retrying a bounded search that
  could not finish; Founders could tap after cancellation during its guard;
  and dead imports/counters, an unchecked Founders test fixture, a Freebies
  inner-test cleanup and the notice cadence docs remained.
- Change: `load_workflow_definitions` restores missing `founders`, `lootbug`,
  `freebies` and `notices` definitions with one warning while keeping a saved
  definition for those slugs; `seed_saved_auto` treats null/list documents as
  defaults without writing, logs unreadable/unparsable files and writes
  nothing so the next start retries. A Notices `more` continuation keeps
  `watcher` or `manual` origin (a watcher follow-up stops when Auto is off;
  a manual continuation stays manual). After an exhausted Lootbug Buy search
  the watcher ignores an open Buy dialog for 60 s while a visible Lootbug
  still hits (a banked counter only when the dialog is not matched). Founders checks `cancelled()` after its guard and
  before the tap. Removed unused imports and write-only Lootbug, Founders and
  Freebies counters; made the Founders crate fixture assert it loads; ran the
  Freebies child test's cleanups so its `gem_statistics` stub does not stay
  in `sys.modules`; corrected README, NOTICES and PROJECT_CONTEXT cadence and
  restore wording to the 30 s `notice_visible` watcher.
- Tests: named group of 247 Python tests
  (`test_config_safety`, `test_triggers`, `test_workflow_auto_seed`,
  `test_strategy_store`, `test_lootbug`, `test_founders`, `test_freebies`,
  `test_notices`, `test_action_results`) OK and all 87 dashboard JavaScript
  tests OK. The reviewer's 30-minute `buybox` simulation improved from 106
  runs / 530 taps / 87% lock held to 40 runs / 200 taps / 31% lock held.
  Simulated only; no live device, game or bot run.
- Review round 3 (`08b68256`): Problem: 46 tests in 13 modules wrote into
  the worktree's `temp/` files; a failed worker Auto write still migrated
  `startup_defaults` out of `user_settings.json` and could lose a saved
  worker choice; Lootbug could tap after cancellation during detection,
  before popup close, before a banked `All` tap and before the normal
  Lootbug tap; an exhausted banked run left the Buy dialog visible to the
  watcher; a Notices failure after some dismissals lost their hit record;
  and the Notices cadence and first-input lock exception were documented
  wrongly or incompletely.
- Change: `tests/frame_helpers.isolate_temp` points `settings.TEMP_DIR` at
  a scratch directory for the affected test classes, `_store` tests redirect
  the Auto file, and `_write_auto_data` refuses the repository's
  `temp/workflow_auto.json` under `OBELISK_NO_DEVICE=1` while redirected
  test paths still write. `seed_saved_auto` returns an `AutoSeedResult`
  with `persisted`; `strategy.ensure_store` postpones
  `settings_migration.migrate_file` until the seed is persisted and logs
  the postponement. Lootbug checks cancellation at the four new points
  and suppresses an open Buy dialog after a banked exhausted search;
  `_step_dismiss_notices` records completed dismissals in a `finally`
  block with `outcome` defaulting to `failed`. Corrected
  [AUTOPLAY.md](AUTOPLAY.md) and [DEVELOPMENT_NOTES.md](DEVELOPMENT_NOTES.md)
  to the 30 s `notice_visible` watcher, documented the failed-archive lock
  exception in [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md), and noted that a
  missing or invalid workflow file at startup selects built-in definitions
  in [RELIABILITY.md](RELIABILITY.md). `WATCHERS_PROPOSAL.md`'s row (`300 s`
  now, `30` new) is accurate and was left as the design record.
- Tests: 107 tests in `test_workflow_auto_seed`, `test_lootbug`,
  `test_strategy_store` and `test_workflow_hit_accounting` OK; a grouped
  run of the 17 affected modules 2368 tests OK; the 69-module write audit
  2357 tests OK with no `WRITE` line and identical `temp/` and `config/`
  snapshots; all 87 dashboard JavaScript tests OK. Named isolated module
  runs all passed; `test_autoplay` hit the existing timing-only
  `EventSlotsTest.test_next_frame_is_taken_during_the_hold` on one loaded
  run and passed in the broad run and a lone rerun. Simulated only; no
  live device, game or bot run.

### Drone suits: Frogger instead of Veinseeker below the minable veins (owner, runtime)

- Owner 2026-12-22: "if out of the depth where veins can even be mined then use frogger in the place of veinseeker."
- Change (features/policy/drones.py `_for_depth`, features/beliefs.py, game/zones.py `veins_last_floor`): on an exact floor below the last unlocked vein zone, "otherwise" is Elixir + Void + Frogger. The depth comes from the export's `vein_researched_array` (12 at 21:32, Jurassic, floor 78), else `veins_unlocked_to` (66 locally, lower than what is unlocked). The vein farm row keeps Veinseeker.
- Limits: the last floors of the World 3 zones (78, 84, 90, 96, 102) are inferred from the ore chains. After a new zone is unlocked, the change follows the next stats export.
- Checks: new tests in test_policy_chain_drones. Not yet seen in game.

### Drone suits: three worn at once (owner, runtime)

- Owner 2026-12-22: "It is now possible to have 3 drone skills at once ... update support to handling 3 in all cases."
- Problem: two slots were hard-coded in the row validation, the grid check, the Suits page check, the swap loop and `settle`. With three worn, every visit would have stopped at "3 suits read as equipped" or "Suits tab not reached".
- Change (config/strategies.py, features/drone_suits.py, features/policy/drones.py): rows name two or three suits in priority order. Third suits (owner's rule, 2026-12-22: the first of Elixir, Void, Veinseeker not already in the pair): Elixir for vein farm, Plenty and golden clears; Void on a star park; Veinseeker otherwise. The interim switcher's `PAIRS` match. The slot count comes from the "Capped!" tiles, so a two-slot account still wears the first two.
- Checks: new tests in test_drone_suits (swaps with three and two slots, an unowned suit, a failed equip, the grid rules, a real frame with a third ring drawn on it); the drone, strategy, arbiter, autoplay, replay and settings tests. Not yet seen in game: a real three-slot Suits tab.

### Frame-loop facts review fixes (PR #140 review; code `fd4c7a96`, `365aff6f`, `0edd98a5`, `e3f85f7a`, `4d0a9034`, `7e389294`)

- Problem: PR #140 review found the `game_running` row passed a BGR frame to
  a gray template match and raised on real frames; level freshness had
  per-reader rules; two clearing tests asserted after their state patch
  ended; the `game_running` watch row had no gap hook; the Level tile still
  showed a scan countdown although its watcher runs every 5 s; and the
  parallel force-check test passed without `_check_lock`.
- Change: `core.vision.to_gray` converts colour frames for the shared gray
  matchers and `game_state.check` reads `frame.gray`; added
  `tests/test_vision.py` and a real 1600x900 BGR watch-list run over 32 s
  in `tests/test_watch_list.py`. `detect_level.current_level(now)` is the one
  120 s freshness rule used by the aging check, `prestige_level_detect`,
  `run_tracker.prestige_due`, `prestige_hold.reasons_now`, workflow level
  conditions and the dashboard state. Both clearing tests assert inside the
  patch context. `game_state.on_gap` marks the game stopped and clears the
  miss streak after 15 s without a frame; short gaps and a single failed
  capture change nothing, and the no-frame hold tests model a recent frame
  age. Removed `detect_level_next_check_ts` and the Level tile countdown;
  the tile shows a plain last-detection age line while floor and feature rows
  keep countdowns. The parallel force-check test waits until the second
  thread reaches the wrapped real `_check_lock`.
- Tests: named module runs covered `test_vision`, `test_watch_list`,
  `test_game_state`, `test_watch_loop`, `test_prestige_safety`,
  `test_prestige_hold`, `test_autoplay.RunTrackerTest`, `test_workflow_engine`,
  `test_auto_resume`, `test_detect_floor`, `test_bot_app_startup` and
  `test_lootbug`; the BGR matcher test failed on the old code (`cv2` type
  error) and the clearing tests failed with the clearing lines removed;
  the parallel test failed with `_check_lock` removed. Dashboard JavaScript
  tests passed 87 of 87; simulated only, no live device or bot run.
- Unverified live: the frame-loop review fixes on a real emulator/game
  session; PR #140 remains a draft. Item 6 (F5) was answered in the thread:
  PR 5 follows directly.

### Frame-loop facts and consumers (PR 4; code `3ba79989`, `1fc28334`, `f8949a4b`, `e79fb612`, `789e939a`, branch `frame-loop/4-facts`, draft PR)

- Problem: [WATCHERS_PROPOSAL.md](WATCHERS_PROPOSAL.md) PR 4. Level and floor
  tracking and game-running detection still had worker threads, screenshot
  slot lists and cache-age settings, and `get_latest_cached_screen` ranked
  slots; Floor Auto could read a pre-wake frame, the stuck guard went silent
  without frames, and the notices test captured its own fallback slot. The
  PR 3 review also found that `stars.check` swallowed an error before the
  watch-list error counter and that a partly rainbow set ended the time
  without a hit/log.
- Change: the watch list adds `game_running` (`core.game_state.check`, every
  1.5 s, `needs_mine=False`), `floor_look` (every 1 s, keeps the 10 s picture
  interval) and `level` (every 5 s). `game_running` is the only row checked
  while the game is recorded as not running; other rows get their `on_gap`
  hook. Its miss grace is 45 s, and `is_game_running()` reads the recorded
  fact (False when the newest Frame is over 15 s old or during an emulator
  restart); `force=True` still captures `game_scr`. `level_detect(frame)` is
  the only HUD digit reader, feeds `run_tracker.note_level` once, keeps the
  60 s XP sample and the 120 s stale limit; `prestige_level` runs after it on
  the same Frame without parsing digits. `detect_level` and `detect_floor`
  have no worker threads; `start()` only loads templates/profiles.
- Consumers: Floor Auto reads `frames.latest(max_age=interval)` every
  `FLOOR_AUTO_CHECK_INTERVAL_S` (default now 5 s), returns
  `unknown (no frame)` instead of capturing a fallback, and after `wake()`
  uses `frames.wait_after(wake_ts, timeout=WAKE_RETRY_S, max_age=interval)` so
  a frame from before the park cannot confirm the old floor; its confirm/tap
  still captures `floor_auto_scr`. The stuck guard reads
  `frames.latest(max_age=CHECK_S * 2)` and logs one `[STUCK] no new frame for
  60 s` warning while `frames.age() >= 60` (not during an emulator restart,
  re-armed by a fresh frame); its `act` recovery still captures fresh
  `stuck_scr` frames. Items' Level Capped check reads
  `frames.latest(max_age=120.0)` and treats no frame as capped. The notices
  Test detection endpoint reads `frames.latest(max_age=NOTICES_SCREEN_REUSE_AGE_S)`
  and returns 503 while waiting for a frame instead of capturing
  `notices_test_scr`.
- Stars addendum: `stars.check` logs, resets and re-raises an error so the
  watch-list error counter sees it. The `rainbow` watcher judges the newest
  three frames: whenever at least one of the three is rainbow it returns a hit
  and logs/saves a burst (`rainbow start` on the first all-rainbow frame,
  `rainbow burst` otherwise), even when the mixed set ends the rainbow time.
- Retired settings (`settings_migration.RETIRED`):
  `RUNNING_CHECK_CACHE_AGE_S`, `RUNNING_ACCEPT_SLOTS`,
  `DETECT_LEVEL_INTERVAL_S`, `DETECT_LEVEL_CACHE_MAX_AGE_S`,
  `DETECT_LEVEL_OWN_SCREEN_SLOT`, `DETECT_LEVEL_ACCEPT_SLOTS`,
  `DETECT_FLOOR_CACHE_MAX_AGE_S` and `DETECT_FLOOR_ACCEPT_SLOTS`;
  `get_latest_cached_screen` and slot ranking go (the viewer's
  `latest_cached_png` orders published files itself).
  `NOTICES_SCREEN_REUSE_AGE_S` remains as the frame age limit.
- Tests: `tests/test_floor_auto.py` dropped the old fresh-capture fallback
  test (that fallback is intentionally gone) and covers `frames.latest` and
  the wake wait; `tests/test_screen_cache.py` dropped the
  `get_latest_cached_screen`/pending-ranking tests (helper and ranking
  removed), checks the viewer's newest published slot, checks future-mtime
  tolerance through `get_cached_screen`, and uses the written `founders_scr`
  slot for device rebinding; `tests/test_screenshot_consumers.py` dropped
  level-cache/reuse tests; `tests/test_watch_list.py` checks each row's
  detector, interval and mine requirement. Updated `test_items`,
  `test_notices`, `test_stuck_guard`, `test_settings_migration`,
  `test_autoplay`, `test_stars` and `test_replay`; added
  `tests/test_bot_app_startup.py`. Named module runs passed 747 Python test
  executions (some overlap) and 86 dashboard JavaScript tests; simulated
  only, no live device or bot run.
- Unverified live: the frame-loop cadences, `game_running` grace, no-frame
  warning and each consumer's behaviour on a real emulator/game session; PR 4
  is still a draft and has not been deployed.

### Watch list on the frame loop (PR 3; code `c3f4f3a7`, review fixes `41922baf`, branch `frame-loop/3-watch-list`, draft PR)

- Problem: [WATCHERS_PROPOSAL.md](WATCHERS_PROPOSAL.md) PR 3. Watchers lived
  in a mutable registry with their own `STAR_CATCHER_INTERVAL_S` cadence and
  fast-only ticks; stars owned floor offers and the registry, and each feature
  registered itself from a worker hook. That tied checks to Stars being on and
  left several periods in one loop.
- Change: new `features/watch_list.py` is the one ordered table (17 watchers:
  `stars`, `floor_banner`, `sign_rotation`, `prestige_level`, `star_buff_start`,
  `star_buff_end`, `exp_buff`, `buff_bomb_recharge`, `starburst_buff`,
  `resource_panel`, `buff_zone_capture`, `drone_pause`, `super_star_log`,
  `rainbow`, `stats_panel_closed`, `challenge_ready`,
  `freebie_gauge`). `features/watch_loop.py` calls `watch_list.run(frame)` (or
  `run(None)` on a failed capture or emulator restart). `features/watchers.py`
  has the new `Watcher` (`check`, `every_s`, `needs_mine`, `says`, optional
  `on_gap`) and `run`; the old registry/tick API and fields are gone. Due
  watchers run in list order; a hit records status and calls
  `workflows.on_watcher_hit`; an error or a check over 150 ms is logged and
  counted without stopping the others (slow logs at most once a minute per
  watcher). `watch_list.names()` is the caller API; the old `watchers.NAMES`
  shim is gone.
- Stars and offers: `stars.check(frame)` replaces `on_frame`; `stars.on_gap()`
  resets the stream and releases the rainbow hold on a frame gap or game not
  running, replacing `on_frame(None)`. Off-mine frames still update the stream,
  end tracks and status, while star taps, colour masks and audits stay
  mine-only. `catcher.clear_last()` clears only the remembered star set on
  reset and when no set is built; the `rainbow` watcher owns the rainbow time
  from the newest three published frames.
  `floors.offer_hud_frame` became `floors.sign_rotation_check`, and
  `floor_manager` has a `sign_rotation` trigger (urgent, expires 60 s, default
  cooldown 15 s). `stars` and `floor_banner` have `needs_mine=False`.
- Retired settings: `STAR_CATCHER_INTERVAL_S` (the Stars tile `interval_s` now
  reports `watch_loop.PERIOD_S`) and `FREEBIES_GAUGE_EVERY_S` (the gauge watcher
  runs every 10 s). Both are in `settings_migration.RETIRED`, and removed from
  defaults, validation, overrides, API and UI hints. The old
  `register_watcher` hooks were removed from challenges, detect_level,
  buff_zone, freebies and resource_panel.
- Decisions: ordering keeps `stars` before `drone_pause` and `starburst_buff`
  (same previous-frame state lag) and `floor_banner` before `sign_rotation`
  (same-frame floor first). `floor_banner` and `sign_rotation` now run after
  the star check on the same Frame, so their workflow queueing follows that
  frame's passive star taps. `stars` also runs when Stars is off or paused so
  it can reset and report status, while the other watchers keep running (the
  old host skipped all of them).
- Until PR 5: `_freebie_gauge` calls `freebies.gauge_detect` and
  `freebies.request_visit` directly because the freebies workflow does not
  exist yet; `request_visit` keeps the `FREEBIES_CHECK_INTERVAL_S_FIRST`
  cooldown. No local configuration files were changed.
- Review fixes (`41922baf`): `core.frames.recent(3)` keeps the newest three
  published Frames, oldest first. `catcher.rainbow_detect` judges those three
  directly: fewer than three, any off-mine frame or a first-to-last span over
  3 s leaves the rainbow time unchanged; all three rainbow start or keep it
  running; otherwise it ends. The `rainbow_burst_log` row is now `rainbow`.
  Every detector check takes a Frame directly (no per-watcher adapters);
  `drone_pause.detect` and `catcher.super_star_detect` return hit text.
  `stars.py` drops the unreachable `frame is None` branch and unused
  `last_tick`. New tests cover real table wiring, floor-tracker calls, rainbow
  recent-frame rules and `clear_last()` leaving the rainbow time alone, using
  `tests/frame_helpers.make_frame`.
- Verified (simulated): before review fixes, 28 modules (`test_watchers`,
  `test_watch_list`, `test_watch_loop`, `test_watch_display`, `test_stars`,
  `test_frames`, `test_star_sand`, `test_sign_rotation`, `test_challenges`,
  `test_stats_panel`, `test_resource_panel`, `test_autoplay`,
  `test_prestige_safety`, `test_buff_zone`, `test_freebies`,
  `test_settings_migration`, `test_settings_patch_api`, `test_detect_floor`,
  `test_screenshot_consumers`, `test_config_safety`, `test_drone_pause`,
  `test_replay`, `test_transmute_hold`, `test_workflow_engine`,
  `test_workflow_safety`, `test_triggers`, `test_floor_auto`, `test_auto_resume`)
  982 tests OK. After review fixes, the 18 affected modules (`test_frames`,
  `test_watch_list`, `test_watchers`, `test_watch_loop`, `test_stars`,
  `test_autoplay`, `test_buff_zone`, `test_resource_panel`, `test_detect_floor`,
  `test_challenges`, `test_stats_panel`, `test_prestige_safety`,
  `test_drone_pause`, `test_sign_rotation`, `test_freebies`,
  `test_settings_migration`, `test_settings_patch_api`,
  `test_screenshot_consumers`) 620 tests OK; dashboard JavaScript `node --test
  tests/test_dashboard_editors.cjs
  tests/test_dashboard_status.cjs tests/test_dashboard_shell.cjs
  tests/test_dashboard_connection.cjs tests/test_dashboard_workflow_conditions.cjs
  tests/test_dashboard_escaping.cjs` 54 pass. Not verified live: no device or
  bot run; real capture cadence, workflow queue timing and the dashboard
  against a live bot remain open. Draft PR against `main`.

### Workflow triggers in the engine and no Workflows master switch (PR #137; code `61ac1448`, merge and review fixes `c6aaa626`)

- Problem: the Workflows master switch duplicated per-workflow Auto, and watchers carried their own trigger/priority/expiry/cooldown fields while workflows carried a single `interval_s`. That split made watcher-driven workflows differ from timer workflows and blocked the one watch list in [WATCHERS_PROPOSAL.md](WATCHERS_PROPOSAL.md).
- Change: a workflow's `triggers` list holds watcher triggers (`watcher`, optional `priority`, `expires_s`, `cooldown_s` default 15 s) and at most one timer (`every_s`, optional `variance_pct`); old `interval_s`, `interval_variance_pct`, `display` and `Watcher` trigger fields are rejected/removed. Load and reload validate watcher names against `features.watch_list.names()` and translate old saved definitions: active timed workflows get a timer, inactive and old `manual_only` definitions drop it, and shipped watcher triggers are restored (with shipped `inactive` and `enabled_default` when watchers are added); saved `workflow_auto.json` choices still win. Each workflow's Auto switch controls its triggers only; Auto off cancels the running top-level workflow, while a queued timer or watcher run is re-checked after `_run_top` is set and dropped if Auto is off. Empty `triggers` means on demand only; `manual_only` was removed from validation, definitions, engine, state, dashboard and editor. Queue entries carry an explicit `origin` (`watcher`, `feature` or `manual`): a dashboard click or feature `queue_run` merged into a watcher entry keeps that explicit origin and still runs. `workflows.on_watcher_hit(name, hit)` applies the switch (strategy for the six policy workflows), pause (no queued hit and no cooldown while paused), cooldown (stamped only when `queue_run` returned True) and `queue_run(source="watcher <name>", origin="watcher")`. Normal triggered runs are listed in `workflows_waiting` only after an attempt returned busy, like timer runs. The master switch is removed from state, commands, settings, API and dashboard; saved `startup_defaults.workflows_enabled: false` stays readable and starts the bot paused, holding auto-resume until any resume command (including a pause toggle to running, cleared before the unchanged-state return); `/api/state` reports no countdown during the hold. Watcher names are also validated when saving `/api/config/workflows/full`, and the retired `grainbow` name was removed from the watch list names. `take_lock()` was added for steps that save before their first tap. The workflow editor edits triggers and rejects a second timer before collecting or losing watcher row edits. The Workflows and Watchers lists keep their existing layout until PR 6.
- Merge: `fork/main` PR #136 (frame loop and `features/stars.py`) merged in `c6aaa626`; its watcher registration no longer passes the removed trigger fields.
- Decisions: `freebie_gauge` keeps its direct `freebies.request_visit` action until PR 5, with its old watcher cooldown checked in `request_visit` (`FREEBIES_CHECK_INTERVAL_S_FIRST`). Normal triggered runs stay `normal` priority until PR 5; only the existing urgent watchers use urgent. No local configuration files were changed.
- Verified: final targeted Python set (31 modules: workflow safety/engine, prestige safety, lock-at-input, autoplay, freebies, buff zone, dashboard security, settings patch API/migration, stuck guard, stars/frames/watch loop, replay, transmute hold, econ, challenges, watchers, triggers, auto resume, config safety, archaeology, drone pause/suits, watch display, autofire, resource/stats panel, detect floor) 1246 tests OK. Affected JavaScript dashboard tests (`node --test tests/test_dashboard_workflow_conditions.cjs tests/test_dashboard_status.cjs tests/test_dashboard_editors.cjs`) 34 pass. Offline preview at 390 px from the pre-review head showed no master switch, workflow rows and the trigger editor; no live bot or device check was run. Existing saved workflow definitions translate on load after deploy.

### Frame loop: one thread captures and stars move onto it (branch `frame-loop/1-loop`, PR 1; commits `1c01c462`, `1fb385b5`)

- Problem / goal: [WATCHERS_PROPOSAL.md](WATCHERS_PROPOSAL.md) PR 1. The Stars
  worker and the star stream both captured frames, and the stream stopped off
  the mine or with Stars off; the proposal makes one frame loop the source of
  frames for stars, floor offers, watchers and `transmute_hold`.
- Change: new `core/frames.py` (immutable `Frame` and the latest-frame store:
  `publish`, `latest`, `wait_after`, `age`, `off_mine_since`) and
  `features/watch_loop.py` (one daemon thread, 0.43 s slot `star_stream_scr`,
  `hurry()` for rainbow confirmation, 2 s retry after a failed capture or an
  emulator restart; it runs also while paused, with Stars off and while the
  game is not running). `features/star_stream.py` becomes `features/stars.py`
  (`on_frame`, `toggle`, watcher registration and the existing star/rainbow
  tracking); `features/star_catcher.py` is removed, along with shadow mode,
  `STAR_STREAM_MODE`, `STAR_CATCHER_SETTLE_S`, the old `grainbow` watcher and
  `tools/shadow_compare.py`. `features/transmute_hold.py` now waits on
  `core.frames` and `watch_loop.PERIOD_S`. `bot_app.py`, settings/validation,
  dashboard settings, `tools/replay.py` and tests are updated.
- Review fixes (`1fb385b5`): a failed capture, a `get_screen` exception or an
  emulator restart now calls `stars.on_frame(None)`, which ends any rainbow
  hold and resets the buffer, tracks and `frame_ts` at once with the old
  status text. The retired `STAR_STREAM_MODE` and `STAR_CATCHER_SETTLE_S` keys
  are in `settings_migration.RETIRED`, so saved values load without a warning
  or `DROPPED` entry.
- Not changed: watcher tick cadence (`STAR_CATCHER_INTERVAL_S`, fast watchers on
  every frame), the `star_stream_scr` slot, `state.star_catcher_*` fields and
  the `star_catcher_toggle` command. `STAR_CATCH_LEAD_MS` stays live.
- Tests: new `tests/test_frames.py` and `tests/test_watch_loop.py`;
  `tests/test_star_stream.py` renamed and rewritten as `tests/test_stars.py`;
  `tests/test_star_catcher.py` removed (its observe coverage moved into
  `test_stars.py`; burst-only tests had no code left) and the old grainbow-mode
  test removed from `tests/test_drone_pause.py` with the watcher. Settings and
  dashboard fixtures updated for the removed keys.
- Checks: `tools/run_tests.sh tests.test_frames tests.test_watch_loop
  tests.test_stars tests.test_transmute_hold tests.test_autoplay
  tests.test_drone_pause tests.test_settings_patch_api tests.test_buff_zone
  tests.test_detect_floor tests.test_replay tests.test_watchers
  tests.test_workflow_safety` and `node --test
  tests/test_dashboard_editors.cjs tests/test_dashboard_status.cjs
  tests/test_dashboard_connection.cjs` pass (simulated only). Not run live:
  capture cadence, tap latency and the loop beside workflows.

### Docs: design for one frame loop, one watch list and workflows with triggers (owner)

- Owner 2026-12-22: consolidate the watchers into the one loop grown from the star worker, without per-worker screenshot caches; then consider unifying workers and workflows in the UI.
- Change: [WATCHERS_PROPOSAL.md](WATCHERS_PROPOSAL.md) rewritten. The loop, the watch list and the rule "a fresh watcher hit is authoritative, no extra confirming screenshot; mining, pulse and star clicks have their own safety" are accepted, and so are workers as workflows with `triggers`, the single dashboard list and the removal of the Workflows master switch (owner, same day). The document now holds a build plan of seven pull requests. No code changed.
- Checks: detector costs and workflow run times measured offline and from `bot.log*`. No tests run (docs only).

### PR #135 review fixes: gRPC recovery, veins_by_level, Upgrade Pickaxe icon (runtime)

- CI: `test_challenges.test_workflow_step_is_first_and_valid` expected the Demonite challenge first. The owner moved Super Star 10x Chance and Unlock Jurassic Zone Veins to the front (2026-12-21), so the test now checks those two first and the challenge third.
- gRPC recovery (CodeRabbit and crq):
  - `emu_grpc._confirmed_at` is used once, so after a long good spell only the first failure starts at 2 min and later unconfirmed failures double again.
  - `emu_grpc.awaiting_confirm()` keeps input on adb between a recovery and its audit, also when this process's input never saw the fallback.
  - The recovery marker carries its time: only an audit that started after the recovery confirms it or counts as the last audit. The capture attempt's start is now stamped after the recovery call.
  - A pending recovery moves to a new device after the new device's audit and its own client's health check pass.
  - With INPUT_METHOD grpc and a non-gRPC capture method, input recovers on its own (a fresh client's health check, then confirm), since no capture audit would.
- `veins_by_level`: `_claims` reserves the zone the next level costs, and `tick` applies that zone before the buy-only and gems-wait dispatches.
- Upgrade Pickaxe (crq, major): when the cost icon can't be read, a stored read counts only if it was made at the same level. Otherwise the bar is unknown and the check returns "bar cost unread" (no arming) unless the cost already reads met. It no longer farms an old bar.
- tests/test_targets.py: `unittest.main()` moved to the end of the file.
- Checks: new tests in test_emu_grpc, test_screen_cache (an older audit; the device move), test_tapper (the unconfirmed recovery; recovery without gRPC capture) and test_upgrade_targets (unread icon). test_tapper, test_emu_grpc, test_emu_grpc_fork, test_screen_cache, test_screenshot_consumers, test_lock_at_input, test_upgrade_targets, test_targets, test_challenges, test_workflow_engine and test_config_safety pass.

### gRPC capture and input are retried after a fallback; the fallback is warned (owner, runtime)

- Owner 2026-12-22 (relayed by the "Consolidating watchers design" session): at 16:57:43 the 30 s adb audit failed. exec_out gave "decode failed: missing PNG signature", and the retry said "adb: device 'emulator-5554' not found". That one failure turned exec_out and gRPC capture off for the rest of the process, and input followed at 17:05:12. The bot captured over pull (median 230 ms against 6 ms on gRPC) until a restart at 18:27:17, which brought gRPC capture and input back.
- Change (core/emu_grpc.py, core/screen_cache.py, core/tapper.py): a failure still falls back at once, but gRPC is retried after a back-off (2 min, doubling to 30 min, starting over after 30 min held). Recovery needs a fresh client that passes `health_check()`; the cached one is dropped. Then the next capture is an adb audit, and only its success confirms gRPC. Input follows the confirmation at its next gesture, only with no gRPC finger down, and repeats the start-up lift. An input failure now also disables gRPC, so capture and input fall back and come back together. exec_out to pull is retried the same way. Protections kept: a frame in flight during a switch is not published, a finger is lifted before input changes backend, and holds keep the backend they started on.
- Warning: when the configured capture or input method differs from the one in use for 2 min, `[BACKEND] WARNING ...` is logged once, with the reason and the next gRPC try. A "Fallback: capture pull, input adb (5m)" chip shows in the dashboard top bar (state `backend`). `[BACKEND] recovered` is logged when it clears.
- Not built: an audit that failed because adb lost the device still counts against gRPC. The 16:57 failure was a decode error first, which looks the same as a frozen guest, so it can't be told apart safely. The back-off retry now covers that case anyway.
- Checks: new tests in test_emu_grpc (back-off, recovery, confirm, reset after a long good spell), test_screen_cache (recovery through an adb audit; a failed recovery audit; exec_out retry; the warning once and its clearing), test_tapper (input back only after confirmation, not with a finger down, start-up lift again) and test_dashboard_status.cjs (the chip). test_emu_grpc, test_emu_grpc_fork, test_screen_cache, test_tapper, test_screenshot_consumers, test_lock_at_input, test_auto_resume, test_dashboard_security, test_settings_patch_api and node test_dashboard_status pass. A real recovery on the emulator has not been seen live, and the chip was not checked in tools/dashboard_preview.py.

### Targets: Super Star 10x Chance farms the vein zone its next level costs (owner, runtime)

- Owner 2026-12-22: "This is one of the targets that changes per level". Their screenshot showed Lvl 12/20 with a cost of 1.09e6/2.21e6 Jungle veins, but the bot was farming Volcano veins on floor 70.
- Source: the wiki Stargazing table (read 2026-12-22). From level 10, the cost alternates: odd levels 11-19 cost Jungle Vein and even levels 12-20 cost Volcano Vein. Level 13 is 2,213,318, matching the game's 2.21e6.
- Change: a new step key `veins_by_level` ("next level:zone" pairs) is in the validation and the editor. `targets.level_veins` takes the zone of the level after `current_level`, which is the export value of `export_key` or higher after the bot's own buys (`_level_seen`, raised on each counted purchase). `tick` uses that zone for the run and logs the change once. The Super Star step has the ten pairs and `export_max_age_s` 900, so the export is refreshed on demand when it is older than 15 minutes. Jungle veins are farmed on floor 66, the zone's last floor.
- Checks: new `test_super_star_vein_zone_follows_the_next_level`. test_targets, test_upgrade_targets, test_workflow_engine, test_workflow_safety, test_config_safety, test_game_data and node test_dashboard_editors pass.

### Targets: Upgrade Pickaxe to 171, skipping while its floor is not open (owner, runtime)

- Owner 2026-12-22: Upgrade Pickaxe "should be done for any open floor". Asked to choose, they picked "Both": farm it to the cap, and while the floor for its current resource is not open, let the next target farm instead of waiting.
- Change: the step is now "Upgrade Pickaxe 171" (was 99, reached 2026-12-21), in the same place in the queue (before W3 Pickaxe Damage 7 and the Workshop W3 batches). The new step key `skip_unreached` is in the validation and the workflow editor ("Skip While Farm Floor Unreached"). When the farm floor for the row's cost is not reached, or the bar has no known floor, the target releases its arm and backs off for `check_every_s`. While it waits, `waiting_nonbar` stops later targets from queueing behind it. Without the key, the target still holds while the bot climbs.
- Checks: new `test_skip_unreached_frees_the_queue_while_the_farm_floor_is_not_open`. test_upgrade_targets, test_targets, test_workflow_engine, test_workflow_safety, test_config_safety and node test_dashboard_editors pass. Deepest floor is 89, so the skip path is not seen live yet.

### Stars: a "?" floor counts as maxed when every unnamed sign is maxed; unknown crops kept (owner, runtime)

- Owner 2026-12-22: "the star chasing is chasing a star that is already maxed". At 12:26:02 the panel read floors 5, 9 and 46 as "?". The bot parked on 46. The nine named signs lacked exactly Gemini, Capricorn and Sagittarius, which are all maxed (export: 20/20, 20/20, 15/15). Four minutes later the same three read correctly.
- Change: `floors._floor_maxed`, used by `pick_sign` and `sign_maxed`. The star floors carry the twelve signs once each, so an unread glyph counts as maxed when every sign the panel did not name is maxed. If any unnamed sign is below its cap, the "?" floor stays usable.
- Second bug: `zodiac.save_unknown` kept the newest 24 crops sorted by file name. Names start with the floor, so 24 old floor-60 crops pushed out every new crop from a lower floor, which is why no 12:26 crop was kept. It now sorts by modification time.
- Checks: two new tests in test_zodiac (the 12:26 panel; the pruning order). test_zodiac, test_star_parity, test_policy_activities, test_sign_rotation and test_autoplay pass. Why the three glyphs failed at 12:26 is still unknown; their crops are kept from now on.

### Targets: Super Star 10x Chance to 20 (owner, runtime)

- Owner 2026-12-22: "continue the super star x10 till done". The step is now "Super Star 10x Chance 20": 10 purchases, done at export level 20 (the row's cap). It is still at the front of the queue.

### Targets: Workshop rows found after their centred titles move (watcher report, runtime)

- Problem: after Unlock Jurassic Zone Veins was bought (10:24:03), "Workshop W3 Bomb Damage 5" armed and logged "row not found (maxed, hidden or the template is wrong)" at 10:25:06, so the queue moved on to Morph Chance 5. The row was on screen (3/29, "Bomb Damage - 1.45x > 1.60x"). The Workshop centres each title together with its stat text, so the label moves sideways as the level changes, and the game's scaled pixel font snaps its glyphs differently at each position. The level-0 template scored 0.999 on its own frame and 0.796 on this one (limit 0.85). Even "Bomb" on its own scored 0.79.
- Change: `features/targets.read_row` falls back to matching on a 5x5 Gaussian blur of the frame and the template, still at 0.85, on pages whose layout sets `blur_match` (only `workshop`). Blurred, the Bomb Damage row scores 0.902 and Morph Chance and Pickaxe Damage 0.975 and 0.961. Templates for different labels stay at 0.78 or below. Other pages keep the strict match, because some of their labels differ only by a digit (Gild Statue N).
- Checks: new `test_w3_rows_found_after_the_centred_titles_move` on the live frame (tests/data/targets/workshop_w3_bomb_damage_3_29.png). test_upgrade_targets, test_targets and test_workflow_engine pass. The live buy at the new position is not verified yet.
- Note: the game now shows Bomb Damage capped at 29 (the batches were built for 28).

## 2026-12-21

### Stars: Pisces template, so the maxed Pisces floor is skipped (owner, runtime)

- Owner: "Bot is hunting a star that is already maxed. We are supposed to skip
  those." The floor panel listed `55 ?`: `images/floors/signs/` had no
  `pisces.png`, so the sign stayed unnamed and `pick_sign` could not skip it,
  though the export shows Pisces 2/2 (`stars_star_level_array[11]`, base cap 2).
  Floor 55 was the deepest star floor, so the star park went there
  (20:45 `star follow floor 55`). All 24 crops in `temp/zodiac_unknown/` (since
  2026-12-20) were this glyph.
- Added `images/floors/signs/pisces.png` (a saved unknown crop); every saved crop
  classifies as Pisces at 1.0, the runner-up (Gemini) 0.55; the other eleven
  templates still read themselves. Test `test_zodiac`
  `test_pisces_reads_and_differs_from_every_other_sign` (all twelve signs labelled).
- Checks: test_zodiac, test_star_parity, test_policy_activities,
  test_sign_rotation, test_autoplay.

### Targets: Super Star 10x Chance 10, then Unlock Jurassic Zone Veins, at the front (owner, runtime)

- Owner: "Add this star [...] buff as target. Front of queue. Then the jurassic
  zone unlock." The screenshot showed Stargazing -> Upgrades with "Super Star
  10x Chance" Lvl 9/20 (the export key `super_star_10x_chance` is a separate
  stat; the owner wrote "supernova", which no visible row is called; the row on
  the owner's screenshot is the one taken).
- Frames captured in a 50 s data-collection pause (12:17, automator): main menu
  with the Stargazing tile (666,547), Stargazing opened on its Upgrades tab (the
  game keeps the tab used last), Construct Research with only the Jurassic row.
- New target page `stargazing_upgrades` (`features/targets.py` TILES/TABS/
  LAYOUTS, `config/validation.py`, the dashboard editor's page list): main menu
  -> Stargazing tile -> Upgrades tab (366,1400) -> row by its title template.
  The red cost box is the Buy button; the cost is on two lines, so
  `read_needs` gives None and the page check stands alone; `gone_ok` False (the
  row stays after a purchase, a level-box change counts). Closed by the shared X
  (`ui_nav` "menu_page").
- Steps at the top of `target_upgrade` (both paid in Volcano veins, the red totem
  that is the World 3 Monument's Volcano line; farmed on floor 70):
  `Super Star 10x Chance 10` (veins 740e3/1.00e6; done by the export
  `stars_regular_upgrades_array[6]` >= 10: index 0 = Telescope 13, index 6 = 9
  on 2026-12-21) and `Unlock Jurassic Zone Veins` (veins 5.50e6, Omeletite and
  Resinite 750e9 each; `vein_researched_array` 11 -> 12). The Jurassic step now
  claims Omeletite/Resinite ahead of Upgrade Pickaxe and Workshop W3 Bomb
  Damage (purchase_held).
- Checks: `tests/test_targets.py` StargazingAndJurassicTargetsTest (rows on the
  captured frames, needs [5.5e6, 750e9, 750e9], queue order, an end-to-end
  check_page through a fake device: tile, tab, row, close; the export index);
  test_targets, test_upgrade_targets (the pickaxe buy test now isolates the
  queue), test_ui_nav, test_workflow_engine, test_workflow_safety,
  test_game_data, test_config_safety, test_econ and others, node
  test_dashboard_editors.
- Unverified: the lit look of the star cost box (assumed the Buy red, mean red
  >= 125, as every other Buy), and the purchase on both pages.

### Upgrade Pickaxe: farm the bar its cost icon shows (owner, runtime)

- Owner: "Fix the pickaxe farm targeting. That always changes, through every
  resource." Seen so far: Omeletite 92-94, Resinite 95-97, Tricerastone (horn)
  98, so not the ore_map order (Impactium was skipped) and no fixed `costs`
  can hold; the wiki Upgrades page lists the cost type as "varies".
- `features/upgrade_rows.py` `pickaxe_cost_bar(img, top)`: matches the row's
  cost line (x 250-660, dy 36-100) against the 66 wiki bar sprites
  (`images/workflows/menu/this_prestige/upgrades/bars/<Name>.png`, wiki
  "File:<Name> Bar.png", 32 px) drawn at 54 px (the game's 27/16 scale) over
  the box's median colour, lowest mean squared difference; a name only below
  800 and with the runner-up at least 1.5x worse. ~5 ms per read.
- `features/targets.py`: `check_upgrades_page` reads it on the Upgrade Pickaxe
  row, logs "the row costs X now (was Y)" on a change, farms that bar in the
  same run and saves it (`_bar_read` in the target progress file; stale after
  a prestige). `step_costs(step)` puts the saved bar in place of the step's
  `costs` for that row: the workflow cfg (`workflows._target_cfg`), claims,
  the sell guard (`bars_still_needed`) and the World 3 check. The `costs` of
  the step only stands until the first read. `Upgrade Pickaxe 99` lost its
  `farm_floor` 77 (the read bar's best floor decides).
- Checked on frames: Omeletite 366 vs 895 next (fixture 92/171), Tricerastone
  228 vs 974 (the 98 crop), four World 2 rows 289-480 vs 3236+. Tests:
  `PickaxeCostBarTest` (test_upgrade_rows), `test_the_upgrade_pickaxe_farms_the_bar_its_cost_icon_shows`
  (test_upgrade_targets). Unverified live: the target is done at 99, so the
  read runs only once a higher level is set; sprites for bars past the World 3
  ores and icons other than bars are not covered.

### Upgrade Pickaxe 99 farms floor 77 (the row's resource changed at 98) (runtime)

- Watcher 05:00: 98/99 with "Resinite 2.34e10/4.25e10" unchanged for 2 h of
  farming floor 76. The saved row crop (temp/targets) shows a white horn icon
  from level 98, not the orange Resinite bar: the All Worlds row moved on to the
  next resource (Impactium or Tricerastone; the horn suggests Tricerastone).
  World 3 bars are not on the Currencies panel, so the data check could not
  notice. The step now names Tricerastone and farms floor 77 (Impactium /
  Tricerastone). Open: the bot still does not read the row's bar icon.

### Target queue log: queued/done lines only when they change (runtime)

- Watcher 2026-12-21 03:00: 814 "queued behind Upgrade Pickaxe 99 (armed)"
  lines an hour (20 Workshop W3 batches every minute) plus the "done (...)"
  lines of every finished step. `workflows._step_target_upgrade` now logs a
  step's queued/done line only when it differs from the last one logged for
  that step (`_target_quiet`); any other result logs as before.
- Verified: test_targets (new case), test_upgrade_targets, test_workflow_engine.

### Manual Run clicks queue behind a busy workflow or lock (owner)

- Owner: "fix manual running to make it queue instead of refuse. Like auto
  workflows do." A click while any workflow ran was rejected ("try again"),
  and two `arch_read` clicks on 2026-12-21 were lost when another feature held
  the action lock.
- Change (branch `manual-run-queue`):
  - `features/workflows.manual_trigger` no longer rejects while
    `state.workflows_running` is set. A click is a `_triggers` entry with
    `manual=True`, `source="dashboard"` and `MANUAL_EXPIRES_S` (600 s of
    unpaused time, the same as triggers; the expiry is logged), so it waits its
    turn, retries after `WORKFLOWS_BUSY_RETRY_S` when the lock is busy (or
    `TRIGGER_NO_GAME_RETRY_S` without the game), coalesces a second click for
    a queued slug, and queues one further run for a running target.
  - Manual semantics are kept: the queue run is still `manual=True,
    triggered=False` (takes the action lock at the start, runs even when Auto
    is off or the workflow is `manual_only`). Master OFF still rejects the
    click (toast) and clears every queued run; "Pause after current" keeps a
    queued click queued and stops its expiry clock.
  - Queued clicks are listed in `state.workflows_waiting` / `_since` while
    waiting (not in `workflows_waiting_urgent`) and removed on run, expiry,
    drop, reload or master off.
  - Logs and toasts say queued (or "already queued" / "one more run queued"),
    never "try again". Queue order stays urgent triggers, then dashboard
    clicks, then normal triggers. `_manual_queue` is gone; a reload drops
    queued clicks for removed slugs with the other triggers.
  - Dashboard `trigger_snapshot` adds `manual`; `web/static/js/dashboard-status.js`
    shows a pending or last manual run as "manual run" and keeps a
    `manual_only` row "on demand" after the run.
  - Review fixes (CodeRabbit PR #133):
    - A click that coalesces onto a queued trigger keeps that entry's
      priority and claim ownership, marks it manual (`source="dashboard"`)
      and starts a manual lifetime from the first click; repeated clicks do
      not restart the clock (`_mark_manual`). A manual follow-up merged on a
      busy retry adopts the manual clock instead of the trigger's older
      expiry.
    - "Pause after current" toggles are recorded at the command
      (`workflows.note_pause_change` from `bot_app`), so time paused during a
      long running workflow stops the expiry clock before the next scheduler
      tick; `_track_pause` still runs at every tick.
    - A click or trigger for a workflow that is reserved to run next (drained
      but not yet executing) is "already queued", not a second run; only the
      actually executing target queues one further run (`_queue_executing`,
      used by both `manual_trigger` and `queue_run`).
    - Each drained entry re-checks its expiry immediately before it starts,
      so a long earlier run in the same drain can drop it with the expiry log.
- Verified: named tests `test_triggers` (new `ManualRunQueueTests`: click
  during a running workflow, busy-lock retry, duplicate click, running target,
  expiry, master off, pause/clock, no game, manual semantics, queue order, plus
  review regressions for trigger coalescing, busy-merge lifetime, reserved
  waiting click, pre-run expiry and pause change before the next tick),
  `test_workflow_safety`, `test_prestige_safety`, `test_autoplay`,
  `test_settings_patch_api`, `test_auto_resume`; and
  `node --test tests/test_dashboard_status.cjs` (new manual pending/last row
  test). Dashboard preview (`tools/dashboard_preview.py`, replayed state) at
  390 px shows the queued row as "queued / manual run · waiting 0m05s (1x
  busy)" and a `manual_only` row as "on demand / manual run · waited 0m02s".
  Not run in the bot or in game.
- Unverified: live behaviour of a click queued behind a long running workflow
  and behind a feature-held lock (the next live `arch_read` click).

### Archaeology level 45 splits (docs only)

- Problem: the owner asked for fresh stats and splits.
- Change: `arch_read` was triggered at 20:14 and the splits were rerun. The results are in docs/ARCHAEOLOGY.md, "Level 45". The advice now is to farm legendary (12/12/8/0/13), because row 28 costs about 8 legendary per level while the remaining epic rows cost 77-111 epic.
- Verified: `check` reports the engine matches every popup value; each split ran 3000 times.
- Unverified: none of this is checked in game. The epic card misread is fixed by PR #131.

## 2026-12-20

### Workshop World 3 targets in batches of 5 (owner, runtime)

- Owner: "Add all 3 of the workshop upgrades as targets. In batches of 5 (so
  that it does max 5 of each then there are new targets for each with the
  next 5, etc)." `config_workflows._workshop_w3_batches()` generates the
  `target_upgrade` steps for the three Workshop World 3 rows: Bomb Damage
  (cap 28), Morph Chance (33) and Pickaxe Damage (33), named after the level
  each batch ends at ("Workshop W3 Bomb Damage 5", "... 10", ..., "... 28").
  Each round goes cheapest first: Bomb Damage, Morph Chance, Pickaxe Damage.
  That is 20 steps; the last batch of each row buys 3. They replace
  "Workshop W3 Pickaxe Damage 7", which had made no purchases. Platinize 9
  stays last (owner choice, after being told the late batches may block it
  for a long time).
- New label templates `workshop_w3_bomb_damage_tpl` and
  `workshop_w3_morph_chance_tpl`, cut from
  `tests/data/targets/workshop_w3_pickaxe_damage_0_33.png`. On that frame
  each template scores 1.0 on its own row and below 0.6 on the others.
- Verified: test_upgrade_targets (new batch test: order, caps, `read_row` for
  all three rows) and test_targets. Running the 26 config/target modules
  together shows 4 auto-fire failures in test_arbiter/test_autoplay. Unchanged
  `runtime` fails the same 4, and both modules pass alone, so this is an
  existing test-order leak.
- Unverified: no batch has bought live yet. Workshop targets count their
  purchases by step name, so a level bought by hand is not counted.

### Drones back on at once after a star buff ends; a late Floor Select is closed (owner, runtime)

- Owner: "Drone unpause is happening too slowly. When the game switches to
  auto/delve mode the drones should be immediately turned back on." Log
  14:35:13: the buff-end watcher released the park and queued the floor
  check, which ran at 14:35:14 but still saw the star buff through the
  BUFF_SEEN_S (10 s) grace and kept the park; the climb claim (floor Auto on,
  right drone toggle running, same tick) came only at the next 30 s check,
  14:36:05. `floors.release_buff_park` now clears `state.star_buff_seen_ts`.
- 15:00:06: Floor Select opened after `_open_panel`'s 1.2 s wait, stayed open,
  and hid the mine (no floor move, no toggle) until event_collect closed the
  menu at 15:01:29. `_open_panel` takes one more 1.5 s look after a timeout and
  closes a late panel.
- Verified: test_autoplay (two new cases), star parity, detect_floor,
  floor_auto, buff_zone, policy_activities.
- Live 15:13:26 after that deploy: buff gone -> climb, floor Auto on, drones
  running in the same second. But the right toggle row first paused them
  (climb on floor 55, below DRONE_PAUSE_BELOW_FLOOR 62) and only the leave hook
  of the floor Auto tap put them back. New fact `auto_floor` (the live floor
  check's claim delves or has floor Auto on, `floors.claim_auto_floor`): the
  right toggle runs, over the pause-below-floor row (for held floors).
  Tests: test_policy_chain_drones.

### Fast pulse clicks and a hold comparison (owner)

- Owner: "Why are the clicks that slow? These should be as fast as possible.
  ... Also compare fast clicks with hold." Trial 1 sent 2-5 presses per
  tick: 60 ms per press, the burst ended at about L+250 (capture + 150 ms
  before the next Transmuter tap), and presses stopped once the pulse frame
  aged out.
- Change (branch `feat/fast-clicks`, details in
  [PULSE_CLICKS.md](PULSE_CLICKS.md) "Fast clicks and hold"):
  - new live keys `TRANSMUTE_HOLD_CLICKS_GAP_MS`, `_RESERVE_MS` and
    `_STYLE` (taps|hold);
  - `tapper.passive_tap(gap_ms=)` and `next_free_at(gap_ms)` (the clicks' own
    gap, other inputs unchanged);
  - a mid-burst fresh frame (it must show the mine) instead of stopping at
    `GATE_VALID_S`;
  - the status tag suffix;
  - `click_trial` arms F and H and sets S4/S5. Defaults keep the live
    behaviour (0 = old gap and reserve, taps).
- Verified: named tests `test_pulse_clicks` (+5 new: refresh, off-mine
  refresh, reserve, hold, own gap), `test_tapper` (+1), `test_click_trial`,
  `test_transmute_hold`, `test_transmute_pulse`, `test_settings_patch_api`,
  `test_registry`, `test_hold_phase`, `test_suits_pulse`,
  `test_inverted_hold`, `test_mine_holds` (452 OK). CodeRabbit round: the
  reserve is at least `INPUT_MIN_GAP_MS`, and there is one refresh per press
  (holds refresh first and stay within their frame); 456 OK. Merged as PR
  #129 (`032b1aa8`) and deployed by the automator (runtime `e32a2a3`).
- Live trial 2 (23:00-23:28, floor 84, `GAME_SPEED` 1.58, period 791 ms;
  [PULSE_CLICKS.md](PULSE_CLICKS.md) "trial 2"):
  - floor 84 had become easy (no-click sets 1.4 s, against 6 s in trial 1);
  - no style beat no clicks (sets/min: B0 41-42, F 38-39, H 40, C8X 41);
  - a 60 ms reserve made the Transmuter pulse miss ticks (F 14-16 %, H 42-45 %,
    no clicks 2-4 %),
    so keep the reserve at its default;
  - hold vs taps is unresolved and needs a floor where sets take many ticks.
  - Live click settings unchanged (4, min floor 77, defaults).

### Pulse clicks live from floor 77; floor-84 trial (owner)

- Owner: "Deploy and run, notify. Set transmute hold clicks to 77. Run tests
  on 84."
- Deploy: `runtime` fast-forwarded to `main` `f5a070c4` (PR #127) and
  restarted.
- The clicks run only in the phase pulse, so floors 77+ moved from the long
  hold to the pulse (bands below).
- Trial 15:23-16:44 on floor 84, with the automator holding the floor. Full
  table and method: [PULSE_CLICKS.md](PULSE_CLICKS.md) "Trial results".
  - Sets/min: 10.6 with no clicks; 13.1-15.1 at 1.9-2.9 presses per tick;
    17.7 at 4.8 (C8X: window 1000, only the clamp).
  - With clicks, refills land a median 324-442 ms after a landing (no clicks:
    356-481), before the next Transmuter (~476 ms), so there is no
    phase-shift harm.
  - Recommendation (not applied): `TRANSMUTE_HOLD_CLICKS` 8 and
    `TRANSMUTE_HOLD_CLICKS_WINDOW_MS` 1000.
- Tool fixes (branch `fix/click-trial-refills`, tools and tests only):
  - `click_trial` records a 16x20 gray field grid per frame;
  - `refill_metrics` counts sets/min from persistent field changes (the
    Stone-calibrated dark-share clear does not work on deep floors, where
    ores die one by one and click hits flicker the field). CodeRabbit round:
    bins with fewer than 3 frames give no refill (sparse capture), and the
    refill time is refined across the median plateau. A raw-frame median
    variant was tried and rejected: it counted menus and partial deaths as
    refills (checked on crops);
  - `run --grab` checks the gRPC device before any patch.
  - Tests: `test_click_trial` (19).
- Not verified: yield per set (the resource panel is too noisy over 4-min
  arms).

| File | Key | Before | After |
|---|---|---|---|
| `config/user_settings.json` | `transmute_hold.TRANSMUTE_HOLD_CLICKS` | 0 | **4** (patched ~15:08, live) |
| `config/user_settings.json` | `transmute_hold.TRANSMUTE_HOLD_CLICKS_MIN_FLOOR` | 73 | **77** (owner) |
| `config/user_settings.json` | `transmute_hold.TRANSMUTE_HOLD_BANDS` | `60:long,1:pulse` | **`77:pulse,60:long,1:pulse`** |
| `config/user_settings.json` | the automator's trial hold (`DEEP_HOLD_FLOOR` 84, `TRANSMUTE_HOLD_FORCE` hold_floor, vein_spend, `EXP_BUFF_AUTOFIRE`, star_park off) | - | 15:21-16:44, restored by the automator after the trial |

### Pulse clicks: manual mine presses after each phase pulse landing (off by default, branch `feat/pulse-clicks`)

- Problem: on deep W3 floors a rock set takes several auto-fire ticks to
  clear. Owner design [PULSE_CLICKS.md](PULSE_CLICKS.md): after each phase
  pulse's auto landing send n rapid manual mine presses over gRPC, stopping
  before the set respawns and never delaying the next Transmuter tap.
- Built (commits `a7ad3373`, `f0796512`; docs in the same branch):
  `features/transmute_hold.py` `_click_burst` after a phase tap, six live
  settings in `config/registry.py` (all default off: `TRANSMUTE_HOLD_CLICKS`
  0, min floor 73, delay 40 ms, window 360 ms, press 0 = `TAP_HOLD_MS`, gate
  `off|marks`), counters, status tag and trace `clicks` event.
  `tools/click_trial.py` (`run` patches arms through the settings patch
  endpoint, saves/restores `restore.json`, records `arms.jsonl`, optional
  read-only `--grab`; `analyze` cuts logs by arm window and writes
  `report.md` and grid images). Tests:
  `tests/test_pulse_clicks.py` (17), `tests/test_click_trial.py` (10).
- Deviations from the design: settings live only in `config/registry.py`
  (`config/settings.py` installs the `transmute_hold` defaults from it); the
  stage-2 `CLICKS_STOP=cleared` early stop is not built; the trial tool does
  not check `bombs.exp` in metrics (protocol keeps Exp out of the slot).
- Coordinator review (commit `9ea19ec5` and the next one): the burst now ends
  `frame capture + PULSE_RECAPTURE_S` (not just `INPUT_MIN_GAP_MS`) before
  the next Transmuter tap, the same lead the pulse step's wait keeps, so the
  next step still captures its frame in time. At 516 ms this leaves about
  L+40..L+250, so 3-4 presses. `click_trial run` refuses an `--out` that
  already holds a `restore.json` (an unrestored earlier run), and restores
  on SIGTERM as well as SIGINT.
- CodeRabbit round (PR #127):
  - a burst whose first press cannot fit before the window end returns
    without waiting;
  - after the wait, the burst re-reads the live click minimum floor;
  - each press is checked against the window and the frame age at its real
    start (after the tapper's input gap, `io["free_at"]`).
  - `click_trial`: a failed restore exits 1, keeps `restore.json` and says
    so (a successful one renames it `restored.json`). Every arm sets
    `TRANSMUTE_HOLD_CLICKS_MIN_FLOOR` (73), and the `CONTROL` arms set it to
    0 for the one-tick floor.
- Owner 2026-12-20: clicks after the marks keep the bomb effects (seen in
  game).
- Verified: named tests `test_pulse_clicks`, `test_click_trial`,
  `test_transmute_pulse`, `test_transmute_hold`, `test_hold_phase`,
  `test_suits_pulse`, `test_settings_patch_api`, `test_registry`,
  `test_inverted_hold`, `test_mine_holds` (382 tests OK, no device).
- Not yet verified live: with `TRANSMUTE_HOLD_CLICKS=0` the old path is
  unchanged; no live settings patch, no taps and no trial run happened. The
  trial and the `marks`/refill facts are open. Not merged or deployed.

### A buff park leaves a floor whose sign rotated away (owner, runtime)

- Owner: "floor not star". 13:00 the signs rotated (HUD rotation seen, panel
  re-read: 50, 51, 58, 59) while a star-buff park held floor 55, which no
  longer had a sign; the buff park's "stay put" rule (a deeper sign does not
  move it) never checked that its own floor still has one.
  `activities.star_park` keeps the park only while the parked floor is in the
  last sign read; otherwise it moves to the deepest star floor (59 here).
- Verified: test_policy_activities (new case with the live sign lists).

### No "Exp in excess" rank; Transmuter pulse beside any bomb; Starburst only star parked (owner, runtime)

- Owner: "Remove the exp excess rule." `config/strategies.py` `DEEP_BOMB_ORDER`
  loses `("exp", "excess")`: on World 3 floors with every stock near 8.3k it had
  put Exp on auto-fire ahead of the destructive bombs. Exp keeps its "available"
  entry (last). The legacy shadow (`bomb_policy.deep_pick`) gives Exp no excess
  rank either, so the "decision differs" journal stays comparable.
- Owner: "transmute pulse firing can work with anything else in auto except
  itself." `autofire.HOLD_SLOTS` is every auto-fire bomb but the Transmuter
  (Plenty, Veinmorpher, Exp, Mega, Infinity, Founders); the long hold's stop
  check in `transmute_hold.py` reads the same list. A slot bomb with no tracked
  count (Founders) is judged by the worker's frame check only.
- Owner: "Starburst should never be used when not on a star parked." New suit
  condition `star_parked` (activity `star_park` / `star_follow` on its star
  floor): Elixir + Starburst. The `always` row of `stars_bars` and `stars_gold`
  is now Elixir + Void (the pre-2026-12-16 pair); Plenty rows unchanged. The
  interim comparison pairs (`drone_suits.PAIRS`) follow the non-park pair.
- Verified: named test files (policy autofire, legacy autofire, arbiter
  cutover, transmute hold, chain/drones, drone suits, suits pulse, autoplay).
  Live 12:23: Mega on auto-fire on floor 78 with "pulse: firing the Transmuter
  (slow) while mega auto-fires"; Elixir + Void while climbing.
- Fix (same day): the live suit call `floors._settle_suits` built its facts
  with `facts.live()` without the activity or the parked view, so a star park
  (floor 55, 12:45) kept Elixir + Void. It now passes the check's decision
  activity and `state.star_floor_active` (`facts.live(parked=...)`); test
  `StarParkedLivePathTest` goes through `_settle_suits`.

### Upgrade Pickaxe farms Resinite on floor 76 (owner, runtime)

- Owner ~11:40, with frames of the rows: the All Worlds Upgrade Pickaxe row "does a couple of upgrades per resource, for all resources" (Omeletite 92-94, Resinite 10.6e9/59.6e9 at 95/171); W3 Pickaxe Damage reads 8/50 (done at 7). `Upgrade Pickaxe 99`: costs Resinite, `farm_floor` 76 (Resinite / Impactium 50/50, the likely next resource; deepest was 75, so the target climbs there). The buy itself reads the row's have/need line, so only the farm floor and the purchase reservation use the name. Not built: reading the row's bar icon to follow the resource by itself.
- Tests: test_upgrade_targets.

### Upgrade Pickaxe target 99 (owner, runtime)

- Owner ~11:35: "I thought I lowered it to 7." The "tier 7" request covered the pickaxe row too: ten more levels became seven, 92 + 7 = 99 (was 102; it read 95/102 at 11:33). `Upgrade Pickaxe 102` -> `Upgrade Pickaxe 99`; the deploy's PRE step (bot stopped) moved its saved progress and the arm to the new name.
- Tests: test_upgrade_targets.

### Star sign reads wait for their own Floor Select tab; incomplete Upgrades scans keep the target (runtime)

- Owner ~11:00, with a Floor Select frame on the World 3 tab (miner on 75): "Star chasing might be confused with w3 tab". The panel opens on the current floor's world (World 3 now); the sign read tapped the World 1 tab, slept 0.8 s and read whatever showed, and the World 2 read did the same, so a slow or dropped tab switch read World 3 signs as World 1/2 floors. `floors._show_tab` now taps a tab and waits until `panel_world` shows it (one more tap, then no read); a tab that never shows leaves the remembered star floors as they were.
- Watcher 11:00: "Upgrade Pickaxe 102: page check failed (scan incomplete)" 10:23 released the target at once. An incomplete scan now keeps the hold like "page did not open" (60 s, up to 5 in a row).
- Tests: test_targets, test_star_parity, test_upgrade_targets; test_autoplay, test_zodiac.

### World 3 pickaxe targets lowered to 7 (owner, runtime)

- Owner ~10:10: "Lower target for w3 upgrades to tier 7 from 10." `W3 Pickaxe Damage 10` -> `W3 Pickaxe Damage 7` (level 7; it read 6/50 at 08:53) and `Workshop W3 Pickaxe Damage 10` -> `Workshop W3 Pickaxe Damage 7` (7 purchases; levels 1-7 ~6.3e13 / 5.1e13 / 3.8e13 Arcusite / Phalanxite / Guardium by the wiki). Upgrade Pickaxe 102 (the All Worlds row) unchanged. The deploy's PRE step (bot stopped) moved the renamed steps' saved progress in `temp/targets.json` (levels, cost reads, counts) to the new names.
- Tests: test_upgrade_targets.

### Fewer Floor Select opens on a held floor; an Upgrades page that did not open keeps the target (runtime)

- Watcher 10:00: 11x "floor claim: target_farm -> floor panel did not open" (09:18-09:25) and 4 more (09:49-09:50); "Upgrade Pickaxe 102: page check failed (page did not open)" 09:28 and "W3 Pickaxe Damage 10" 09:45 released both targets. The target claim opened Floor Select every ~31 s only to read "on floor 73" (the panel button was not covered on a 10:00 frame; the failures come in bursts).
- `features/actuators/floor.py`: a move claim for the floor the miner is exactly known to be on (tracked floor not stale) skips the panel for `KNOWN_FLOOR_RECHECK_S` (300 s) after Floor Select last showed it there ("on floor 73 (tracked)"); Auto stays off and the target's farm mark is kept. Any move forgets the confirmation.
- `features/targets.py` `upgrades_tick`: "page did not open" keeps the hold and looks again in 60 s, up to `PAGE_OPEN_TRIES` (5) in a row, as on the Construct/Workshop pages since 2026-12-19.
- Judged as intended or transient: "W3 Pickaxe Damage 10 ... held for Upgrade Pickaxe 102 (Omeletite: an amount is not known)" 09:40 (right after a pickaxe buy its level was 94 while its stored cost was for 93, so the earlier target's need was unknown and the hold is the safe answer); one stats_export abort 09:55; one "[SUITS] Drones page did not open" 09:02.
- Tests: test_floor_actuator, test_upgrade_targets; test_targets, test_autoplay, test_star_parity.

### World 3 level boxes read (runtime)

- Watcher 09:00: W3 Pickaxe Damage 10 tapped Buy six times (08:21-08:53), each "0/10 ... Buy tapped, no visible change". The buys took: the cost grew 8.07e9 x N (4.03e10, 4.84e10, 5.65e10) and the after-Buy frame shows "6/50". A World 3 row's level box has a green outline 34-40 px above the row top, not the black one 40-49 px above, so `upgrade_rows.has_level_box` said "no box" and the level read 0. It now also takes the green outline.
- Fixture `tests/data/metrics/upgrades_w3_pickaxe_damage_6_50.png` (the 08:53 after-Buy frame). Tests: test_upgrade_rows, test_upgrade_targets.

### Upgrade Pickaxe 102 first (owner, runtime)

- Owner ~08:30, with a screenshot of the Upgrade Pickaxe row (92/171, Omeletite 8.06e9/53.7e9): "This one first please". `Upgrade Pickaxe 102` now comes before `W3 Pickaxe Damage 10` in the queue. The armed target keeps priority over the queue order, so the deploy's PRE step (bot stopped) removed the saved arm (`_armed` "W3 Pickaxe Damage 10", `_armed_page`) from `temp/targets.json`; both farm Omeletite on floor 73.
- Tests: test_upgrade_targets.

### Archaeology read: glyphs "4", "Q", "b"; rows 28-31 exact, branch `arch-glyphs-4qb`

- Problem: the first live read after stage 20 (13:55) failed the stat split (Strength 4 and Agility 4 read "?": no stat-box "4") and read row 31 as "Duake Attacks +1, ?uake Cooldown -2s" and row 29 as "... Ahility Cooldowns -1s" (no "Q", no "b").
- Glyphs cut from the saved frames (`tests/data/archaeology/upgrades_top_s20.png`, `upgrades_s20.png`, labelled in `tools/cut_arch_glyphs.py` LABELS): 30 new large templates ("Q", "b", the stat-box digits, and variants of letters already known).
- `features/archaeology.py`: rows 28-31 match their exact in-game text ("Archaeology Exp Gain +5%, Maximum Stamina +1%", "Armor Penetration +2%, Ability Cooldowns -1s", "Crit Damage +2%, Super Crit Damage +2%", "Quake Attacks +1, Quake Cooldown -2s") and are no longer tentative; their keyword fallback is gone (33, 35, 36 keep theirs). An exact text whose level box max contradicts the row's cap is left unidentified.
- Verified: `tools/run_tests.sh tests.test_archaeology` (stage-20 split 4/4/23/0/13, rows 23 and 28-31 with effects and boxes, "Damage" still not "Quake"); `cut_arch_glyphs.py --check` reads every label back; the unlabelled live frames list_01..03 and popup.png read with no "?".
- Not verified: rows 33, 35, 36 (stage 22+) are still unseen.

### Archaeology: legendary fragments and legendary rows evaluated (docs only)

- Owner asked to score legendary fragments, epic over rare. Legendary needs deep splits (rare -42%, epic -20%) and the legendary rows add only a few percent each, so the farm split 4/0/23/0/17 stays; legendary order Exp Gain/Max Stamina, then Quake. Costs from the wiki (base x 1.2^level, matched in game). Simulated.

### Archaeology read: stage 17-26 rows and frames for new glyphs, branch `arch-read-legendary`

- Problem: the account is about to push to stages 17-22, which unlock upgrade rows `arch_read` has never seen, likely with glyphs the template set lacks (Q, k).
- `features/archaeology.py`: rows 28 (Exp Gain / Max Stamina, stage 17), 29 (Armor Pen / Ability Cooldown, 18), 30 (Crit / Super Crit Damage, 20), 31 (Quake, 20), 33 (Perception buff, 22), 35 (Intellect buff, 24), 36 (Damage / Armor Pen +3, 26) from the wiki table (oldid 35056), matched by ordered keywords where an unknown glyph is a one-character wildcard (>= 60% of each keyword read), card colour not checked; several loose matches are narrowed by the level box's max, a contradicting max leaves the row unidentified (reported in `failed`, blocks hidden-row inference as before). Old patterns no longer pick the first of several matches: an ambiguous text is unidentified.
- Diagnostic: a read with any failure or "?" saves the frames it read to `temp/archaeology/frames/<time>/` with `read.json` (rows, texts, failures, panel tops per frame), newest 3 sets kept; `frames_dir` in the saved read. `tools/cut_arch_glyphs.py --frame F --panel TOP --lines ... --box L/M` cuts a row from such a frame (docs/ARCHAEOLOGY.md).
- Review fixes (CodeRabbit): a "?" in a reading `_merge` drops (unreadable locked row, repeated row) still saves the frames; a PNG that does not write raises before older sets are pruned, and the partial set is removed.
- `tools/arch_optimizer.py`: `LATE_ROWS` (stage, cap, description of 28-36); `--from-game` passes them into UPGRADES and notes those read above 0.
- Verified: `tools/run_tests.sh tests.test_archaeology` (synthetic lines for the new rows, wildcard and box rules, frame retention, a failed and a clean fake-game read, the profile mapping); `cut_arch_glyphs.py --check` reads every label back.
- Not verified: the in-game wording, card colour and glyphs of the new rows (no live frame yet); the first read after stage 17 should save frames to cut from.

### Archaeology at level 44, stage 15: splits from the first live read (docs only)

- Farm 4/0/23/0/17 (+15% rare on the live split); push 6/38/0/0/0 reaches stage 18 in 89% of runs and 20 in 7% (Agility Skill Buff maxed: 10 stamina per Agility). Simulated from `temp/archaeology/latest.json`.

### Archaeology read on demand (owner), branch `arch-read`

- Request: "Add the automation in game. It is something I have run manually so many times it is worth it. Don't have it scheduled. Have it run on demand." The Stats export has no Archaeology data, so the bot reads the screens.
- `features/archaeology.py`: mine -> main menu -> Archaeology (Upgrades tab) -> stats popup (coloured-blocks icon (147,155), owner-confirmed; closed with a second tap, checked) -> drag the list to the top (stat split) -> drag down reading every whole row (description identifies the engine row, level box, gem/fragment card colour) until the first locked row -> main menu -> Cards -> the four Archaeology cards by frame colour -> back to the mine. Saves `temp/archaeology/latest.json` and `arch_<time>.json` (atomic); every value that did not read is listed in `failed`, never zero. Hidden (maxed) rows count as their cap once unlocked (`assumed_max`). Taps only after a template check; never a stat +/-, cost, card, Card Odds, Combine, Digsite, Idols or locked tab; drags at x 860.
- `core/mono_text.py`: reads whole lines of the game's monospaced pixel font (glyphs split at empty columns, matched by shape and baseline offset). Templates `images/workflows/archaeology/glyphs/{small,large}/` (259 glyphs) cut by `tools/cut_arch_glyphs.py` from labelled lines; page templates in `images/workflows/archaeology/`.
- Workflow `arch_read` "Archaeology: read stats" (step `arch_read`, `enabled_default` false) with a new workflow flag `manual_only`: never scheduled even with Auto on (`features/workflows._eligible_workflows`); the dashboard shows "on demand", "Run button only" and no Auto button; editor field "Manual Only". Validation, editor step type and fields added.
- `tools/arch_optimizer.py --from-game` (or `--from-game-path PATH`): ARCH_LEVEL, MAX_FLOOR, UPGRADES, CARDS and CURRENT from the read (AXOLOTL stays hand-set); `check` compares 22 popup values with the engine and suggests an AXOLOTL rank. On the recorded frames everything matched except fragment gain (2.55x vs 2.49x: AXOLOTL 7 fits).
- Frames: `tests/data/archaeology/` (12 recorded 2026-12-20 by the owner navigating by hand, read-only gRPC captures).
- Tests: `tests/test_archaeology.py` (popup values, header balances, stat split, rows on frames not used for the glyph cut, cards, row identification, hidden rows, the whole flow on a fake game: taps only on the expected buttons, popup that does not open or close, list that does not scroll, manual_only never eligible, step registration); with test_config_safety, test_autoplay, test_triggers, test_workflow_engine, test_workflow_safety, test_stats_export, test_settings_patch_api, test_overlay_guard and the JS tests. Dashboard row checked in `tools/dashboard_preview.py` at 390 px.
- Review fixes (CodeRabbit): an unidentified row on screen blocks the hidden-row inference (those rows fail instead of counting as maxed); `--from-game` is a plain flag plus `--from-game-path` (the optional PATH swallowed the command); `check` counts values it could not compare; `cut_arch_glyphs.py --check` fails when a region's line count differs; the workflow editor shows an absent `cards` as Yes (bool fields may declare `default`).
- Not verified live: the whole run (no live run yet); the popup closing with a second tap; drags at x 860 scrolling both lists; scroll distance and settle times; an unowned Archaeology card's look; rows never seen (8-18, 25, 26) are matched by loose patterns only.

### World 3 pickaxe targets, World 3 floors on Floor Select, delve to floor 102 (owner)

- Request: "Add targets for the pickaxe upgrades on world 3, and also the first w3 pickaxe damage upgrade. After those are done the bot should continue delving floors to the end of w3." Owner answers: the Workshop World 3 Pickaxe Damage row and the All Worlds Upgrade Pickaxe row, plus the Upgrades World 3 Pickaxe Damage row; each to 10 (Upgrade Pickaxe was 92/171: read as ten more, 102).
- `config/config_workflows.py`: three targets before Platinize 9: `W3 Pickaxe Damage 10` (page `upgrades`, row `w3_pickaxe_damage`, Omeletite + gold, arm floor 73), `Upgrade Pickaxe 102` (page `upgrades`, row `all_upgrade_pickaxe`, Omeletite, no gold) and `Workshop W3 Pickaxe Damage 10` (page `workshop`, Arcusite / Phalanxite / Guardium, 10 purchases; farms Guardium on floor 84 first by the last-missing rule).
- `features/upgrade_rows.py`: World 3 rows have a green frame; `find_rows` takes red or bright green frames (a locked World 3 row is darker green and stays out). The Upgrade Pickaxe row (grey frame, above World 1) is found by its "All Worlds Upgrade" heading (`pickaxe_row_top`, template `images/workflows/menu/this_prestige/upgrades/all_worlds_heading_tpl.png`); its single bar line is read by `pickaxe_cost_at` (left edge scanned past the bar icon), gold need 0. Icon crop `rows/w3_pickaxe_damage.png`; `KNOWN_CAPS` adds 171 and 50.
- `features/targets.py`: the pickaxe row needs no library icon and is matched before the World 2 heading; a zero gold cost counts as met. `move_to` picks the world tab and button from `game.zones.world_of` / `world_offset` (World 3: floors 73-102 on the third tab).
- `features/floors.py`: World 3 tab (734, 134). `panel_current_floor` / `panel_max_floor` added 42 per world, so World 3 floor 74 read as 86 (05:13 live: "floor 86 (panel)", "deepest floor 86"); they now add 0 / 42 / 72. `_read_max_floor` follows a full tab to the next open world tab (the panel opens on the current floor's world: on floor 55 the World 2 tab reads 72 while 74 was reached).
- `features/ore_map.py`: World 3 ore pairs 73-101 and the 20 ores' HP, XP and modifiers (wiki Ores/Floors, read 2026-12-20); `LAST_FLOOR` 102. `game/crit.py`: Resinite (73-76) and Duelysium (79-80) are "Ultra crit+ only" crit floors.
- Delve to the end of World 3: settings `STAR_CHASE_FROM_FLOOR` 72 -> 102 (see the local table below). In the `deep` strategy (progression, never prestige) star following waits for that floor, so free floor time climbs with floor Auto; the targets hold their farm floors first, and the Workshop target needs the climb to 84 anyway.
- Live fix at deploy: `temp/econ_state.json` `run_deepest` 86 -> 74 and the floor profile learned as "86" renamed to 74 (`temp/floor_profiles.json`); both were floor 74 read with the old offset.
- Frames (2026-12-20 07:38-07:41, own pauses under 1 min each): `tests/data/metrics/upgrades_w3_pickaxe_damage_0.png`, `upgrades_all_pickaxe_92_171.png`, `tests/data/targets/workshop_w3_pickaxe_damage_0_33.png`, `tests/data/floors/floor_panel_world3_73_74.png`, `floor_panel_world2_current_55_w3_open.png`.
- Tests: test_game, test_upgrade_rows (green row, pickaxe row, its cost), test_upgrade_targets (the three steps, the pickaxe row bought on its bar alone and short on the real line), test_targets (World 3 move, panel reads, the deepest read across tabs, World 3 ore pairs); test_autoplay, test_policy_activities, test_detect_floor, test_floor_actuator, test_econ, test_challenges, test_smart_craft, test_inverted_hold, test_policy_chain_drones, test_star_parity, test_config_safety, test_workflow_safety.
- Not verified live yet: the World 3 Upgrades row scan and Buy, the pickaxe row Buy, the Workshop World 3 row, moves to World 3 floors, the climb past 74, floor detection on World 3 floors (no shipped profiles), star signs on the World 3 tab (not read).

| Local file | Change |
| --- | --- |
| `config/user_settings.json` | `stars.STAR_CHASE_FROM_FLOOR` 72 -> 102 (owner 2026-12-20: delve to the end of World 3) |

### World 3 Monument built; "Tap anywhere to continue" screens cleared by the overlay guard

- 02:20:49 `[TARGET] World 3 Monument (buy only): Buy tapped, page covered (dialog?)`: the Build worked and the game showed a full-screen "WORLD 3 UNLOCKED! ... World 3 Statues can now be built! / Tap anywhere to continue". `[RUNNING]` went False at 02:21:40 and every feature skipped "game not running" for about 40 min (the watcher reported it at 03:00). The automator dismissed it at 03:00 (own pause; a fresh screenshot showed the screen; one tap on the label, then the menu's X; frame `tests/data/overlay/world3_unlocked.png`). Behind it: Construct -> Monuments, "You unlocked even more new stuff"; the next one reads "Obelisk Level 64 To Unlock". Toasts afterwards: "New Code Unlocked! WTHREEPTWO (Options > Enter Code)", "World 3 Statues can now be Built!", "Chain Drone is now Grade 25!".
- `features/overlay_guard.py`: new screen kind `tap_to_continue` (template `images/workflows/hud/tap_to_continue_tpl.png`, the "Tap anywhere to continue" label; 1.000 on its frame, at most 0.50 on every other fixture). After the usual 60 s of "not running" the guard taps that label once (at most `MAX_CONTINUES` 2 per stall, holding the action lock, never while paused) and closes the menus it leaves open.
- `config/config_workflows.py` World 3 Monument: `export_key` `worlds_unlocked`, `export_done_at` 3 (2 in the 02:09 export, before the build), so the next export counts it bought (the covered page meant no count).
- Tests: test_overlay_guard (the kind, the label position, no match on other frames, one tap then the menus closed, no Back key), test_targets.

## 2026-12-19

### Targets: a later purchase never spends what an earlier target needs (owner, runtime)

- Request: "Ensure that lower priority purchases with overlapping requirements are not purchased before earlier ones. Ie. Don't spend the gems on plat 9 before world 3."
- `features/targets.py` `purchase_held(cfg)`, checked right before the Buy tap on the Construct/Workshop rows (`check_page`) and on the Upgrades page (`check_upgrades_page`): for every unfinished, enabled target earlier in the queue that shares a resource (gems, a bar, a vein zone, gold), the balance after this purchase must still cover that target's stored amount; otherwise the result is "held for <target> (...)" and nothing is tapped. An unknown amount or balance also holds (missing means never). Farming is unchanged: the later target still collects its resources.
- Live case: Platinize 9 (gems 4500, Valley veins 850e3) waits for the World 3 Monument (gems 7500, Valley veins 750e3), which is earlier in the queue.
- `_walk_target_steps` (the queue walk, nested `if` steps included) is shared with `bars_still_needed`.
- Tests: test_targets PurchasePriorityTest (gems held for the monument, enough for both, Valley veins shared, unknown amount holds, a done target claims nothing, the first target is never held, check_page taps nothing when held); test_game_data, test_upgrade_targets, test_econ.

### HUD gems read on gray frames; misread cost amounts cleared (runtime)

- Live after PR #121 (14:48): the World 3 Monument's data check showed "gems ?". The level scan passes its cached gray frame and `game_data.read_hud` took BGR frames only; gold kept reaching temp/metrics.csv through its own reader. `read_hud` now takes gray frames (gold 1.53e16 and gems 419 on the gray fixture).
- The deploy's PRE step removed the `_needs` entries written by the old reader (Platinize 9: Frostbite 34.7, Pinguinus 30.8; Volcano Vein Spawn Rate 2x: 8.7), so the next page visit reads them again with the fixed reader (backup in `~/scratch/obs/`).
- Tests: test_game_data.

### Shared data: prestige cutoff, gold and gems from the HUD, export on demand, Upgrades targets off the page; two fixes (owner)

- Request: "Fix 1 and 2. Have the game store a prestiged at time, and a timestamp for the data reads (invalidate/treat as missing if prestige newer). Allow stats export to be called if the information is required by a workflow. Gold is on the mine page. Gold and gems can be grabbed when levels are. That should replace the need to read target on the upgrade page."
- Fix 1 (misread amounts): the laid-out cost box clipped the last character ("3.47e12" -> "3.47e1" = 34.7 for Frostbite and Pinguinus on Platinize 9). `targets.read_needs` tries widths +0/+20/+40/+60 and keeps the longest read that parses and agrees with the box colour (a clipped read is a prefix of the full one). Fixture `tests/data/targets/platinize_9_row_crop.png` (13:46 crop): 850e3, 10e15, 3.47e12, 3.33e12, 3.08e12, 4500.
- Fix 2 (a page that did not open): 13:49 the Construct tile tap did not take; the main menu stayed and the check said "row not found", which released Platinize 9 for 30 min. `_open_page` now waits for the tile to go (one more tap, else "page did not open"); the tick keeps the target armed and looks again in 60 s, and only after `PAGE_OPEN_TRIES` (5) failures in a row releases as before.
- Prestige time: `run_tracker.prestiged_at()` (persisted in temp/run_tracker.json), set on a confirmed prestige or a level drop, not on a first reading with an unknown start. `features/game_data.py` treats every read from before it as missing: Currencies tabs, HUD gold and gems, the stats export (its own `time`, else the file time) and the stored cost amounts.
- Gold and gems: the level scan (`detect_level._record_xp`) calls `game_data.read_hud` (gold `read_gold`, gems `GEMS_ROI` (540,40,670,76), read 419 and 495 on today's frames). `balance("gems")`/`balance("gold")`; the gem box of a Construct row is now the cost "gems", so a short gem cost is seen without the page.
- Export on demand: `game_data.ensure_export(max_age_s, ...)` exports when the usable export is missing, from before the prestige or older; step `stats_export` gains `max_age_s` (a younger export is shared), target steps `export_max_age_s` (with `export_key`; set to 3600 on Volcano Vein Spawn Rate 2x). Validation and the dashboard editor have both fields.
- Upgrades page targets: each page visit stores the level and the bar and gold costs (`_note_upgrade_needs`); between visits `_upgrades_data_check` takes the bar from the Currencies panel and the gold from the HUD and keeps the page closed while one is short (logged "(from the data; page closed)"). The page opens to buy, after a purchase (new level), after a prestige, and every 30 min.
- Tests: `tests/test_game_data.py` (prestige cutoff for panel, HUD, needs and export; run tracker prestige time; HUD gold and gems; ensure_export; the export step's sharing; the Platinize 9 amounts; a tile tap that does not take; four failed opens stay armed, the fifth releases; Upgrades data check). `tests/test_upgrade_targets.py` step-order tests skip the trailing Platinize 9 step (moved last earlier today; they had not been run then). Also test_targets, test_workflow_safety, test_config_safety, test_zodiac, test_stats_export, test_econ, test_currency_panel, test_autoplay, test_policy_buy, test_workflow_engine, test_settings_patch_api, test_prestige_safety, test_policy_prestige, test_prestige_hold, test_report, test_screenshot_consumers, test_smart_craft, test_veinmorph; node test_dashboard_editors.cjs.
- Not verified live yet: the Upgrades data path (no Upgrades target is active), the on-demand export (the hourly export is younger than an hour).
### Volcano veins farmed on floor 70 (owner, runtime)

- Request: "Specify target floor for the collection of volcano veins to floor 70. That's the one that doesn't impact gem income (either directly on the first 2, or via game speed on the final 2)."
- `features/targets.py` `VEIN_FARM_FLOORS = {"volcano": 70}`: `vein_farm_floor` returns it for Volcano, the zone's last floor (72) otherwise. Live effect: the World 3 Monument farms its Volcano veins on floor 70 instead of 72.
- Tests: test_targets (pick and monument tick expect 70; Jungle stays 66).

### Targets: only gems short -> release, buy-only looks, the next target farms (owner, runtime)

- Problem (owner: "Bot appears to be mining for resource that it has an overkill amount of. (Just missing gems.) Preferred action would be to collect resources for the next target."): Volcano Vein Spawn Rate 2x read Cyrogem 2.46e10/8.75e9 and Pinnaclite 2.42e10/8.75e9 (met), gems short, and stayed armed on floor 72 for Pinnaclite: with nothing farmable missing, `pick_resource` returned None and the tick fell back to the last bar. The World 3 Monument (short Volcano veins) stayed queued behind it.
- `features/targets.py`: when a `gems_short_ok` step has every farmable cost met and only a gem box is not met (`_gems_only_short`; read short or unknown), the hold is released (prestige and floor free) and the step enters a gem wait (`_gems_wait`, `waiting_gems`): each `check_every_s` it does a buy-only look (`buy_only_tick`: shared data, the page when needed, a lit Buy is tapped). When a look finds a farmable cost short again, the wait ends and the step arms as usual. `waiting_nonbar` counts the gem wait, so later steps are not queued behind it; `idle_reason` treats it like a buy-only step.
- `features/workflows.py` `_target_skip`: a step in the gem wait is not "queued behind" the armed target (it holds nothing and only looks to buy), so it still buys when the gems arrive while the next target farms.
- `tests/test_upgrade_targets.py`: four step-order tests had gone stale with the Platinize 9 move (failing on `runtime` b67a9f1); their indices now skip the last step.
- Verified: `tools/run_tests.sh tests.test_targets tests.test_upgrade_targets tests.test_workflow_engine tests.test_workflow_safety` (226 OK; new `test_only_gems_short_releases_for_the_next_target`, `test_gems_wait_step_is_not_queued_behind_an_armed_target`). Deployed 14:12:10; the gems reached 900 first, so the target was bought at 14:18:29 and the World 3 Monument armed the same second (wants floor 72 for Volcano veins, Veinseeker+Void worn). Unverified in game: the release path itself (log line "only gems short"); expected when the Monument has its veins and still lacks gems (7500).

### Platinize Statue 9 moved to the end of the target queue (owner)

- Request: "Move plat 9 to the end." The step now follows "Challenge: mine floor 61"; Volcano Vein Spawn Rate 2x and the World 3 Monument come first. Platinize 9 was armed (floor 59, Icebloom), and an armed target keeps priority, so the deploy's PRE step removed `_armed`, `_armed_page` and `_farm_floor` from `temp/targets.json` (backup in `~/scratch/obs/`); its `_needs` amounts stay.

### Currencies panel: Volcano Veins row named (owner: "Retry currency grab")

- The chests tab shows a 17th row since the Volcano unlock, read as `row16` (unnamed). Grabbed live 2026-12-19 13:5x (own pause, about 2 min; panel opened with the cart, chests tab, closed with its X): "Volcano Veins" 7113. `TAB_ROWS` gains `volcano_veins`; the frame replaces `tests/data/currency_panel/panel_chests.png` (expected values updated, 17 of 27 filled) and `tools/cut_currency_names.py` cut `images/currency_panel/names/volcano_veins.png` (the other 74 templates unchanged, `--check` clean).
- Effect: `game_data.balance("Volcano veins")` reads, so the World 3 Monument's Volcano cost is judged from the data like the others; the earlier attempt (13:3x) closed the panel when a banner crossed the tab row.
- Tests: test_currency_panel, test_game_data, test_targets.

### Targets farm the last missing resource; Volcano Vein Spawn Rate 2x and the World 3 Monument queued (owner, runtime)

- Requests: "Add volcano vein spawn rate followed by world 3 monument as the next to targets." and "in all cases targets should pick the *final* missing resource in the list. Due to how void drone works."
- `features/targets.py`: `pick_resource` picks the last missing cost of the row (a bar whose box is not met, or veins read short with a farm floor) and the tick farms only that: the bar's best floor (`ore_map.best_floor([bar])`), or the vein zone's last floor (`state.target_veins`, Veinseeker + Void). Before: the floor with the most unmet bars, veins only after every bar. Live effect: Platinize 9 (Tin and Icebloom short) farms Icebloom (World 2) before Tin (floor 1).
- `veins` takes a comma list of zones for the first costs (`vein_zones`; validation and the dashboard field accept "Valley,Jungle,Volcano"); `gem_boxes` = the last "-" cost that is not a vein zone, so `gems_short_ok` also covers a row that lists gems first.
- New page `construct_monuments` (Construct -> Monuments, tab (666,1405)): anchored on "Build Cost:" (`images/workflows/targets/monuments_build_cost_tpl.png`), four cost lines, Build at +274. The page keeps its scroll, so `_monument_view` scrolls until Build is above the tab bar (seen at 1443 after a swipe).
- Steps after Platinize 9: "Volcano Vein Spawn Rate 2x" (Research; gems 419/900, Cyrogem 5.07e9/8.75e9, Pinnaclite 3.21e9/8.75e9; template "Volcano Vein", which scores at most 0.76 on other rows; `gems_short_ok`; `export_key` vein_2x_spawn_array >= 11) and "World 3 Monument" (Valley 6.07e6/750e3, Jungle 137e3/750e3, Volcano 7113/750e3 veins, gems 419/7500; `veins` Valley,Jungle,Volcano, `min_charges` 0, `gems_short_ok`). Obelisk 42 is reached (export).
- Read in game 2026-12-19 (own pauses, about 4 and 3 min; frames in `tests/data/targets/research_volcano_spawn_rate_unmet.png`, `monuments_world3_unmet.png`, `monuments_world3_scrolled_up.png`). The Currencies panel showed Cyrogem 5.07e9 and Pinnaclite 3.21e9 like the row; the sale's 13:37:33 read (3.9e9, 1.39e9) came before that pass's Craft All turned the ores into bars.
- Volcano veins row: named in the entry above.
- Tests: `tests/test_targets.py` LastMissingResourceTest (pick order, zones and gem boxes, the new rows and amounts on their frames, monument scroll, step order and validation, a monument tick on floor 72 for Volcano veins); two flow tests now expect the last missing bar (Cranium 42, Pinguinus). test_targets, test_game_data, test_workflow_safety, test_config_safety, test_upgrade_targets, test_econ, test_policy_chain_drones, test_suits_pulse; node test_dashboard_editors.cjs.

### Targets read progress from the shared data; one data grab serves every reader (owner)

- Request: "The stats export contains a record of what upgrades have been purchased. We also have a resource reading mechanism from the resource overview page. These combined should make browsing to target pages unnecessary except for purchase. [...] consolidate data collection so that single data grabs are shared between places that use it."
- New `features/game_data.py`: the latest stats export (parsed once per file change; `export_value("key")` / `"key[i]"`) and the Currencies panel balances with a timestamp per tab (`state.currency_panel_tab_ts`; `balance("Infernite")` = bars, `balance("Jungle veins")`, `refresh(tabs, max_age_s, ...)` reads only the stale tabs). A failed scan drops the times of the tabs it asked for and, as before, makes every balance unknown until a good read.
- `features/currency_panel.py`: a scan now merges its tabs into `state.currency_panel` instead of replacing the dataset (a read of `ores_w2` keeps the `chests` veins).
- Step `read_currency_panel` gains `max_age_s` (validation and the dashboard editor): tabs read within that many seconds by anyone are not read again. The Craft + Buy sale uses 60 s, so a target's read is shared. `econ.world2_count` and star chasing (`zodiac._read_levels`) read through `game_data`.
- `features/targets.py`: each page visit reads the cost amounts ("have/need", `read_needs`; an amount that disagrees with the box colour is dropped) and stores them in `temp/targets.json` `_needs` with the purchase count. Between visits `_data_check` judges each cost from the panel balance against that amount: while a cost is short the page stays closed (the vein farm and bar farm decisions use the data's met list); it opens to buy when every known cost is met, when nothing is known (amounts unread, a stale tab, gems only) and at least every `PAGE_RECHECK_S` (30 min). Buy-only targets use the same check.
- Steps can name `export_key` / `export_done_at`: counted as bought once the export reads at least that (a purchase made by hand); never takes a count back. Set on "Unlock Volcano Zone Veins" (`vein_researched_array` >= 11; the count is 10 after Jungle, history in the development notes).
- Not done: page `upgrades` targets still scan the Upgrades page (levels reset each run and gold is not on the panel); no export mapping for statues, Workshop or run upgrades (meaning not verified).
- Tests: new `tests/test_game_data.py` (export values, export done, tab freshness and merge, shared step read, needs off the Volcano row frame, data check decisions, a tick that stays off the page and farms the short veins); test_targets, test_econ (panel helpers now set per-tab times), test_currency_panel, test_zodiac, test_stats_export, test_workflow_safety, test_config_safety, test_workflow_engine, test_settings_patch_api, test_prestige_safety; node test_dashboard_editors.cjs.

### Drone suits: Veinseeker + Void while a target farms veins (owner, runtime)

- Owner ~10:35: "When locked on a floor to harvest veins, the drone swapping mechanism should switch to vein drone and void."
- New suit condition `vein_farm` (`features/policy/drones.py`): true while a `target_upgrade` step holds its vein zone's last floor for short veins (`state.target_veins`, set by `targets.tick` only on the vein farm floor once the bars are met; already a belief and a `Facts` field). It is the first row of `stars_gold` and `stars_bars` (`config/strategies.VEIN_FARM_ROW`): Veinseeker + Void over every bomb row. Guards and the golden-clear row still come first; `off` has no rows. The live protocol is `stars_bars` (deep).
- Verified: `test_policy_chain_drones` (new `test_vein_farm_wears_veinseeker_and_void`: both protocols, any bomb slot; guessed floor and pause leave the suits), `test_drone_suits`, `test_autoplay`, `test_arbiter`, `test_strategy_store`, `test_strategy_adapter`, `test_strategy_api`, `test_strategy_replay`, `node --test tests/test_dashboard_strategy.cjs`. Not yet seen live: the Volcano target is still farming its bars (floor 68); the swap comes when it moves to floor 66 for the Jungle veins.

### Target: Unlock Volcano Zone Veins first; sale bar targets follow the known targets (owner, runtime)

- Owner ~10:10: "Add the jungle veins upgrade as a target, at the front of current queue. Include targetting fetching the veins. Ensure that the custom sell target list respects all known targets when it comes to choosing which excess to sell." Then: "Err volcano upgrade. Using jungle". Both Jungle research rows are bought (stats export 09:19: `vein_researched_array` 10, `vein_2x_spawn_array` 10); the open Research row is "Unlock Volcano Zone Veins" (seen 2026-12-12 14:03: Jungle veins 38/585e3, two bars 8.55e9 each; icons orange shell and dark log = Infernite + Blood-Onyx by the unlock pattern, INFERRED).
- New step "Unlock Volcano Zone Veins" (`construct_research`, template `research_volcano_veins_tpl` = the word "Volcano" from row 1 of `tests/data/targets/research_jungle_spawn_rate_unmet.png`; the whole "Unlock ... Zone Veins" title scored 0.864 on the Deepsea row, the word alone 0.685), costs `-,Infernite,Blood-Onyx`, `veins: 'Jungle'`: short bars are farmed first (floors 67-70), then the Jungle veins on floor 66. It is the first unfinished target step, so Platinize 9's farm queues behind it. `veins` now accepts `Jungle` (validation, dashboard editor).
- Sale (`econ`): a SELL_BAR_TARGETS entry counts only while an unfinished target step needs that bar (`econ.active_bar_targets`); entries for finished targets (Platinize 7 and 8: Sandcasium, Thunderstone, Crabrock were still held at 10:07) are ignored and logged once per pass. In SELL_MODE targets, `apply_target_holds` now lets a target's ore through to the sale once its bars reach its listed number (only the excess is sold); a target's bar without an entry, or with an unread count, is still kept whole. Default list + `infernite=8.55e9, blood_onyx=8.55e9`.
- Deploy: Platinize 9's saved arm (`temp/targets.json` `_armed`) released at the restart so the Volcano step arms first (the armed target otherwise keeps priority).
- Verified: `test_targets` (Volcano row read: met [False]*3, Buy y 550, no match on the Jungle/Deepsea rows; step order and floor 66), `test_econ` (stale entries ignored, excess above the list sold, unread count kept, pass mode keeps all, unreadable target list keeps every entry), `test_prestige_safety`, `test_policy_activities`, `test_policy_prestige`, `test_policy_autofire`, `test_legacy_autofire`, `test_settings_patch_api`, `test_workflow_safety`, `test_config_safety`, `test_workflow_engine`, `test_veinmorph`, `node --test tests/test_dashboard_editors.cjs`.
- Live (addd045, deployed 10:15:21, 0 tracebacks): 10:24:42 "Unlock Volcano Zone Veins: armed (Plenty+Transmuter 14296); prestige held"; the row crop (`temp/targets/Unlock_Volcano_Zone_Veins_20261219_102442.png`) reads Jungle veins 188e3/585e3, 818e6/8.55e9, 6.63e9/8.55e9; 10:26:43 "farming floor 68 for ['Infernite', 'Blood-Onyx']"; every other target, Platinize 9 included, "queued behind Unlock Volcano Zone Veins". Bar names confirmed by the Currencies panel (Infernite 860e6, Blood-Onyx 6.78e9 bars). Not yet seen live: the switch to floor 66 for the veins, the purchase, and a sale pass with the new holds.
- Local `config/user_settings.json` (automator, 10:16):

| File | Key | Old | New |
|---|---|---|---|
| `config/user_settings.json` | `selling.SELL_BAR_TARGETS` | sandcasium ... pinguinus (Platinize 8 and 9) | same **+ infernite=8.55e9, blood_onyx=8.55e9** (live key; the Platinize 8 entries are now ignored by the code) |
| `temp/targets.json` | `_armed`, `_armed_page`, `_farm_floor` | Platinize Statue 9 (Valley), construct_platinize, 1 | removed before the restart (backup `~/scratch/obs/targets.backup.101507.json`) |

### Transmute hold: free Cherry stacks go to a Battery Fire All first (owner, runtime)

- Owner: "For the transmute pulse / hold workflows, include a cherry bomb charge check, so that if there are cherry bomb charges they are spent on battery bomb (fire all) rather than on the slow bomb charge pulse." Manual Fire consumes pending Cherry stacks (the auto bomber's Cherry toggle stays paused), so each pulse tap or hand press used to spend one.
- Detection: pending stacks turn every panel count green except the Cherry's own (its stack count shows green above the icon; CHANGELOG 96c4efd). New `digit_reader.count_colour` (green / white / yellow / None, `_ink`'s masks) and `floors.cherry_pending` (7 count boxes, 3 must agree; None when it cannot tell). `transmute_hold.read` adds `cherry` and the Battery count.
- `transmute_hold._step` (every variant: long, pulse, alternate, inverted presses), after the frame gates and before setup or any Fire: stacks pending and Battery > 0 -> queue `bomb_spend_cherry` (open panel if closed, Fire All mode, Battery Fire All) urgent and wait; at most once per `CHERRY_RETRY_S` (30 s); after `CHERRY_MAX_TRIES` (3) spends that leave the counts green it fires on until they read white again. Battery 0 or unread, or no clear read: fires as before. The wait counts as a yield (no drone / Chain restore). The next setup puts the Transmuter and slow mode back, as after the bomb rotation.
- Verified: `test_transmute_hold` (new `CherrySpendTest`: green frame `transmute_hold/transmuter_selected_fireall.png` True, white `floors/drones_running_bomb_panel.png` False, Battery reads 234; queue/wait/give-up/reset), `test_transmute_pulse`, `test_inverted_hold`, `test_hold_phase`, `test_hold_stock_start`, `test_autoplay`, `test_bomb_chain`. Live: the 07:16 frame read white (no stacks); first live spend not yet seen.

### Platinize Statue 9 farms its bars (Tin) while only gems are short (owner, runtime)

- Owner ~05:00: "Target resource collection for the final statue (tin collection)". Platinize Statue 8 was bought 04:01 (gems ~4240 -> ~390). Step "Platinize Statue 9 (Valley)" now farms (no `farm: False`, check every 300 s): the unmet bars' best floor, Tin first (`ore_map.best_floor` 1; the Plat Strat guide farms Tin on floor 1). The 04:51 look read veins ok, Tin, Pinguinus and gems short.
- A short gem cost used to release a farming target ("waiting for a non-bar cost"), so the step would never farm with ~390 of 4500 gems. New step option `gems_short_ok` (validated boolean, `workflows._target_cfg`): `targets.tick` drops the gem box (the last cost) from the blocking costs; the Buy still waits until every box is met. A short vein box still waits. While armed the target holds prestige and keeps lootbug gem buys off (`target_saves_gems`), as every gem-cost target does.
- Verified: `test_targets` (new `test_gems_short_ok_farms_the_bars_while_only_gems_are_short`, fails without the fix), `test_upgrade_targets`, `test_econ`, `test_policy_buy`, `test_workflow_safety`.

## 2026-12-18

### Targets: the remaining platinizes (rows 8 and 9), buy-only (owner, runtime)

- Owner ~23:05: "Ensure remaining platinizing statues are set to be built when resources permit." Stats exports: 6 platinized at 17:13/18:18, 7 at 19:35/20:47 (`statue_*_set1` = 3; statues 2 and 3 gilded only); the 7th (Deepsea: Lapis, Quartz, Glacialite, Twinklestone) was built by the owner. The cost row follows the count (wiki order; Platinize 4 Space was the 4th row read live), so rows 8 and 9 remain.
- New steps after "Platinize Statue 4 (Space)": "Platinize Statue 8 (Beach)" (650k Beach veins; Sandcasium, Clamite, Thunderstone, Crabrock; 4250 gems) and "Platinize Statue 9 (Valley)" (850k Valley veins, World 3; Tin 10q, Frostbite, Icebloom, Pinguinus; 4500 gems). Buy-only like Platinize 1 (`farm: False`, check every 900 s): buys once every cost box shows met, holds no floor or prestige; 9 waits behind 8 (same Statues tab).
- Side effect: while they are unfinished the sale keeps those seven World 2 ores (`targets.bars_still_needed`), on top of SELL_BAR_TARGETS.
- Verified: workflow validation, `test_upgrade_targets` (new `test_remaining_platinize_steps_are_buy_only_in_order`), `test_targets`, `test_econ`, `test_policy_buy`, `test_workflow_safety`. Unverified live: the row 8/9 cost reads and a buy (gems 2740 < 4250 now).

### Challenge target: mine floor 61 (owner, runtime)

- Owner ~22:40: "target floor 61 for mining until the current challenge is complete (it can be interrupted for star buffs)". New step "Challenge: mine floor 61" (page `challenge`, costs Macawrock: `ore_map.best_floor` 61, Macawrock/Cocore) after "Rainbow Floor Multi 10" (done 22:31, level 10). Like the Demonite challenge: arms from 300 Plenty, farms with Plenty on auto-fire, yields its floor to star buffs, lets go at 0 Plenty, done at the yellow menu dot (0 px at 22:40, threshold 150). While unfinished the sale also keeps Macawrock (`targets.bars_still_needed`).
- Live 22:58: after the deploy restart the challenge armed but reported "climbing (deepest floor None)" while star following parked on floor 41; another path synced the deepest floor and it moved to floor 61 at 23:00:36 (Plenty on auto-fire). Fix: `targets.challenge_tick` calls `floors.sync_max_floor` when `_max_floor` is unknown (the run's deepest floor survives in econ), as the upgrades target already did (`test_targets` `test_a_restart_does_not_leave_the_challenge_climbing`, fails without the fix).
- Verified: `test_upgrade_targets` (new `test_floor_61_challenge_step_is_last`), `test_targets`, `test_econ`, `test_challenges`, `test_workflow_safety`.

### Drone suits follow the bomb the floor check chose (owner, runtime)

- Problem: the auto-fire check settled the suits (`drone_suits.settle`) after the slot read but before the bomb decision, so the suits followed the bomb the check found. A new bomb's pair waited for the next check (16-35 s measured today), and twice (21:35:05, 21:41:29) Chain + Midas went on for the outgoing Plenty and Elixir + Starburst came back 4-5 s later. Owner: "Please make the obvious order change."
- Change: `floors._manage_autofire` records the suit inputs (`_suit_pending`); `floors.manage_autofire` settles them with `_settle_suits` after the check, on the slot the check ended with (a check without a decision, such as a farm pulse, keeps the slot it read). Same guards (Grainbow hunting, pause, prestige/forced bomb, guessed floor via the protocol row); a swap that leaves the Drones menu open still returns "suit swap left the mine", now after the auto-fire taps.
- Verified: `test_autoplay` (new `test_the_suits_follow_the_bomb_this_check_chose`; the menu-open test now checks the swap comes after the taps), `test_drone_suits`, `test_suits_pulse`, `test_arbiter_cutover`, `test_transmute_hold`, `test_targets`, `test_workflow_safety`.

### Sale: rows with 0 ore are left locked (owner, runtime)

- Owner: "The auto sell feature can skip toggling rows that have 0 ore (makes no difference)." New `econ.drop_empty` (with `econ.world2_count`, which `world2_bars` now uses): `_step_sell_surplus` drops ores the fresh Currencies panel read (SELL_MODE targets, at most 120 s old, no scan error) shows at 0 ore, so they get no unlock tap and need no scroll (`[SELL] no ore, row left locked: ...`). An unread count (pass mode, stale or failed read) keeps the ore as before.
- Verified: `test_econ` (new `SaleSkipsEmptyRowsTest`), `test_currency_panel`, `test_workflow_safety`.

### Target Rainbow Floor Multi 10; the sale keeps target ores; four bar targets removed (owner, runtime)

- Owner ~21:20: "Add a target for the final w2 upgrade, rainbow floor multi. Target L10." New step "Rainbow Floor Multi 10" (`config/config_workflows.py`): page `upgrades`, row `w2_rainbow_floor_multi`, Pinnaclite (ore_map best floor 72), `arm_floor` 72. The row unlocked at player level 200 (reached ~21:10); its icon crop is not in the library yet, so the step logs and backs off until it is committed. To learn the crop, the `read_upgrade_rows` step in `craft_and_buy` is TEMPORARILY on again (off since 2026-12-16); it goes off again with the crop commit.
- Owner: "Confirm that the auto sell thing will not interfere and sell the ore (for any target)." It could: SELL_MODE was `targets` live and the sale's candidates included Cyrogem and Pinnaclite (not reached by the row scroll so far, by luck). New `targets.bars_still_needed` (bars of every `target_upgrade` step not `_disabled` and not done) and `econ.apply_target_holds`: `_step_sell_surplus` never unlocks those ores, in both sell modes (`[SELL] kept for targets: ...`); an unreadable workflow list keeps every ore. With the live progress file only Pinnaclite is held.
- Owner: remove the bar targets of the first four World 2 ores. `SELL_BAR_TARGETS` patched live (backup in ~/scratch/obs): lapis, quartz, glacialite and twinklestone dropped; sandcasium, clamite, thunderstone, crabrock, frostbite, icebloom, pinguinus kept. Local setting only (`config/user_settings.json`).
- Crop: `buy.upgrades` is off in the live strategy, so Craft + Buy never opened the Upgrades page; a TEMPORARY step (deploy 21:27) opened it and ran the read-only row scan outside the buy branch. The 21:28 scan learned `row_22` = Rainbow Floor Multi (4/40, Pinnaclite 3.49e9/2.23e9, gold 9.23e15/850e9), committed as `w2_rainbow_floor_multi.png` (matches only its row, top 887 in `tests/data/metrics/upgrades_w2_rainbow_floor_multi_4_40.png`; <= 0.58 against every other crop) with `KNOWN_CAPS` 40. The temporary step is removed again (row scan off on `runtime` as before).
- Verified: `test_econ` (new `SaleKeepsTargetOresTest`), `test_upgrade_targets`, `test_upgrade_rows`, `test_targets`, `test_workflow_safety`. Unverified: the crop and the target arming and buying live.

### 3x Experience buff: no Veinmorpher privilege (runtime)

- Owner: "Remove the veinmorpher privilege. There is no more scarcity for bombs." The 2026-12-11 (g) "Confirm lift" exception in `bomb_policy.exp_buff_fire` kept a Veinmorpher in excess on auto-fire outside prestige runs, so in the deep run the buff never fired the Exp Bomb (19:40 buff: `exp_autofire: unchanged`, value order `veinmorph excess`).
- Change: the exception and the `vein_count` argument are removed (arbiter row `features/policy/autofire._buff_row` and the legacy shadow `features/policy/legacy_autofire`). The other exceptions stay: target farming, Grainbow hunting, a preset floor minimum, and outside prestige runs floors from `BOMB_DESTRUCT_FLOOR` (60) unless Exp is in excess.
- Verified: tests `test_veinmorph` (exceptions test rewritten), `test_legacy_autofire`, `test_arbiter`, `test_arbiter_cutover`, `test_policy_autofire`, `test_policy_journal`, `test_workflow_safety`. Live: watch the next 3x Experience buff for `3x Experience buff: Exp Bomb`.

### Star chasing skips maxed stars (runtime)

- Owner: stars that are maxed leave the Stargazing menu but still show on the floors and waste star time; check whether the stats export has the stargazing levels, check whether the current star (the purple arrow, Sagittarius, floor 46) is maxed, and exclude maxed stars unless that sign is the STAR_SIGN choice.
- Found: the export's `stars_star_level_array` (23 entries) holds each star's level in the wiki's Stars table order (Aries ... Pisces first). 18:18: Aries 15, Taurus 15, Gemini 15, Cancer 11, Leo 1, Virgo 16, Libra 5, Scorpio 21, Sagittarius 15, Capricorn 13, Aquarius 4. Sagittarius is at its wiki base cap 15 and has not moved since 04:13 despite parks on it: the current star is maxed. Every other sign is below its base cap.
- `zodiac.BASE_CAPS` (wiki base caps), `zodiac.levels_from_export` / `_read_levels` (temp/stats_export/latest.json, re-read when it changes, nothing under `OBELISK_NO_DEVICE`) and `zodiac.maxed_signs()` (level >= cap, never the STAR_SIGN sign). `floors.pick_sign` drops floors with a maxed sign (None when only those are left), so star_park, star_follow and vein_spend never pick one; `activities.star_park`/`star_follow` no longer keep or hold a park on a maxed sign (the park is released like a buff end). The panel log marks them (`46 sagittarius maxed`).
- Live effect: with STAR_SIGN `leo` the happybot buff park on 46 Sagittarius was kept over Leo on 26; after the deploy the park leaves 46.
- Verified: `tests.test_zodiac` (new `MaxedSignTest`), `tests.test_policy_activities` (new maxed-park test), `tests.test_veinmorph`, `tests.test_star_parity`, `tests.test_sign_rotation`, `tests.test_buff_no_park_log`; the reader on the live export returns `{sagittarius}`. Unverified: cap bonuses (super star "Star Level Caps +1", skill tree, pets) are not read, so a sign whose cap was raised would be skipped at its base cap; the export is hourly, so a sign that just maxed is chased up to an hour longer.

### Star floor signs: a failed panel look is logged and retried after 60 s (runtime)

- Owner: "Why is bot on deepest floor?" After the 12:57 restart (PR #117 deploy) the miner climbed to floor 72 (STAR_CHASE_FROM_FLOOR; the climb state is not kept over a restart). The first star floor panel look at 12:58:16 (the first gRPC input after the start) did not open Floor Select; `refresh_sign_floors` returned None without a log line, and `_sign_looked` made the next look wait SIGN_RECHECK_S (600 s). A star buff ran 13:00-13:05 with "known star floors []" and the miner stayed on 72.
- `refresh_sign_floors` logs "[FLOORS] star floor panel did not open: signs not read, retry in 60s"; `_star_signs_due` retries after `floors.SIGN_RETRY_S` (60 s) when the last look is newer than the last read. A good read keeps the 600 s re-read.
- Verified: `tests.test_star_parity` (two new tests), `tests.test_sign_rotation`, `tests.test_buff_no_park_log`, `tests.test_policy_activities`. Unverified: why that one panel open failed (a lost first gRPC tap or a game screen not ready).
### Currencies panel: the logged scan duration (fix)

- Live 2026-12-18 16:05: `[CURRENCY] read ores_w2 in 1791963560.7s`. `_publish`
  subtracted the scan's `time.monotonic()` start from `time.time()`. The log
  now uses the monotonic clock; `currency_panel_ts` stays wall clock (the
  age checks, `econ.world2_bars`). Log only: no read, value or timestamp
  changed.
- Verified: new `test_the_logged_duration_is_the_scan_time` in
  `tests/test_currency_panel.py` (fails on the old line with 1791963560.2 s,
  passes now); `test_currency_panel` 29 tests OK.

### Craft + Buy: sell by World 2 bar targets (owner, PR)

- Owner: an alternate setting for the Craft + Buy sale that uses the
  resource tracking (Currencies panel): sell the ores of resources that are
  not targeted, or whose bars are above the target; easy to configure;
  start with the Platinize costs of the remaining statues (the World 2 part
  of the wiki checklist); ignore World 1 like the existing sale.
- New registry section `selling` (dashboard card "Selling", both keys live):
  `SELL_MODE` `pass` (default, unchanged behaviour) or `targets`, and
  `SELL_BAR_TARGETS` ("ore=bars,..." over World 2 ores; World 1 names,
  unknown ores, repeats and bad numbers are rejected by validation). Default:
  the 11 World 2 bars of Platinize Statues 7-9 from the wiki checklist.
- New pure `features/policy/sell_targets.py` (`parse`, `decide`);
  `econ.apply_bar_targets` filters `surplus_for_pass()` in `targets` mode:
  untargeted ores and ores whose bars reached the target are sold; bars below
  target, unknown, read more than 120 s ago, or a last scan that failed keep the
  ore (CodeRabbit, PR #118). The sell step
  logs `[SELL] kept by SELL_BAR_TARGETS: ...`.
- `craft_and_buy`: inside the `sell_surplus_on` branch, a `sell_targets_on`
  branch reads the Currencies panel's `ores_w2` tab (optional) before opening
  Sell. New condition kind `sell_targets_on`.
- Verified: new `SellBarTargetsTest` in `tests/test_econ.py` (parse, filter,
  stale counts, step log, workflow wiring, validation); `test_econ`,
  `test_settings_patch_api`, `test_registry`, `test_workflow_engine`,
  `test_replay`, `test_policy_buy`, `test_autoplay`, settings/strategy store,
  targets, incidents, arbiter, resource panel; `node --test tests/*.cjs`.
- Not verified in game: the bot has not run `targets` mode yet. The active
  `deep` preset has `buy.sell_surplus` off, so nothing sells until it is
  switched on. A targets read replaces `state.currency_panel` with the
  `ores_w2` tab alone until the next full read. Sell-row templates exist only
  for Lapis through Frostbite: Icebloom, Pinguinus and Macawrock onward are
  logged "not found" (pre-existing gap).

### Currencies panel: read it into state, and close the HUD panels like menu pages (owner, runtime)

- Owner: build an intake for the mine HUD's top-right "Currencies" panel (the
  cart button at about (837,48)): parse the tabs it asks for, publish them as a
  dataset like the level state, and make that panel and the "Stat Pages" panel
  next to it closable wherever workflows close a main menu page.
- New `features/currency_panel.py`. `parse_tabs` takes `chests`, `ores_w1`,
  `ores_w2`, `stars` (one name, a list or a comma string; blank = all four; an
  unknown name raises ValueError, the locked tabs 4 and 5 are not readable).
  `read_rows` names each row by comparing its binarised name with the 74 masks
  in `images/currency_panel/names/` (cut by the new
  `tools/cut_currency_names.py` from `tests/data/currency_panel/`) and reads
  the numbers with `core.digit_reader.read_cost_text` (one column for chests
  and stars; ore and bars for the two ore tabs). `scan` opens the panel, taps
  only the requested tabs, reads, closes the panel with its X and publishes
  `state.currency_panel` = `{tab: rows}` plus `currency_panel_ts`,
  `currency_panel_tabs` and `currency_panel_last_error`; `value(tab, name,
  field)` reads one value. The rows read are stored whenever there are any, and
  a scan whose panel would not close again is a failure with the cleanup error
  in `currency_panel_last_error` (review). `/api/state` gets a
  `"currency_panel"` section
  (`tabs`, `read`, `last_ts`, `last_age`, `last_error`), the panel's analogue
  of `detect_level`.
- Workflow step `read_currency_panel` (`tabs`, `optional`), in
  `config/validation.py`, `features/workflows.py` and the dashboard editor
  (`web/static/js/dashboard-workflow-editor-core.js`), and a new built-in
  workflow `currency_panel` (disabled by default, every 900 s, order 95).
- Navigation: `features/ui_nav.py` names and closes the two HUD panels as
  pages of their own (`currency_panel`, `stat_pages`) with new templates
  `images/workflows/hud/{currency_panel_tpl,stat_pages_tpl,panel_close_tpl,
  currency_cart_tpl}.png`. `_close_menu` in `config/config_workflows.py` is
  now an `if` step: the shared menu X if it shows, else the panel X
  (450,1362), settling on `not any[menu X, panel X]`. `core/stuck_guard.
  KNOWN_MENUS` and `features/overlay_guard.MENU_PAGES` name both pages.
- Verified: live on the emulator (read only, bot paused) all four tabs read
  74 of 74 rows and published, and the Stat Pages panel opened, was detected
  as `stat_pages` and closed with its X. Tests: new `tests/test_currency_panel.py`
  (every row and value on the four fixtures, selected tab, `parse_tabs`, a
  replayed game for `scan`: all tabs, requested tabs only, already-selected
  tab, unknown tab, panel that does not open, missing cart button, not on the
  mine, a tab that does not select, a panel left open, Stat Pages closed
  first, the workflow step, and the `_close_menu` conditions on the
  fixtures), `tests/test_ui_nav.py` (new pages, close points, `back_to_mine`
  closing both panels), `tests/test_workflow_engine.py` and
  `tests/test_challenges.py` (the new close step shape). Ran
  test_currency_panel, test_ui_nav, test_challenges, test_overlay_guard,
  test_stuck_guard, test_workflow_engine, test_dashboard_security,
  test_config_safety, test_incident_deep_delve_menu_retry and
  `node --test tests/*.cjs`: all pass. The incident replay
  `deep_delve_menu_retry` was re-blessed: the close step now logs the branch
  choice and the panel-X miss instead of the menu-X miss (same taps, same
  failure, 0.3 s more virtual time for the branch condition's frame).
- Not verified: the workflow step inside a live workflow run (the panel was
  read through the module directly), a live read while the bot is mining, and
  the `panel_x` branch of `_close_menu` inside a real workflow. The dashboards
  show nothing for the dataset yet (state and API only).

### Archaeology at level 42, stage 14: push and farming splits (docs and tools only)

- Owner asked for the stage 15 chance and the farming split after dirt polychrome and the epic card. `tools/arch_optimizer.py` profile updated (level 42, stage 14, cards, rows 14/20/21/25); `docs/ARCHAEOLOGY.md` section "Level 42, Stage 14". Push 4/38/0/0/0 (1.44% per run to stage 15); farm 3/2/18/0/19.
- Verified: `check` matches the panel; 20,000-40,000 simulated runs. Unverified: split inferred from the panel; simulated rates.

### Starburst drone buff: star logic skipped while it runs (owner, runtime)

- Owner: "Add detection for [the Starburst drone] buff. When active, checking for stars can be skipped. (The frames should still be grabbed for use on level detection. Just star logic can be skipped.) That buff does auto star catching, so ours is redundant."
- New template `images/workflows/hud/starburst_buff_tpl.png` (29x29, cut from a live frame with the buff in the top row, fixture `tests/data/hud/starburst_buff_active.png`), `floors.starburst_buff` (ROI x 0-80, y 500-1000, threshold 0.8). Scores: 1.00 on three live frames (also 45% darker), 0.60 on the Void fuel icon in the next row, <= 0.70 on 178 saved buff column frames without it.
- `buff_zone.starburst_detect` (fast watcher, mine frames only, debounced like the other buff edges) keeps `state.starburst_buff_on` and logs `[BUFFZONE] Starburst buff on/gone`; `buff_zone.skip_stars()` is true in BUFF_ZONE_MODE act while it is on. The star stream then skips the star buffer, targets and taps (`Stream.push(stars=False)`); the frame still feeds the floor/level readers, the rainbow (Grainbow) check and the watchers, and the regular watcher tick keeps its cadence. The burst worker (STAR_STREAM_MODE off) skips the same way. Star-floor parking on the telescope buff is unchanged.
- Verified: `tests.test_buff_zone`, `tests.test_star_stream`, `test_star_catcher`, `test_watchers`, `tests.test_buff_no_park_log`, `tests.test_settings_patch_api`; live 11:13:42 "Starburst buff on" on the first frames after the deploy. Owner: the fuel catches super stars too, and the reason for the skip is an upcoming challenge "Collect 1,000 super stars via auto catch", which our own taps would have taken from the auto-catch.

## 2026-12-17

### Stats export: the export's game speed lags, it is not structurally low (docs, setting hint)

- The first hourly run with the speed check (runtime 18df2a0, 18:18:25) logged `export 2.2572, measured 2.26 (553.5 ms over 21 clears); GAME_SPEED 2.26 unchanged`. The 1.6% gap seen at 13:43 (2.2248) is gone, so the docs, the code comment and the `STATS_EXPORT_GAME_SPEED` hint now say the export value can lag (cause unknown) instead of "reads ~1.6% low". No behaviour change.

### Target: Platinize Statue 4 (Space), farmed (owner, runtime)

- Owner ~18:40: "Add the next statue platinize as a target", "just need to farm singularity until it is finished then buy". The 18:18 stats export shows three statues platinized (`statue_0/6/7_set1` = 3), so the next is the 4th (wiki row: Space veins 250k; Lunarium 8.22t, Earth-C-137 6.97t, Meteorite 6t, Singularity 5.22t; 3250 gems).
- Step "Platinize Statue 4 (Space)" on page `construct_platinize` after "Platinize Statue 1 (Stone)" in `config/config_workflows.py`, farming (no `farm: False`): the page check marks each cost box met/short and farms `ore_map.best_floor` of the short bars only (Singularity alone: floor 30), Space veins after the bars, then taps Platinize Statue.
- Verified: workflow validation, `tests.test_targets`, `tests.test_upgrade_targets`, `tests.test_policy_buy`. Unverified: the live cost read for this row (the platinize page layout was calibrated on Platinize 1).

### Target: Rainbow Vein Chance 10 (was 15; owner, runtime)

- Owner ~16:30: "Switch Rainbow Vein Chance target to 10 levels". Step renamed "Rainbow Vein Chance 10", `level` 10 in `config/config_workflows.py`; other fields unchanged (Cyrogem, `farm_floor` 70, `arm_floor` 72). Live level was 6/30 at 16:29.
- Verified: `tests.test_upgrade_targets`, `tests.test_upgrade_rows`. The saved arm under the old name is not restored by name; the renamed step re-arms through its normal page check (the stale arm was migrated by hand; PR #115 now drops it).

### Targets: a saved arm whose step was renamed or removed no longer blocks

- Problem: renaming the armed step "Rainbow Vein Chance 15" to "Rainbow Vein Chance 10" (runtime, owner) left `temp/targets.json` `_armed` under the old name. `targets._step_active` counted an unknown name as active, so the restart restore kept it, and `workflows._target_skip` queued the renamed step "behind Rainbow Vein Chance 15 (armed)" with no `[TARGET]` line. Live, the state file was migrated by hand.
- Change: `targets._find_target_step` tells a failed workflow lookup (still counts as active) from no step of that name in any loaded workflow (user workflows included), which `_step_active` now counts as inactive, so `restore_after_restart` drops the stale arm. New `targets.step_missing(name)`; `_target_skip` ignores an armed name that is neither in the running workflow nor in any loaded one.
- Verified: new tests in `tests/test_upgrade_targets.py` (renamed arm dropped on restart, failed lookup keeps it, missing arm does not queue, a real armed step still does); `tests.test_targets` flows that arm made-up names get stand-in steps. Ran test_upgrade_targets, test_targets, test_policy_buy, test_floor_auto, test_detect_floor, test_workflow_safety.

### Target: Rainbow Vein Chance 15, farms floor 70 (`farm_floor`)

- Problem: the owner asked for a new upgrade target like Triple Contract Chance: **Rainbow Vein Chance to level 15**, mining on **floor 70** for its Cyrogem Bars, because floor 71 has a speed penalty. `target_upgrade` page `upgrades` had no way to choose a farm floor: it always used `ore_map.best_floor`, which for Cyrogem is floor 71 (80 % Cyrogem / 20 % Pinnaclite, Pinnaclite's modifier Game speed -25 %).
- Change: new optional step field `farm_floor` (page `upgrades` only, validated 1..999) on `target_upgrade`; `config/validation.py`, `features/workflows.py` `_target_cfg`, `features/targets.py` `target_farm_floor` used by `upgrades_tick` instead of `ore_map.best_floor`, and a "Farm Floor Override" field in the dashboard workflow editor (`web/static/js/dashboard-workflow-editor-core.js`). New row crop `images/workflows/menu/this_prestige/upgrades/rows/w2_rainbow_vein_chance.png` (70x116) cut from the live Upgrades frame 2026-12-17 ~04:53 at player level 196, saved as `tests/data/metrics/upgrades_w2_rainbow_vein_chance_4_30.png` (row top 962, 4/30, Cyrogem 495e6/1.56e9, gold 101e12/620e9). `upgrade_rows.KNOWN_CAPS["w2_rainbow_vein_chance"] = 30` (wiki). Step "Rainbow Vein Chance 15" in `config/config_workflows.py` (`row` `w2_rainbow_vein_chance`, `level` 15, `costs` Cyrogem, `farm_floor` 70, `arm_floor` 72, `min_charges` 1700, `check_every_s` 300), queued after "Fuel Save Chance 13".
- Verified: `tests/test_upgrade_rows.py` (new row test: name, level 4/30, costs, and no match in the six other fixture frames), `tests/test_upgrade_targets.py` (step fields and validation, `farm_floor` in `_target_cfg`, override requests floor 70 while `ore_map.best_floor(["Cyrogem"])` is 71, validation rejects `farm_floor` outside page `upgrades` and 0), `tests/test_dashboard_editors.cjs`; full `test_upgrade_targets` + `test_upgrade_rows` (116 tests) passed. Crop calibration: 1.0 own row, <= 0.39 other rows of the frame, <= 0.57 other W2 crops (`w2_golden_vein_chance`).
- Not verified: the target arming and buying live on this row (same code path as Triple Contract Chance, whose Buy tap was seen live 2026-12-16). From 4 to 15 is about 8.6e10 Cyrogem Bars (0 -> 15 about 9.0e10) and 3.4e13 gold by the wiki cost formula; the floor 70 bar rate is unmeasured (~40 h at 2e9 bars/h).

### Stats export sets GAME_SPEED from the measured auto-fire period

- Problem: `GAME_SPEED` (the phase timing's period, 1250 ms / speed) was set by hand and had gone stale (2.12, 590 ms, against a real 2.26, 553.8 ms). The owner asked for the speed to be read at each export and set where it affects the timing. The export's `game_speed_multi` (2.2248) is about 1.6% below the menu's 2.26 and the measured period, so it cannot be used directly.
- Change: after each export, still on the mine, `stats_export.measure_period` reads ~12 s of auto-fire timer-bar resets (read only), takes the least-squares period (missed clears count as whole ticks; irregular gaps, fewer than 8 clears, or a value outside 0.97-1.08x the export are rejected) and `sync_game_speed` patches `GAME_SPEED` to 1250 / period rounded to two decimals, through `web.config_api.patch_settings` (saved and live; it now takes a `source` for the bot.log line). New live setting `STATS_EXPORT_GAME_SPEED` (transmute_hold, on). One `[STATS] game speed: export X, measured Y (P ms over N clears); GAME_SPEED A -> B` line. Owner, same day: the workflow is switched on hourly, and `GAME_SPEED` was patched to 2.26 by hand at 15:10 (backup `temp/user_settings.bak-20261217-gamespeed`).
- Verified: `measure_period` on live gRPC frames, read only, 15:14: 553.7 ms over 21 clears and 553.6 ms over 13 (2.26). `tests/test_stats_export.py` (synthetic bar: exact period, missed clears, no bar, too short, irregular; every sync branch; the real settings patch saves and applies), `test_settings_patch_api`, `test_workflow_engine`, `test_workflow_safety`.
- Not verified: the measurement inside the bot's hourly run (the workflow's own capture path).
- Follow-up (review of PR #112, CodeRabbit): if every other clear is hidden, the clear times alone give a clean doubled period, which the export ratio check misses when the export has no speed. `measure_period` now also times the bar's rise each tick (first reading at 0.15-0.35, last at 0.65-0.85; the live bar rises in ~18 ms steps) and rejects a clear period that is not 0.75-1.35x the rise period (`FILL_SHARE` 0.78, calibrated live: 554 ms clears against a 604-609 ms rise reading). Live, read only: 553.7 ms over 21-22 clears, accepted; tests: every other clear hidden is rejected, and periods of 400, 554 and 620 ms are measured within 1.5 ms.

| Local file | Change |
|---|---|
| `config/user_settings.json` | `transmute_hold.GAME_SPEED` 2.12 -> 2.26 (owner reading, measured 2.257) |
| `temp/workflow_auto.json` | `stats_export` on (owner: hourly) |

### Stats export over the emulator clipboard (gRPC)

- Problem: the in-game "Export Stats To JSON" only copies to the Android clipboard; reading it took a manual Chrome paste page on the emulator (adb reverse + textarea), so exports were rare and by hand.
- Change: `core/emu_grpc.py` `Client.get_clipboard()` / `set_clipboard()` (ClipData codec); `features/stats_export.py` (mine -> main menu -> Stats -> scroll to the button -> arm + export -> read the clipboard -> save `temp/stats_export/stats_<time>.json` and `latest.json` -> back to the mine; a sentinel written first so an old clipboard never counts); workflow step `stats_export` (validation, dashboard editor) and default workflow "Stats: export JSON" (off by default, hourly when on; run it from the dashboard); `tools/stats_export.py` (one run outside the bot during a pause, or `--summary` of a saved export). Templates `images/workflows/menu/misc/stats_tile_tpl.png`, `stats_header_tpl.png`, `export_stats_json_tpl.png` (the older unused `misc/stats_tpl.png` no longer matches the menu and is left as it was).
- Verified: live during an automator hold 2026-12-17 13:06-13:08 by hand (the same taps; gRPC `getClipboard` returned the full 11,490-byte JSON after a sentinel); `tests/test_stats_export.py` (the flow on those live frames with a fake clipboard: success, stale clipboard, no clipboard -> no taps, button never found; template and armed reads; ClipData round trip) plus `test_workflow_engine`, `test_workflow_safety`, `test_emu_grpc`, `test_stuck_guard` and `test_dashboard_editors.cjs`.
- Verified end to end: `tools/stats_export.py --device emulator-5554 --paused` on the live game during an automator hold, 2026-12-17 13:15:45-13:15:47: export read and saved (283 keys), back on the mine. The page reopened at the bottom, so it needed 0 scrolls. An earlier attempt at 13:12 was aborted before any tap because the Stargazing page was open by hand.
- Verified in the bot (runtime 1d2c058, after the 13:39 restart): a manual run of "Stats: export JSON" (`wf_run:stats_export`) at 13:43:46-48 logged `[STATS] exported ... keys=283`, wrote `temp/stats_export/latest.json` and ended on the mine (gRPC capture and input). Side effect of the existing leave-the-mine hook, not this code: "[FLOORS] leaving the mine -> drones on" turned the drones on while the workflow ran (passed to the automator to check).

### Archaeology: epic order, Flat Damage + Super Crit vs Exp/Fragment Gain (docs only)

- Owner asked which epic row to raise. `docs/ARCHAEOLOGY.md` table: row 20 to about level 15 first (each level frees one Strength point at the 110-damage breakpoint), then row 21 in pairs. Simulated, 8,000 runs per split (about 1% noise); costs x1.2 per level inferred from two in-game prices.

### Archaeology optimizer: ability cooldowns carry over between runs (docs and tools only)

- Problem: the engine starts every run with all abilities ready; the owner confirmed in game (2026-12-17) that cooldowns are not reset per run, so the simulator overrated the abilities (free opening casts, a Quake always on the first floor).
- Change: `tools/arch_optimizer.py` starts each run at a random point in each ability cooldown (default); `--abilities-ready` keeps the engine behaviour. `docs/ARCHAEOLOGY.md` table of the difference.
- Verified: 20,000-run comparisons both ways; the three abilities fall from +15% to +8% rare. Unverified: random phase is an approximation (the real phase depends on time between runs, banked seconds and running charges or Flurry time, which are not carried).

### Archaeology at level 41, stage 11: 110-damage breakpoint and new rows (docs and tools only)

- Problem: owner asked for the split at level 41 and the value of the rows unlocked at stages 10-13.
- Change: `tools/arch_optimizer.py` profile (level 41, stage 11, rows 21/22/23/25 added); section "Level 41, Stage 11" in `docs/ARCHAEOLOGY.md`. Result: 7/2/14/0/18 (111 damage, rare T1 in 4 hits); Strength Skill Buff first, then row 21.
- Verified: `check` matches the stats panel; candidates and one-level ROI at 20,000 simulated runs. Unverified in game: simulated rates; Armor Pen, Crit and Flat Damage +2 levels inferred from the panel.

## 2026-12-16

### Craft + Buy: World 2 row scan off for the long run (owner, on `runtime` only)

- Owner 2026-12-16: "Deactivate the upgrade monitoring that occurs during buy
  (not applicable to this long run)". The `read_upgrade_rows` step after each
  Buy All in `craft_and_buy` is commented out (`config/config_workflows.py`).
  It took about 8 s of page scrolling each pass and fed the Dwarf-quest row
  data (`temp/upgrade_rows.jsonl`). The before-prestige scan stays. The Exp
  Bomb gate is unaffected: Exp Gain is saved and only rises, and it is 50
  against the gate of 24.
- Temporary: kept on `runtime`, not in `main`. Restore the step to turn it
  back on.
- Verified: `test_upgrade_rows` (config test updated), `test_upgrade_targets`,
  `test_smart_craft`.

### Transmuter mark detector for every zone; per-clear mark tracker (owner)

- Problem: `features/transmute_marks.count_marks` counts saturated blue
  blobs and is calibrated for Stone only; on other zones (ice, jungle) the
  count means nothing, so marks could not be checked from frames there.
- Change: `transmute_marks.count_labels` / `label_boxes` count the Transmuter
  value labels (white glyphs with a dark drop shadow) that have the mark icon
  under them; unmarked sets score 0 and marked sets 8-16 on Stone, Jungle (flowers,
  robot heads) and Valley ice. `tools/mark_detector.py labels` scores frames;
  `track grpc SECS | video CLIP` scores the last frame before every auto-fire
  clear and notes whether the Fire button showed a press during the tick.
  `mark_state` (press-on-mark timing) is unchanged and still Stone-only.
- Verified: `tests/test_mark_detector.py` with new field crops
  (`tests/data/mark_detector`: jungle, robots, valley with the floor banner);
  live `track grpc 90` at GAME_SPEED 2.12: 150 clears, 145 marked, a tap on
  149 ticks; the 5 unmarked: 2 fresh sets after a tap, 1 darkened field,
  1 rainbow burst, 1 without a tap.
- Not verified: `track video` on a screen recording; menus with bomb icons
  beside white numbers (stats panel) score as marked, so only mine frames count.

### Transmute hold: the Transmuter pulse also beside the Veinmorpher (owner, on `runtime`)

- Owner 2026-12-16: "Set the transmute hold pulse to also fire when
  veinmorpher is primary (not just plenty)". The long / pulse / alternate
  modes now also send the Transmuter hand input while the Veinmorpher is the
  auto-fire bomb (`autofire.HOLD_SLOTS`); the hold then needs the
  Veinmorpher and the Transmuter stocked (stocks.start), not Plenty. The
  inverted mode is unchanged. The worker's slot check already follows the
  decision's slot bomb; the long-mode finger lift and the start log line now
  name it.
- Verified: new `test_policy_autofire` test; `test_transmute_hold`,
  `test_transmute_pulse`, `test_hold_*`, `test_inverted_hold`,
  `test_arbiter*`, `test_policy_chain_drones`, `test_mine_holds` all OK.
- First quick change committed straight to `runtime` and deployed at once.

### Game speed setting replaces the auto-fire period (owner)

- Problem: the auto-fire period (`TRANSMUTE_HOLD_PHASE_PERIOD_MS`) had to be
  recomputed by hand from the game speed every time the speed changed
  (contracts buff, Leprechaun skin, speed upgrades: 600 ms at 2.08x, 617 at
  2.03x, 607 at 2.06x).
- Change: new live setting `GAME_SPEED` (transmute_hold section, float
  1.0-10.0, default 2.08 = the old 600 ms default). The period both phase
  clocks plan on (transmute+pulse and the pulse) is `1250 ms / GAME_SPEED`
  (`transmute_hold.auto_fire_period_s`). `TRANSMUTE_HOLD_PHASE_PERIOD_MS` is
  retired (`config/settings_migration.RETIRED`): a saved value is dropped on
  load, so set `GAME_SPEED` after deploying.
- Verified: named tests (`test_transmute_hold`, `test_inverted_hold`,
  `test_settings_migration`, `test_settings_patch_api`, `test_hold_phase`,
  `test_registry`), including 2.12x -> 589.6 ms on both clocks.

### Branch `runtime` for the live bot (owner)

- Owner 2026-12-16: a new branch `runtime` (created from `main` at 33bebe3) is
  the live checkout's branch (`~/repos/Idle-Obelisk-Miner-Bot`, tracking
  `fork/runtime`). Quick tweaks, especially settings changes, go to `runtime`
  and are deployed at once without a PR, merge or review; significant changes
  go through a PR into `main` with CI, after which `runtime` is rebased onto
  `main` and deployed. Documented in `AGENTS.md` and `docs/AUTOPLAY.md`.
- This entry was the first commit made straight on `runtime`.

### Fuel Save Chance target: goal 13 (done)

- Owner 2026-12-16 ~13:45: "Switch fuel save chance goal to 13 (completed)".
  The step "Fuel Save Chance 15" becomes "Fuel Save Chance 13" (`level` 13);
  the row read 13/15 at 13:24, so the target completes at its next check and
  releases the prestige hold. No other active farming target remains.
- The step was renamed, so the saved arm of the old name (`_armed`,
  `_armed_page`, `_farm_floor` in `temp/targets.json`) was cleared by the
  automator before the restart (backup in `~/scratch/obs`), so no stale name
  keeps the pickaxe-only guard.
- Verified: `tests/test_upgrade_targets.py`.

### Targets: an armed target beats an excess Veinmorpher; new target Fuel Save Chance 15

- Owner 2026-12-16 ("Target beats excess"), after Triple Contract 17 waited at 16/17 on star floors: an armed target now keeps its farm floor over an excess Veinmorpher; only the star buff makes it yield. `floors.vein_yield()` is retired (always False; its callers in `floors.target_yield`, `policy.activities.target_farm` and `policy.facts` keep their plumbing). (The 11:23-11:41 wait was in fact two long star buffs, 937 s and 138 s.)
- Owner 2026-12-16: "Add another target to reach level 20 of fuel save chance", then "Make it lvl 15". New step "Fuel Save Chance 15" (page `upgrades`, row `w2_fuel_save_chance`, level 15, `costs` Infernite, `arm_floor` 72), queued behind Triple Contract 17. Row facts: World 2 "Fuel Save Chance", +0.15 %/level, cap 50, unlocks at player level 185, Infernite Bar + gold (wiki Upgrades, oldid 34919; the in-game bar icon matches). Crop from the live 11:39 scan (row_20, 1/50; frame kept as `tests/data/metrics/upgrades_w2_fuel_save_1_50.png`; 1.0 on its row, <= 0.38 against the other crops). Cost: level 2 = 291e6 Infernite + 96e9 gold; levels 2-15 about 3.1e10 Infernite (formula fitted; 2-20 would be ~1.5e11). Farm floor 67 (ore_map).
- `upgrade_rows.KNOWN_CAPS`: w2_triple_contract 20, w2_fuel_save_chance 50.
- Verified: test_veinmorph, test_policy_facts, test_policy_activities, test_policy_autofire, test_targets, test_upgrade_targets (+1), test_upgrade_rows (+1), test_challenges, test_arbiter, test_config_safety, test_workflow_engine, test_smart_craft.

### Upgrades target: the Buy tap is confirmed in game; the after-read waits out a missing row

- Live 11:20:50: "Buy tap at (760,880) on level 15" -> "Buy tapped, row gone (not confirmed)" ~1 s later; the recheck at 11:21:55 read 16/17 (Rafflenium 7.36e9 -> 2.97e9). So `UPGRADES_BUY_OFFSET` (760, row top + 48) buys one level; the confirm was a false negative: right after a buy the row is briefly not found.
- Change (`features/targets.py`): the after-read polls the whole `UPGRADES_BUY_WAIT_S` (2.5 s) for a level rise; a missing row is "not yet", not an early answer. Every unconfirmed result now saves `temp/targets/after_buy_<name>.png` (row gone, no frame, no change).
- Verified: tests/test_upgrade_targets (2 new: a briefly missing row still confirms; row gone saves the after frame), test_targets, test_config_safety, test_workflow_engine (197).

### Triple Contract Chance target 15 -> 17; the Buy tap waits for a still row and logs its result

- Owner 2026-12-16 ~10:30: "Bot eventually got to 15. Please boost the target to 17 now." Levels 6-14 were bought by hand (owner), level 15 reached 10:20:50 and the hold was released. The step is now "Triple Contract Chance 17" (`level` 17; new name, so the per-run level state starts fresh and reads 15 from the page). Levels 16 + 17 cost about 8.2e9 + 1.13e10 Rafflenium (the table x 1.27 measured this run), ~10 h on floor 65.
- Problem: two lit-button Buy taps (09:07 and 10:15) logged only the progress line, no reason: the result string was never logged, and nothing showed whether the tap missed or the 1.2 s after-read did (10:15 probably bought: Rafflenium 6.15e9 -> 3.29e9 by 10:20, level 15 cost 5.91e9). The tap came ~1 s after the scan's 600 ms swipe, so the list may still have drifted.
- Change (`features/targets.py`): before the tap the row top must repeat on a fresh frame (`UPGRADES_SETTLE_FRAMES` 3, `UPGRADES_SETTLE_PX` 3; else "row not still before Buy (no tap)"); the tap is logged (`Buy tap at (x,y) on level N`); the after-read waits `UPGRADES_BUY_WAIT_S` 2.5 s (was 1.2); "no visible change" saves `temp/targets/after_buy_<name>.png`; the progress line carries `-> <result>` for every non-buy, non-short result; a Buy without a seen rise rechecks after `RECHECK_AFTER_BUY_S` like a buy.
- Local (automator): deep `activities.target_farm` turned off again at 10:21:04 after level 15 (backup `~/scratch/obs/user_settings.bak-20261216-102104-targetfarm-off.json`); it must be on again for the level 17 target.
- Verified: tests/test_upgrade_targets (4 new: tap log + settled row, unsettled row no tap, after-frame saved, failed buy logged and rechecked soon), test_targets, test_config_safety, test_workflow_engine, test_upgrade_rows, test_policy_buy (272).

### Jungle Vein Spawn Rate 2x target removed (owner: bought; "Triple Contract only")

- Problem: with `activities.target_farm` switched on for the deep strategy (automator 08:49:23, so the target workflow runs), the unfinished "Jungle Vein Spawn Rate 2x" step sits ahead of "Triple Contract Chance 15" and would arm first (floor 65, Rafflenium + Carnivorian).
- Owner 2026-12-16: the Jungle spawn rate is bought (live 08:50:26 the target found no row: a bought Research row is gone). Change: the step is removed from `config/config_workflows.py` (its label template stays for tests/test_targets.py).
- Local (automator): strategy `deep` `activities.target_farm` override removed (preset default true), backup `~/scratch/obs/user_settings.bak-20261216-084923-targetfarm.json`.
- Verified: workflow definitions load; tests/test_targets, test_upgrade_targets, test_config_safety.

### Triple Contract Chance 15: calibrated and enabled (target_upgrade page `upgrades`)

- Problem: PR #101 shipped the step "Triple Contract Chance 15" disabled,
  waiting for the row's icon crop and a live check of the Buy control
  (`targets.UPGRADES_BUY_OFFSET`). The row unlocks at player level 175.
- Change (owner decision 2026-12-16, via the upgrade-targets coordinator):
  - `images/workflows/menu/this_prestige/upgrades/rows/w2_triple_contract.png`:
    the row's crop (`upgrade_rows.icon_crop`, row top 252) from the 02:57
    `read_upgrade_rows` scan at level 177, kept as
    `tests/data/metrics/upgrades_w2_triple_contract_2_20.png`.
  - `UPGRADES_BUY_OFFSET` stays (760, 48): on that frame the row's Buy button
    spans x ~687-820, y top+3..top+93; the comment records the frame.
  - `config/config_workflows.py`: the step is enabled (no `_disabled`); level
    15, Rafflenium, `arm_floor` 72, `min_charges` 1700. It arms once the run's
    deepest floor is >= 72 and Plenty + Transmuter >= 1700, then holds
    prestige and farms floor 65 until level 15 (~1.8e10 Rafflenium, ~9 h).
- Verified: `tests/test_upgrade_rows.py` (new: the crop names its row 2/20,
  does not match rows of four other frames, and the offset pixel is the Buy
  fill), `test_upgrade_targets` (the config test now expects the step
  enabled), `test_config_safety`, `test_workflow_engine`. Crop scores: 1.0 on
  its own row, <= 0.30 on other rows, <= 0.35 against the other W2 crops.
- Unverified: a live tap of the row's Buy (the Rafflenium cost was not met,
  so the button was dimmed and no tap was made). The row already read 2/20:
  Buy All buys it too.
- Local `config/user_settings.json` (automator, same night):

| File | Key | Old | New |
|---|---|---|---|
| `config/user_settings.json` | `stars.STAR_CHASE_FROM_FLOOR` | 60 | **72** (patched 01:16:55, live key; owner: "Set star chase from floor to" the last World 2 floor): a never-prestige progression run climbs to 72 before following stars |
| `config/user_settings.json` | `transmute_hold.TRANSMUTE_HOLD_PULSE_TIMING`, `TRANSMUTE_HOLD_PHASE_PERIOD_MS`, `TRANSMUTE_HOLD_PULSE_OFFSET_MS` | interval, -, - | **phase, 617, -40** (pulse-timing session, 00:58-01:05 trial, left on pending the owner's call; revert: `TRANSMUTE_HOLD_PULSE_TIMING=interval`) |

### Targeted upgrades: PR #101 review fixes (branch commit `d2c5e4b` + review round)

- Review round on PR #101 (owner and CodeRabbit):
  - `features/upgrades_nav.py`: `to_top(..., detailed=True)` returns
    `(ok, why)` with `why` `heading` / `thumb top` / `still view` /
    `cancelled` / `top not confirmed`; cancellation stops before a swipe.
    The legacy bool keeps its old truthy result on an unconfirmed top.
  - `features/targets.py`: a scan is complete only when it confirmed the
    list top, saw the World 2 heading and reached the list end; otherwise it
    returns `scan incomplete`, never `row not found` or a hidden-maxed
    completion. Cancellation is honored between frames, swipes and before
    the Buy tap. Unread level or bar cost and incomplete scans never arm and
    back off `check_every_s`; an armed check releases the hold. Cached
    Plenty/Transmuter counts are cleared before each arming read (both the
    Upgrades and legacy paths). Run-upgrade levels are saved in the separate
    `_upgrade_levels` map (legacy `_level:<name>` keys untouched) and cleared
    on prestige. A hidden row completes only when the wanted level reaches
    the row's known cap (`_row_cap` takes the max of the read cap, retained
    `_caps` and `upgrade_rows.KNOWN_CAPS`; an unknown cap never completes).
    `target_page()` and `_step_active()` search every loaded workflow; the
    page is saved with the armed identity (`_armed_page`) so a user-workflow
    target keeps its pickaxe-only hold after a restart. `_open_page` closes
    the page if the ready check fails.
  - `features/workflows.py`: `_step_target_upgrade` passes its cancellation
    check to `targets.tick`.
  - `config/validation.py`: page `upgrades` rejects missing/empty `level`,
    missing `row`, and `farm: false` (a run upgrade cannot be buy-only).
    Dashboard workflow editor `level` hint explains the cap rule.
  - `tests/test_upgrade_targets.py`: regression tests for incomplete scans,
    unread level/bar cost, stale charge cache, cancellation, cap rule,
    page cleanup, user-workflow lookup, validation, nested level storage
    and the 30 s post-buy recheck (controlled clock); `tests/test_targets.py`
    supplies a real arming read for the legacy wait test.
- Verified: `nice tools/run_tests.sh` for `tests.test_upgrade_targets`,
  `test_targets`, `test_workflow_engine`, `test_config_safety`,
  `test_policy_buy`, `test_upgrade_rows`, `test_smart_craft`, `test_freebies`,
  `test_challenges`, `test_veinmorph`: 479 tests OK. `node --test
  tests/test_dashboard_editors.cjs`: 10 tests OK. Simulated only; live
  crop/Buy calibration still pending (see above). Local `config/user_*.json`:
  none changed.

### Targeted upgrades: `target_upgrade` page `upgrades` (code commit `b6bb19e`)

- Problem: the owner wants **Triple Contract Chance to level 15** (not 20;
  ~1.8e10 Rafflenium Bars, ~9 h on floor 65) once a run reaches floor 72,
  before any contract is bought, and later other key World 2 run upgrades.
  Run upgrades have levels, reset on prestige, show numeric bar + gold cost
  lines, and Buy All would spend the target's bars on other rows. Design and
  cost table: [UPGRADE_TARGETS.md](UPGRADE_TARGETS.md). Owner correction
  2026-12-16: gold is not a constraint; the pickaxe-only guard protects the
  target's bars from Buy All, not gold from running out.
- Change: `config/validation.py` and the workflow editor accept page
  `upgrades` with required `row` + `level` (1..1000, any 1..cap) and optional
  `arm_floor` (1..999). `features/targets.py` adds `upgrades_tick` and
  `check_upgrades_page`: progress is the level read from the Upgrades page
  (saved `_level:<name>` in `temp/targets.json`, cleared on prestige; also
  done when the row is hidden after `level - 1`). Arms when the deepest floor
  >= `arm_floor`, charges >= `min_charges`, and a read-only page check sees
  the row; a missing library crop logs once, backs off and never arms. Reads
  the level and both cost lines; bar short farms the bar's `ore_map` floor,
  gold short stays on the farm floor, both met taps the row's own Buy once
  (never Buy All) and counts it only when a fresh frame shows the level rose
  (`RECHECK_AFTER_BUY_S` 30 s then next check). Logs `[TARGET] name: 13/15,
  Rafflenium have/need ok, gold have/need ok -> bought 14`.
  `Beliefs.target_pickaxe_only` + `targets.armed_pickaxe_only()` keep
  Craft + Buy pickaxe-only on every floor while that target is armed, and
  `target_farming` / `target_farming_w2` stay true for it. Shared list
  navigation moved into `features/upgrades_nav.py`; `upgrade_rows.py` adds
  `Library.get(name)` and `named_row_top()`. `config/config_workflows.py`
  adds a **disabled** example "Triple Contract Chance 15".
- Verified: `tools/run_tests.sh` under `nice` for `tests.test_upgrade_targets`
  (new, 23 tests: levels/done/hidden-maxed, numeric costs, buy-once + level
  confirmation, gold/bar short, arm_floor/charges, missing crop, hold/release,
  restart, prestige reset, validation/config, pickaxe-only policy, nav) plus
  `tests.test_targets`, `test_upgrade_rows`, `test_workflow_engine`,
  `test_config_safety`, `test_policy_buy`: 248 tests OK. `node --test
  tests/test_dashboard_editors.cjs`: 10 tests OK (new editor schema test).
- Unverified: live only, all tests simulated. `UPGRADES_BUY_OFFSET = (760,
  48)` is estimated from fixture frames and the row's own Buy behaviour in
  Buy 1/Max is unconfirmed; `w2_triple_contract` icon crop is not committed;
  Upgrade Bar Cost stacking and floor 72 interpretation remain open. The
  example stays disabled until the owner calibrates the crop and Buy control
  on a live frame. Local `config/user_*.json`: none changed.

### Upgrade targets: Triple Contract Chance cost and a design (docs only)

- Owner request: cost of all 20 levels of Triple Contract Chance from floor 72 with no contracts bought, and a target-farming mechanism for run upgrades (later: damage rows).
- New [UPGRADE_TARGETS.md](UPGRADE_TARGETS.md): wiki formula fitted to the 2026-12-12 in-game level 13 price and the stats exports' `bar_upgrade_cost_reduction` (0.85 without contracts, 0.8075 with Upgrade Bar Cost 1): about 8.6e10 Rafflenium Bars and 2.45e13 gold for 0 -> 20, ~43 h on floor 65. Design: `target_upgrade` page `upgrades` (level-based, per run, number costs incl. gold, arm floor, own-row buy, pickaxe-only Craft + Buy while armed).
- Not built. Unverified: the row's buy control, the row's library crop, how Upgrade Bar Cost levels stack, gold income on floor 65.

### Auto-fire: no charge saving in the value rows (owner 2026-12-16)

- Problem: owner: bomb scarcity is largely solved, so the slot is about value; "remove the charge saving". Rules that held charges back: the Veinmorpher below `stocks.excess` only inside `STAR_PREFER_ZONE` and only from a 300-charge buffer; Exp from floor 44 unless in excess (38; Happy-Bot 30 / 22); a stock below `stocks.start` counted as empty (so Exp with 50 charges never fired, and #95's fallback skipped it); the step's `resource_min` threshold in guard 7's resource fallback.
- Change: `features/policy/autofire.abundant`: the value rows (Veinmorpher rows, star park, value order, fallback, guard 7, transmute hold) see any stock with charges as available and the count-keyed rules see abundant stocks (excess 1, band 0, start 1), with `resource_min` cleared. So the Veinmorpher fires on any floor up to `STAR_MAX_FLOOR` and Exp from its excess-tier floor (`excess_from_floor`; `EXP_MIN_FLOOR` and the Exp Gain gate stay). "In excess" keeps its real meaning (a stock that would be wasted): the order's excess entries, the excess exceptions past the destruct floor and below `VEINMORPH_MIN_FLOOR`, and the activity claims (floor moves, `vein_spend`) still use the real thresholds. Target farming, Grainbow hunting (owner: leave as is) and the 3x Experience buff row keep their own stock rules, which pick between bombs rather than save charges; the transmute hold keeps `stocks.start` on both stocks before it begins (owner 2026-12-13, a firing mechanic). The Veinmorpher's reason reads "(no charge saving)" outside the star preference.
- Expected live (pets, prestige order Exp then Veinmorpher): Exp from floor 38 instead of 44; below 38 the Veinmorpher on any floor with charges, also off the star preference zone. The 300-charge start buffer is gone, so a stock that runs dry may switch on and off with single refilled charges (the 2026-12-07 churn); with current stocks (thousands) that is unlikely.
- Verified: 1227 tests in the policy, arbiter, replay, Veinmorpher, strategy, floor, hold, pulse, Exp, star, delve and prestige test files; tests that asserted the saving rules now assert the new answers. Not yet seen live.

### pulse: the Transmuter timed from the auto-fire bar, landing 60 ms before Plenty (owner)

- Problem: the live `pulse` variant (Plenty on auto-fire, the Transmuter tapped every `TRANSMUTE_HOLD_TAP_EVERY_MS`) is blind to the auto-fire cycle. The set is cleared at each Plenty landing and back ~0.48 s later (period 0.6 s), so a blind Transmuter lands on a fresh set only ~20 % of the time. Owner: land the Transmuter 60 ms *before* the auto bomb, so it marks the ores just before Plenty clears them (the transmute+pulse calibration landed the hand bomb 60 ms *after*).
- Change: new live settings `TRANSMUTE_HOLD_PULSE_TIMING` (`interval` default, unchanged behaviour; `phase`) and `TRANSMUTE_HOLD_PULSE_OFFSET_MS` (-60). With `phase`, each pulse step reads the timer bar on its own verified frame into a separate `PhaseClock` (period `TRANSMUTE_HOLD_PHASE_PERIOD_MS`, latency `TRANSMUTE_HOLD_PHASE_LATENCY_MS`, press `TRANSMUTE_HOLD_HAND_PRESS_MS`, as the transmute+pulse scheduler), plans the tap at Plenty landing + offset - latency, and taps from the worker if that is within 0.6 s of the frame (else it re-captures just before). `TAP_EVERY_MS` is rounded to whole ticks (1250: every other tick). An unreadable bar falls back to the interval tap. The wait before the tap ends on the owner's pause, the action lock or a waiting workflow. Trace events `pulse`, `pulse-skipped`, `pulse-fallback` (`OBELISK_PHASE_TRACE`); the 5-minute summary adds "N on phase -60 ms, ... late X ms avg"; status tag `pulse@phase-60:tapping`.
- Verified: `tests/test_transmute_hold.py` `PulsePhaseTest` (simulated bar: landings -50 to -55 ms against Plenty, every other tick at 1250, every tick at 600; after CodeRabbit: a late wake, the switch turned off mid-wait and the frame age at each tap); `test_transmute_hold`, `test_hold_phase`, `test_registry`, `test_settings_patch_api` pass. Live trial below.
- Live trial (2026-12-16 00:58-01:05, floor 59 ice, deploy 8067bf6 = #96 + #97, `OBELISK_PHASE_TRACE=~/scratch/obs/pulse_trace.jsonl`). Method: read-only gRPC frame grabs (~5 ms per capture, monotonic stamps, `~/scratch/pulse-trial/grab.py`), each traced pulse matched to the bar reset seen in the frames, and the last frame before each Plenty clear inspected for Transmuter marks (rainbow bomb icon + value label on every rock):
  - blind `interval` pulse (baseline, screenrecord floor 43): 3 of 19 clears marked (~16 %);
  - `phase`, offset -60, period setting 600: the predicted Plenty landing ran 14-76 ms ahead of the real reset (drifting): the true period was **617 ms** (fit over 16 resets; the floor-43 clip 616), so the Transmuter mostly landed before the set was back; no marks seen;
  - period 617, offset -60: 19 of 24 pulsed clears marked; prediction 4-25 ms ahead of the reset; marks first visible ~70-80 ms before the clear; the misses landed before a late refill;
  - period 617, offset **-40**: 24 of 24 pulsed clears marked (the bot's prediction runs ~15 ms ahead of the reset, so -40 lands ~55 ms before the clear).
  - Timing: 146 phase taps in 5 min, mean lateness +0 ms, 3 skipped (action lock); 0 tracebacks.
  - The refill on floor 59 comes 0.51-0.54 s after a clear (79-111 ms before the next Plenty at 617 ms), not the 0.48 s of floor 2: the window is ~80-110 ms wide.
- Game speed (owner): the auto-fire period is 1250 ms / game speed (2.08x = 600, 2.03x ~617 without the contracts buff, 2.06x = 607 with the Leprechaun skin level). Superseded the same day: `GAME_SPEED` replaced `TRANSMUTE_HOLD_PHASE_PERIOD_MS` (see "Game speed setting" above and AUTOPLAY.md "When the game speed changes").
- Still open: the right offset on other zones (the refill can differ), and the resource gain (not measured: floors changed too fast for `resource_rates.py`).

| File | Key | Old | New |
|---|---|---|---|
| `config/user_settings.json` | `transmute_hold.TRANSMUTE_HOLD_PULSE_TIMING` | interval | **phase** (patched 00:58:41, live key) |
| `config/user_settings.json` | `transmute_hold.TRANSMUTE_HOLD_PHASE_PERIOD_MS` | 600 | **617** (patched 01:02:25, live key; measured period) |
| `config/user_settings.json` | `transmute_hold.TRANSMUTE_HOLD_PULSE_OFFSET_MS` | -60 (default) | **-40** (patched ~01:04, live key) |
| `config/user_settings.json` | `transmute_hold.TRANSMUTE_HOLD_PHASE_PERIOD_MS`, `TRANSMUTE_HOLD_TAP_EVERY_MS` | 617, 1250 | **607, 607** (patched 02:00:46, live keys; owner: game speed 2.06x after a Leprechaun level, period = 1250 ms / speed; frames measured 606.6-607.1 ms; now every tick: 20 of 22 clears marked on floor 51) |
| `config/user_settings.json` | `transmute_hold.TRANSMUTE_HOLD_PHASE_PERIOD_MS` | 607 | **590** (patched 15:06:34, live key; owner: game speed 2.12x) |
| `config/user_settings.json` | `transmute_hold.GAME_SPEED` (new, PR #108), `TRANSMUTE_HOLD_PHASE_PERIOD_MS` | -, 590 | **2.12, removed** (GAME_SPEED patched 15:22:56 by the automator after the deploy; the retired period key is dropped on load) |

### Drone suits: immediate swaps; stars_gold wears Elixir + Starburst without Plenty

- Problem (owner 2026-12-16 ~00:15): after a switch to the deep preset Plenty
  went on auto-fire at 00:11:33, but the suits stayed Void + Elixir: the 120 s
  interval after the 00:09:50 swap and the 75 s hold put the earliest swap at
  ~00:12:48, and at 00:12:49 the 3x Experience buff moved the slot to Exp,
  where `stars_gold` had no row ("suits left as is").
- Change: owner "Remove the holds please ... I want the swap triggered and
  enacted immediately. The same with waits." `features/drone_suits.py`: the
  protocol (`settle`) and the interim (`manage_pair`) swap a changed pair in
  the same floor check; `HOLD_S`/`INTERVAL_S` and `PAIR_HOLD_S`/
  `PAIR_INTERVAL_S` are gone; only a failed visit waits (`RETRY_S` /
  `PAIR_RETRY_S` 120 s, back-off to 30 min). Owner "change all cases not with
  plenty (main or pulsed) to be elixir and starburst (changed from void)":
  `config/strategies.py` `stars_gold` = `plenty_in_use` -> Chain + Midas,
  `always` -> Elixir + Starburst; `drone_suits.PAIRS["veinmorph"]` matches.
- Verified: `tests/test_drone_suits.py`, `test_suits_pulse.py`,
  `test_policy_chain_drones.py`, `test_autoplay.py`, `test_strategy_store.py`,
  `test_arbiter_cutover.py`, `test_replay.py` pass locally (tests rewritten for
  immediate swaps and the new rows).
- Unverified: live swaps; each Plenty <-> Exp change (the 3x Experience buff)
  now costs one Drones-menu visit each way.

## 2026-12-15

### Archaeology: stage reach in the optimizer, push split for a new highest stage (docs and tools only)

- Problem: owner asked whether the tool reports which split reaches the deepest stage, since upgrade rows unlock by highest stage.
- Change: `tools/arch_optimizer.py` prints mean deepest stage, the share of runs past `MAX_FLOOR` and the deepest stage seen; `search --target floor|reach`. Profile updated (Armor Pen 24, Flat Damage +2 18, epic row 4, live 11/0/13/0/15). `docs/ARCHAEOLOGY.md`: 100-damage breakpoint at Str 11, stage unlock list from the wiki, push split 12/24/0/0/3 (94% of runs enter stage 10).
- Verified: `check` matches the stats panel; reach search over 5,405 splits (Str 6-20, Agi 0-24, Int 0), top 30 at 4,000 runs. Unverified in game: the simulated reach and rates.

### Archaeology at level 39, stage 9: build for rare plus epic (docs and tools only)

- Problem: owner asked for the best general split at level 39 now that epic fragments buy upgrades.
- Change: `tools/arch_optimizer.py` profile updated from the owner's screenshots (level 39, stage 9, rows 10/11/13/14/15/16/18/20, Axolotl rank 6 inferred from Fragment Gain 1.91x); new section "Level 39, Stage 9" in `docs/ARCHAEOLOGY.md`. Result: 14/0/17/0/8 (101 damage = common T1 in 2 hits) beats the live 3/0/14/0/22 on rare and epic.
- Verified: `check` matches the stats panel; leaders compared at 20,000 simulated runs each. Unverified in game: the simulated rates, and the Axolotl rank.

### Auto-fire never chooses "off" while a bomb can fire (owner 2026-12-15)

- Problem: owner: "there should be no situation where there is no bomb to choose"; bomb scarcity is largely solved, so the slot is about value. The table had four ways to end on "off" with charges in stock: the value rows' last row ("nothing applies: off"), the prestige/pets park order's explicit `("off", None)` entry, guard 7's Exp-floor substitute (off when the Veinmorpher row and the resource fallback did not qualify, e.g. below `resource_min`) and the Grainbow hunting row (off unless the Transmuter was in excess).
- Change: `features/policy/autofire.fallback_pick`: after every row and the strategy's order, the Veinmorpher (any charges, up to `STAR_MAX_FLOOR`), a resource bomb (any charges; not while a target banks them, not with resource bombs off, Plenty only under `DEEP_RESOURCE_BOMBS` `plenty` outside prestige runs, not past the destruct floor), Exp (any charges from `EXP_MIN_FLOOR` and behind the Exp Gain gate; the stock tiers do not apply), then a destructive bomb from the destruct floor. Used by the last value row, by guard 7 (without Exp) and by the hunting row (without destructive bombs). `PRESTIGE_BOMB_PARK` drops its `off` entry, so a park continues with the order and the fallback. Off remains only when no bomb has charges or may fire there, for the prestige workflow's forced bomb, guard 6 (paused) and the `grainbow_fire` force-off.
- Verified: `tests.test_policy_autofire`, `tests.test_arbiter`, `tests.test_strategy_store` (195 tests); tests that asserted "off" now assert the fallback, and still check the original rule where a bomb is available (Exp below its start floor loses to Plenty). Not yet seen live; the legacy shadow will log more `[ARBITER] decision differs` lines wherever legacy said off.

### Star parks: the park order's Veinmorpher fires while it has charges (auto-fire was off on parks)

- Problem: since about 12:46 the bot switched auto-fire off on every star park on floors 27-29 (log `park order off -> off`, arbiter `table=off legacy=veinmorph`). The pets strategy inherits the prestige park order (Exp, Veinmorpher, off). Exp is blocked below `EXP_MIN_FLOOR` 30, and the park order's Veinmorpher entry used the general Veinmorpher rule, which wants excess (`stocks.excess` 2000; stock was 1725) or a floor inside `STAR_PREFER_ZONE` (`cloud`, 31-36). Both failed, so the order fell through to `off`. Live `star_park_bomb` (legacy) fires the Veinmorpher on any park while it has charges; the phase 3 table had lost that.
- Change: `features/policy/autofire._park_vein_eligible`: the park order's Veinmorpher entry (no stock level) fires while it has charges, up to `STAR_MAX_FLOOR`; an unread count keeps what fires. Settings are unchanged.
- Verified: new test `test_row_6_the_park_veinmorpher_fires_below_excess_outside_the_zone` (fails before, passes after); `tests.test_policy_autofire` and `tests.test_arbiter` pass (134 tests). Not yet seen live.

### Python environment: pyproject.toml + uv.lock, `uv run` everywhere

- Problem: agents on saturn ran bare `python3` (as `AGENTS.md`'s unittest line showed) and got `No module named 'cv2'`. `python`/`python3` there resolve through mise shims to a global Python; the project packages live only in the live checkout's `.venv`, and worktrees had none. Nothing declared the environment except a Windows-oriented `requirements.txt`. Separately, `tools/run_tests.sh tests.test_star_catcher` failed to import a sibling test helper that only `discover` puts on `sys.path`, and agents ran `ssh saturn` while already on saturn.
- Change: `pyproject.toml` (application, `package = false`, Python >= 3.10; `pystray`/`pywin32` Windows only, `grpcio` on macOS/Linux) and `uv.lock`, pinned to exactly the 19 packages of saturn's live `.venv` (`uv sync --dry-run` against it: "Would make no changes"). `tools/run_tests.sh` runs `uv run --frozen python` (`PYTHON` still overrides) and puts `tests/` on `sys.path`. `AGENTS.md`: `uv run python`, the dependency rule, and saturn's double role. `requirements.txt` and the Windows `.bat` installers are unchanged.
- Verified on saturn: in a fresh worktree `uv run` built its `.venv` from the lock in ~7 s (cv2 5.1.0, flask, grpc import); `tools/run_tests.sh tests.test_star_catcher tests.test_star_sand` OK through uv and with `PYTHON=` the live venv.
- Note: `uv run` in the live checkout syncs the bot's `.venv`; with this lock it changes nothing.

### Stars over Cloud-zone sand: second detector pass on the star body colour (owner report 2026-12-15, floor 36)

- Problem: on floor 36 the stream missed stars or tapped them late. In a 150 s recording of the live stream frames (16:04:44-16:07:12, parked on 36), 4 of 13 stars were never tapped and 4 more were tapped 1.3-4 s after they appeared. Cause: the Cloud zone's drifting sand (hue 12-20, sat 120-160) lies inside `catcher.STAR`'s colour band and covers ~40 % of the field. Stars touching it merge into blobs over the area cap or lose their velocity fit, and two close stars chain into one blob.
- Change: `features/catcher.py` adds `STAR_CORE` (STAR with hue 24-34, the star body colour, which the sand never reaches; area 300-9000, target area 1200), `core_colour()` (derives its mask from STAR's without a second HSV conversion) and `star_targets()` (STAR's targets plus STAR_CORE's targets that are more than `DEDUP_PX` from one). `features/star_stream.py` and `catcher.observe` (burst worker, workflow catch) use `star_targets` for STAR. Cost: ~4.7 ms more per frame set (7.0 -> 11.7 ms on saturn), against a 430 ms period.
- Verified: replay of the 150 s recording through `Stream`: all 13 stars found at their first or second visible frame (was 9, 4 of them late). `tools/eval_catcher.py`-style union on `tests/data/stars`: 43/43, 0 false hits (STAR_CORE alone: 39/43). New `tests/test_star_sand.py` with 6 floor-36 sets in `tests/data/stars_sand` (STAR alone misses at least 3 of the 6 labelled stars; the union finds all, 0 false hits). All `test_*star*.py` files green on saturn (174 tests); `test_star_catcher.py`'s observe test now stubs `star_targets`.
- Unverified: live; the other Cloud floors 31-35. Two stars ~110 px apart still merge in one set (`sand_026`, optional), and the stream finds them a set earlier or later. The two taps at (332, 585) hit rainbow-shower sprites, not a star; they come from the STAR pass and are unchanged.

### Floor tracking: banners over menus are read, the star stream keeps capturing in menus; floor profiles 1-72 shipped (owner 2026-12-15)

- Owner: "Consolidate the learned capture frames in with the others ... Build the alternate capture location for non mine locations. It appears the same in events as well."
- Problem: (1) floors 45-72 had profiles only in saturn's untracked `temp/` (learned samples and `temp/floor_new/`); a fresh install looked only at floors 1-44. (2) `detect_floor` looked for the floor-change banner only at the mine position. Over the main menu, the Event screen and other menu pages (Upgrades, Construct) the game draws the same banner top-left (for about a second, as on the mine), so every floor change seen during a menu visit was lost (the "behind" outcome in the floor audit; no banner of floors 55-60 was ever collected).
- Change: `features/detect_floor.py`: `BANNER_SITES` searches the mine position and then `BANNER_MENU_ROI` (25, 180, 245, 270); the opacity check, the digit crop, the banner parts and the saved crop follow the matched word in x and y (`_banner_shift`) instead of a fixed y. `tools/build_floor_profiles.py --crops DIR` adds learned sample crops. `images/floors/profiles.npz` rebuilt from the 2026-12-03 sweep, saturn's `temp/floor_new/` and `temp/floor_samples/` (floors 1-72, 644 samples); `banners.npz` covers 1-72 except 55-60.
- Verified: in game on saturn (bot paused ~6 min, automator told): floor 1 with floor Auto on, main menu open: 25 frames read floors 3 -> 9, later 43; Event screen: 2 -> 8; box fill identical to the mine banner. Fixtures `menu_banner_floor_3/43.png`, `event_banner_floor_4.png`; `tests/test_detect_floor.py` (`MenuBannerTests`, menu `banner_diff`, 72 shipped floors) and the new `tests/test_build_floor_profiles.py`, plus the 12 test files that use `detect_floor` (602 tests). A sweep over every 900x1600 fixture finds the new banner only on the three captured frames and three older menu fixtures (Upgrades 24 and 34, Construct 17, all correct); Floor Select panels stay negative. Profile `--check`: 25 of 452 confident pair decisions wrong (15 of 167 without the learned samples).
- Star stream off the mine (owner 2026-12-15: "Have the star catcher continue capturing frames even while menus are open. It should simply not run star detection code during that period."): `features/star_stream.py` `step()` keeps the 0.43 s frame period off the mine (it waited `STAR_CATCHER_INTERVAL_S`, 2 s, so a 1 s banner was usually missed), and the tap check (`_audit_check`, blob detection) runs on mine frames only; a pending check waits for the next mine frame or expires after 3 s. Star tracking was already skipped off the mine. The frames still go to `detect_floor.offer_frame` and, at the Stars cadence, to the watchers. Live capture is gRPC (~7 ms), so the extra menu frames do not compete with workflow captures. Test: `test_off_the_mine_frames_keep_the_period_and_skip_star_code` (`tests/test_star_stream.py`; it restores the module's shared frame state, which the transmute-hold tests read).
- Banner timing (2026-12-15, 230 read-only frames at 0.19 s during a live climb): a banner is readable for about 1.0 s (6 frames; one more fading frame is refused by the opacity check), on the mine and over the Event screen; during a fast climb the next floor's banner replaces it after 0.6-0.7 s. The star stream (mine only, ~0.43 s) checks every frame it captures, so each banner lands on about 2 frames. The worker checks only the newest cached frame of any slot every 0.5 s (frames stay readable up to 3 s), so a menu banner is read only if a workflow happens to capture inside its 1 s window and no newer frame replaces it before the poll. Over the 4 live logs (2026-12-15 ~00:00-15:40) banner reads followed 1564 one-floor steps and 155 jumps that skipped 414 floors, about 81 % of the floors passed.
- Unverified: live reads after deploy (watch `[FLOOR] floor N (banner ...)` lines while workflows are in menus, and the `behind` count in `tools/audit_floor_tracking.py`); the Contracts page and the Floor Select panel were not captured. On saturn the learned profiles now duplicate shipped samples; harmless (each floor uses its closest sample).

### Items: chest/relic page checks search their own areas, not the whole frame (owner 2026-12-15)

- Problem: an audit of every template match showed only `features/items.py` still searched whole 900x1600 frames (~10 ms per match instead of ~1.5 ms): the Chests/Relics "page ready" polls in `_open_tile` (every 0.25 s up to 2.5 s), the relic "Tap anywhere to close" polls (up to 4 s and 2 s) and two checks in `_close_menu_if_open`. Every other `find_template`/`matchTemplate` site and every live workflow template step already passes an ROI.
- Change: `_CHESTS_READY_ROI (85, 70, 380, 200)`, `_RELICS_READY_ROI (0, 230, 190, 370)` (fixed headers, ~50 px margin) and `_RELICS_TAP_TO_CLOSE_ROI (240, 150, 660, 1550)` (a centred column, because the line's height follows the loot list); `_open_tile` looks the page's area up in `_PAGE_READY_ROI`. No behaviour change intended.
- Verified: `tests/test_items.py` (26 tests, on saturn) with the new `test_page_checks_search_their_area_only`: each template is found inside its area on its fixture page and not on the other page.
- Unverified: live (`ITEMS_ENABLED` is off on saturn; the Chaos Totem path does not reach these checks); whether a very long relic loot list pushes the close line outside y 150-1550.

### Star taps interleave with workflows; the tap check ignores catch debris (owner 2026-12-15)

- Problem (saturn bot.log 10:09-14:42): the tap check said "a star is STILL there" for 282 of 728 taps. The saved frames showed catches: the star bursts into yellow particles, these pass the STAR colour mask, and the counter beside the star ticked. Only 19 retaps were sent, and the stream judged 634 tracks caught and 6 missed. The real losses were 31 of 686 stars never tapped. Their taps were all skipped ("other input") because workflows (buff_totem, craft/buy, floor_manager) had touched the screen within 0.6 s before the oldest of the three frames. Some of those stars stayed on screen 3.5 s.
- Change: `features/star_stream.py`. (1) Star stream taps are skipped only when another input went out from `TAP_SETTLE_S` (0.1 s, covering gRPC's ~63 ms touch-to-pixel) before the triggering frame's capture onwards. Otherwise they interleave with workflow touches on the input gate, and the triggering frame must still show the mine. The burst worker's `STAR_CATCHER_SETTLE_S` is unchanged. (2) The tap check counts only star-sized blobs (area >= 2800 px, core >= 1000 px). It looks within 50 px of where the tapped star would be by then (its frame position plus its velocity), not 80 px around the tap point. The log line now gives the expected point and the velocity.
- Verified: `tests/test_star_stream.py`: the new tests cover workflow input before the frame (tapped), input after it (skipped), debris (gone), the star further along its path (still there) and another star beside the tap (gone). The neighbouring star test files are green. Offline over the 728 saved check frames, the size and core filter alone leaves 10 of the 282 (velocity was not logged, so the path check could not be replayed). Of those 10, about 2 are real survivors; the rest are debris, rock swaps or another star.
- Unverified: live behaviour; whether an interleaved tap ever lands on a menu that a workflow opened just before the frame.

### Plenty on auto-fire on World 2 until the Exp Gain levels are bought (owner 2026-12-15)

- Owner: "Switch plenty back to being on for W2 until after the exp levels are purchased."
- Problem: the phase 3 bomb table dropped `floors.econ_override`'s "Plenty while the Exp Bomb is held on World 2" (2026-12-09, which also never outranked the Veinmorpher). With the Exp Gain gate closed the `pets` order fell to the Veinmorpher (`veins_unlocked_to` 66 covers World 2), and Plenty fired only in excess: at most 1 sampled minute on World 2 in 31 of 40 Buy All runs. World 2 buying is bar-limited, and runs with Plenty on World 2 bought 20-35 more levels from minute 16 on (DEVELOPMENT_NOTES "World 2 row caps and hidden maxed rows").
- Change: `features/policy/autofire.py` row 5b `_exp_gain_plenty_row`, ahead of the vein-spend, Veinmorpher and star-park rows (after the Deep Delve claim): a prestiging strategy with `bombs.exp.after_exp_gain` > 0 (`pets`, `prestige`), an exactly read World 2 floor (43+), the Exp gate closed (`exp_gain_level` below it or unread, not released) and Plenty eligible as an available resource bomb (resource bombs on, no target saving, below the destruct floor) -> Plenty. The gate opening (Exp Gain 24, or the give-up release) returns the slot to the order. Unchanged: the 3x Experience buff fires Exp, the prestige's forced bomb, target farming, Grainbow hunting, Happy-Bot (no gate), the transmute hold (live `pulse`: Plenty in the slot, the Transmuter pulsed). The legacy reverse shadow keeps its old rule, so `[ARBITER]` may log differences on those floors.
- Verified: `tests/test_policy_autofire.py` `ExpGainPlentyRowTest` (fails without the row), plus the arbiter, cutover, replay, hold, veinmorph, challenges and autoplay test files.
- Unverified live: the first runs after deploy; compare with `tools/w2_upgrade_report.py --since <deploy> --floors` and the `autofire_bomb` minutes.

### World 2 upgrades per run time; hidden maxed rows count their cap (owner 2026-12-15)

- Problem: the World 2 levels per run (Dwarf quest data) had no per-run-time view, and `upgrade_rows.maxed_rows` credited a row 0 when one Buy All pass took it from 0 to its cap: the game hides a maxed row and the cap is only read from level 1 (Pickaxe Super Crit, Golden Vein Chance, Pickaxe Ultra Crit). The stored `w2_total` undercounted finished runs by about 40 % (median 87 vs 142). The cap reader also reads 18 as 10.
- Change: `features/upgrade_rows.py` `KNOWN_CAPS` (caps seen in the log) and `maxed_level`: a hidden row counts the highest of its read cap, known cap and last level, but only when that cap is within `MAX_MAXED_JUMP` (20) of its last level (else a missed read). New `tools/w2_upgrade_report.py`: per run the W2 total at run-time marks (5-60 min), first W2 buy, final, W2/h, the live run up to now; across runs median/mean/min/max per mark; `--rows` per row the final level and the median minute and floor of its first level and of its cap; `--floors` the levels bought per floor (and in the prestige Buy All); `--since/--until` keep whole runs inside a setting window. It rebuilds totals from the rows, so records from before the fix count correctly.
- Verified: `tests/test_upgrade_rows.py`, new `tests/test_w2_upgrade_report.py`, `tests/test_smart_craft.py`; the tool run on saturn's live log (findings in DEVELOPMENT_NOTES "World 2 row caps and hidden maxed rows").
- Unverified: the 13-caps are inferred from "never above 12" and consistent cap reads, not from a frame; the live `w2_total` changes only after a deploy.

### Log why a running star buff is not parked (owner 2026-12-15)

Problem: the owner saw star buffs run for minutes with the floor claim staying `climb`; the log did not say why `star_park` never claimed.
Change: `workflows._log_buff_no_park` logs one line per 60 s while a star buff runs and the claim is not `star_park`/`star_follow`: known star floors, age of the sign read, deepest floor, `STAR_MAX_FLOOR`, signs due, star following. Logging only; no behaviour change.
Verified: `tests/test_buff_no_park_log.py`, test_autoplay, test_star_parity, test_policy_activities.
Unverified: the cause itself; read the line at the next buff.

### Star taps are audited: landing time, screenshots, still there? (owner 2026-12-15)

- Problem: repeated taps on one spot within seconds could not be told apart as misses, a false detection or a late tap; the log only said a tap was sent.
- Change: `features/star_stream.py` logs each live tap with the time it was sent and returned, counted from the triggering frame (`[CATCH] tap tapped at (x, y) ... sent +0.xxxs, returned +0.xxxs after the frame`), including skipped and failed taps. The first frame at least 0.15 s after the tap returned is checked for a star blob within 80 px of the tapped point (`STILL there` or `star gone`), and the marked trigger and check frames are saved as `temp/catch_debug/tap_<stamp>_0/1.png` (the newest 2000 files are kept, owner 2026-12-15; other debug sets keep 240). The audit never raises into the stream.
- Verified: `tests/test_star_stream.py` (`TapAuditTest`), star test files green.
- Unverified: live behaviour after deploy; a star that moves more than 80 px between frames reads as gone.

### event_collect: snowflake taps follow the default press

- Owner request: "Make it follow the default timing and remove the redundant variable."
  `FLAKE_TAP_MS` (a fixed 40 ms from 2026-12-06, when the default was about the same) is gone;
  `_tap_flakes` taps with the default press (`TAP_HOLD_MS`, 30 ms live, 40 repo default), so
  it follows the setting like every other tap. The owner believes snowflake taps are off in
  practice (the game's auto capture was bought).
- Verified: `test_autoplay` (the flake-tap test now expects no `hold_ms`).

### Pets chase stars while a star buff runs (owner 2026-12-15)

- Problem: in pets/happybot the star panel was read only after the climb floor, and a `vein_spend`/`target_farm` claim skipped it, so no star floor was ever known during a buff ("star floor 0", "zodiac box not seen", 0 min parked in every run).
- Change: `workflows._star_following_now` also follows stars while `floors.star_buff_active()`, and `_star_signs_due` lets a `vein_spend`/`target_farm` claim read the signs then. The existing `star_park` claim (buff park, floor 19+, above those two in the activity order) does the rest.
- Verified: tests/test_star_parity.py. Unverified in the live game.

### Upgrades: the two cost lines of every row are read and logged

- Request (owner via the automator, 2026-12-15 04:25: "Log the resource and
  bar costs please"). Question it serves: do World 2 upgrade purchases stop
  on gold or on resources. Runs end with 0.6-5e12 gold unspent while rows sit
  at 30/47 and the like, so the level alone does not show which cost was short.
- `core/digit_reader.py`: new cost font and `read_cost_text(img, roi)`. The
  Upgrades cost lines ("3.04e6/101e3", "1.33e9/350e6") are the hud/xp shapes
  drawn 16-19 px tall and 8-10 px wide, with the xp "e" (11-14 px), "/"
  (21-24) and a 1-2 px point; the hud path could not read them: ink >= 170
  missed every unaffordable (dimmed, peak ~128) bar line, there were no
  "."/"e" templates, and the crisp 19 x 8 templates read the "8" as a "0"
  (9 of 609 glyphs in the six Upgrades fixtures, all "8": "11.8e12",
  "840e9", "6.18e6"). The cost font normalises each box to its own peak
  (dimmed and white lines read alike), splits glyphs at 0.4 of that, picks the
  candidates by height (digits 15-20, "e" 6-14, "/" 21+; the point by size)
  and compares every glyph on one 20 x 10 grid with +-1 cell of slack, score
  >= 0.85. Templates: `images/digits/cost/<char>_<height>.png`, 48 files, the
  mean of the game's own instances per (character, height), regenerated by
  `tools/cut_cost_glyphs.py`; the smallest correct score seen was 0.893.
- `features/upgrade_rows.py`: `cost_roi`, `cost_at` ({"bar_have",
  "bar_need", "gold_need"}, each a float from "have/need" or None, never 0),
  `shortfall(costs, gold)`, and `read_frame(..., costs=...)` which fills the
  dict per row, keeping an earlier value when a later frame fails to read one.
  `record(..., costs=...)` writes the new `costs` key; a record from before
  has none and still reads. A maxed row is hidden by the game and so carries
  no cost. Read-only (no taps, swipes or waits added).
- `features/workflows.py` `_step_read_upgrade_rows`: passes `costs` through and
  names the shortfall in the `[UPGRADES]` line, e.g. "...; next level short of
  w2_bomb_damage (bars+gold), w2_bomb_ultra_crit (bars)" (gold compared
  against the record's gold; a side that did not read is not judged).
- Review fix (CodeRabbit, 2026-12-15): the record's `gold` was
  `metrics.latest("gold", 600 s)`, written by the level scan and so possibly
  from before the Buy All that the scan follows; the step now reads the HUD
  gold off the scan frames themselves (`read_gold`, which reads every Upgrades
  fixture, the dimmed one too) and falls back to the metric only when no
  frame's HUD reads. The stored gold and the cost lines come from the same
  screen.
- Verified: `tests/test_upgrade_rows.py` (59 OK after merging fork/main 3319a58;
  new CostTest: the exact bar and
  gold lines of all six fixtures, 56/56 lines, including the World 2 frames,
  the dimmed level-132 frame and the e-notation values; costs as amounts;
  unreadable and garbled boxes are None; `record` costs and an older record
  still reading; shortfall verdicts; the step's log line and record).
  Out-of-sample: templates built from three frames read the other three
  exactly (24/24 lines, 227/227 glyphs, lowest score 0.893), recorded in the
  tool's docstring. Full Python suite and CI on the PR head. Not verified in
  the live game (read-only change; the fixtures are the only cost frames).
### Exp Bomb: gated on Exp Gain by its own level, Buy All left ungated

- Owner 2026-12-15 ~04:25: "Switch the exp bomb use back to being limited to when the exp buff had
  been purchased. This is to ensure a resource bomb is used and facilitates more upgrade purchases."
  The one key `EXP_GAIN_TARGET` gated both the Exp Bomb and buying (pickaxe + Exp Gain only until
  the target), so 0 (always Buy All, 2026-12-14) had opened the bomb as well. Asked, the owner chose
  "Full gate now, then bomb-only": `EXP_GAIN_TARGET` 24 was patched live at 04:28:09 as a stopgap.
- Change: the Exp Bomb's gate compares this run's Exp Gain level with the strategy's
  `bombs.exp.after_exp_gain` (24 in `pets`/`prestige`, 0 in Happy-Bot: no gate), not with
  `EXP_GAIN_TARGET`, which now gates buying only. `econ.exp_gain_at_least(level)`;
  `policy/autofire._exp_gate` reads `exp_gain_level`/`exp_gain_released` from the beliefs (the
  old flag only when they are missing); `floors.exp_gate_open` (legacy table) names the same level.
- The level comes from the Upgrades scan (`w2_exp_gain`, every Craft + Buy pass): with Buy All the
  `exp_gain` step does not run. Unread (World 1) means the bomb waits, as under the old gate.
- After deploy: `EXP_GAIN_TARGET` back to 0 so Buy All runs every pass again.
- Review (Sonnet, PASS at 8236440) P3s fixed: a complete scan without the Exp Gain row counts as a
  miss (`EXP_GAIN_GIVE_UP` such scans release the gate instead of holding the bomb all run); a
  run's Exp Gain level only rises (a low misread cannot close the gate again); the scan logs
  `[UPGRADES] Exp Bomb gate: Exp Gain N/24 -> open|held`.
- Tests: `test_econ` (own level vs buying target), `test_policy_autofire.ExpGateLevelTests`,
  `test_autoplay` (pets gate names 24), `test_upgrade_rows` (the scan feeds the level); the
  gate and feed tests fail without the change.
- Unverified live: the first run with the bomb waiting while Buy All runs.
### gRPC: fork() no longer breaks adb calls or hangs gRPC calls; input follows capture to adb; hang diagnostics

- Incident (automator, 2026-12-15): from 01:18 adb calls failed with gRPC's own fatal log in their
  stderr (`FD from fork parent still in poll list`, `Check failed:
  wakeup_fd_->ConsumeWakeup().ok()`); capture gave up gRPC, input stayed on it. At 04:11:01 the
  workflows thread stopped after the event button tap and held the action lock for 9 minutes; the
  owner saw the bot as stopped; restart 04:20. No stack was available.
- Cause: grpcio 1.86 runs gRPC's fork handlers on every fork() by default. Reproduced on saturn with
  a live channel and forked `true`: 592 of 600 children broken, 0 calls completed in 68 s in the
  parent (1 s deadlines); with `GRPC_ENABLE_FORK_SUPPORT=false` 0 of 600 and normal calls.
- Change: `core/emu_grpc._import_grpc` sets `GRPC_ENABLE_FORK_SUPPORT=false` (unless set) before
  grpc's first import. `emu_grpc.disable()`: when capture gives up gRPC (`core/screen_cache`), input
  moves to adb at its next touch. `core/hang_watch` (started by main.py and tray_runner.py):
  faulthandler dumps to `logs/stacks.log` on SIGUSR1 and on a fatal error, and a watch that logs an
  action-lock hold over 5 minutes with the holder's stack (`ActionLock.holder()`); it reports, it
  does not cancel.
- Verified: tests/test_emu_grpc_fork.py (150 forks under a live channel, 0 broken; with the switch
  forced on 149 of 150 broken and 0 calls in 65 s), test_emu_grpc.py, test_tapper.py,
  test_screen_cache.py, test_hang_watch.py. Not verified live yet: a night without the fork errors.

### Bomb-Rotation: Basic and Mega back in (above BOMB_EXCESS)

- Owner request: "In the bomb rotation workflow turn back on auto fire for
  basic bombs and mega bombs." `bomb_rotation_fire`: the Basic and Mega Fire
  All steps now run when their count is above BOMB_EXCESS (`bomb_count_gt`
  value "excess", as Chain since 2026-12-06 and Infinity since 2026-12-11),
  no longer only with BOMB_EXCESS_CLEAR on. Fire All spends every charge.
  BOMB_EXCESS_CLEAR stays for custom workflows and no-value `bomb_count_gt`
  conditions; the built-in rotation no longer depends on it.
- Updated descriptions, registry hints and docs (AUTOPLAY, DECISION_INVENTORY).
- Verified: new test
  `test_basic_and_mega_fire_above_excess_without_the_clear_switch`;
  test_autoplay, test_registry, test_workflow_engine, test_config_safety
  pass. Live: next rotation run.

## 2026-12-14

### CI: `test_incident_endpoint` waits on the bundle writer, not on a clock

- PR #76 (one commit). Problem: on Windows 3.14 (run 49296419703, head
  ac4dccc, a comment-only change) `test_incident_endpoint` failed with
  `AssertionError: 0 != 1`. `POST /api/incident` writes its bundle on a daemon
  thread (`core/flight_recorder._write_bundle`), and the test polled the
  filesystem for at most 5 s before asserting the bundle was there. A loaded
  runner starved the writer past that budget: the same content passed on 3.10
  and 3.13 in the same run, the push run of the same commit passed on all
  three, and the rerun of the failed job passed (4m39s). Not a defect in the
  endpoint or the writer, only a test that awaited a clock instead of the work.
- `core/flight_recorder.wait_for_bundle(timeout=30.0)`: joins the newest bundle
  writer and returns False when it is still running after the timeout.
  `dump_incident` keeps its asynchronous contract (the dashboard endpoint
  returns at once and the bundle directory appears atomically through
  `os.replace` of a `.part` directory); the helper is for callers that must
  see the files - tests, scripts.
- `tests/test_replay.py`: `test_incident_endpoint` joins the writer instead of
  polling, and the new `test_wait_for_bundle_joins_the_writer` covers both
  sides with a gated writer (the directory does not exist and
  `wait_for_bundle(0)` is False while it is still writing, then
  `wait_for_bundle(10)` is True). No runtime behaviour changes: nothing in the
  bot calls the helper.
- Verified: `tests.test_replay` on macOS 3.14.7 (the local venv) and the full
  Python suite, plus CI on the PR head. The gated-writer test fails without
  the `wait_for_bundle` call (`AttributeError`) and the endpoint test fails
  when the writer is patched to raise, so the assertion is still real.
- Review fixes (CodeRabbit): the thread is published only after `start()`, so a
  concurrent `wait_for_bundle` never joins an unstarted thread (that raised
  `RuntimeError`); the gated writer in the test has no timeout and a `finally`
  releases it, so a paused test thread can no longer see the directory early and
  a failed assertion cannot leave the writer blocked.

### Contracts page-open settle: the Auto Complete label is the marker

- Branch `fix/contracts-page-marker` off `462f289` (PR #72 merged). Owner report
  from the automator, live on 462f289 since 23:40:47: 17 settles met their
  condition after 0.13 s on average (max 0.14 s) and no failures, but the
  Contracts page-open settle never matched - `[WF] settle: ...complete_tpl...
  not seen within 1.0s` in both runs (23:51:20, 00:02:08). `complete_tpl` is the
  optional Complete button, drawn only while a contract is ready to complete,
  so it cannot mark the page; the cost was only the old 1.0 s wait.
- New marker `menu/this_prestige/contracts/auto_complete_tpl` (a crop of the
  Auto Complete label box, 226x40 at x 54-280, y 166-206, from
  `tests/data/contracts/contracts_w2_lit.png`), roi `[40, 150, 330, 235]`, the
  same 0.9 threshold; `settle_timeout_s` stays 1.0. The label is drawn on every
  visit; the checkbox state below it is outside the crop.
- Measured on the 9 Contracts page fixtures (7 in `tests/data/contracts/`, plus
  `metrics/contracts_exp_gain_6_6.png` and
  `pins/contracts_page_pins_craft_upgrades_drones.png`): score 1.000 on all 9 at
  the configured roi. A whole-frame scan of all 918 fixtures at 0.9 matches
  only those 9 - no other page. `complete_tpl` scored 0.62-0.90 and matched
  none. Row and heading templates were rejected: `exp_gain_tpl` matches 1 of 7,
  `base_game_speed_tpl` 3 of 7 (they depend on the list scroll), and the bottom
  Buy 1 / Buy Max buttons have four different selected/greyed appearances
  (`buy_1_tpl` 1.000 on 2 of 7, 0.956 on the rest).
- Tests: `test_workflow_engine.BuiltInSettleTests.PAGE_FIXTURES` plus
  `test_page_marker_matches_every_frame_of_its_page` (every configured marker
  against every captured frame of its own page: Contracts 9, Sell 6, Upgrades
  10; the Craft page has no fixture and stays existence-only) and
  `test_page_markers_do_not_match_other_pages`. The first fails for the old
  `complete_tpl` marker on all 9 Contracts frames.
- Confirmed live after the deploy (merged as 2b9db08, first run 00:45:48):
  `[WF] settle: template_visible('menu/this_prestige/contracts/auto_complete_tpl'
  thr=0.9) after 0.12s` at 00:45:48 and again at 00:56:31, where the same visit
  scored `complete_tpl` 0.20-0.22 (nothing to complete). The marker matches, so
  those visits continued after 0.12 s instead of spending the whole 1.0 s;
  `settle_timeout_s` is unchanged and still applies when the marker is not seen.

### Workflow timing: read-only `settle` waits and polled feature waits

- Commits 74c621a, 222e520 (the second drops the step-level poll conversions
  listed below) and the review fixes on the same branch, PR #72, merged with
  #71 and #73. Developed in the worktree `~/repos/obelisk-settle` (the live
  checkout was restored clean so the automator could deploy #69/#70).
- Problem: the workflow audit (owner request after the event-collect delay went
  from 8 s to 3 s) found that most workflow time was fixed sleeps after
  navigation taps: 0.4-1.5 s `sleep_after` in the definitions and hard-coded
  `sleep(0.4-1.6)` in `features/`. Median run times in saturn's `bot.log`
  (3 812 `[WF]` lines, sampled 2026-12-14): `prestige` 61 s, `contracts_buy`
  32.5 s, `craft_and_buy` 28 s, `event_collect` 8 s, `bomb_gem_chain` 6 s; a
  fresh frame costs 6-40 ms over gRPC. Full numbers and the table of replaced
  waits: [WORKFLOW_TIMING_AUDIT.md](WORKFLOW_TIMING_AUDIT.md).
- `core/poll.py` (new): `poll_frames(screen, predicate, timeout_s, step_s=0.1,
  sleep, now) -> (last_frame, matched)`. Fresh frames, a failed capture skipped
  (never an older frame), the poll count and the wall clock bounded so a
  timeout costs at most the old fixed sleep plus one capture. Read only: no
  tap, no failure path.
- Workflow `settle` (engine, schema, editor): `tap_roi`, `tap_xy`, `swipe`,
  `click_template` and `click_rotating` take `settle` (one condition) and
  `settle_timeout_s` (default 1.0). After the step's taps the engine polls the
  condition and continues either way - it never re-taps and never fails, unlike
  `expect`. Validation rejects `"changed"` and `use_prev_screenshot` inside a
  settle. The WebUI editor has Settle (JSON condition) and Settle Timeout
  fields on the five step types; blanks stay out of the saved step.
- Built-in definitions: `_close_menu(note, timeout_s)` replaces all 17
  close-the-X steps (continue as soon as the shared X is gone; the old sleep
  0.3-0.8 s is the timeout); `_open_page`, the Sell tile and the Contracts
  tiles poll for the shared X appearing (old 1.0-1.2 s); `_menu_open` dropped
  its trailing 0.4 s (its `expect` already proves the tile is visible).
  `BuiltInSettleTests` pins an explicit timeout and no `sleep_after` on every
  built-in settle.
- Feature waits now polled instead of slept: bomb panel open (1.0 s), bomb slot
  confirmation (3 x 0.8 s), auto-fire off/on confirms (0.8/0.7/0.6 s), panel
  close (0.4 s), Floor Select open/close (1.2/0.8/0.6 s), floor Auto toggle
  (0.8 s, `floor_auto` and the floor actuator), targets page open/close and the
  purchase confirmation (0.9-1.5 s), `ui_nav.back_to_mine` page change (0.8 s)
  and bomb-slot verification (0.4 s). Each keeps its old duration as the
  timeout, so the worst case is unchanged and the usual case is one or two
  frames.
- Dropped before merge: the same treatment for the `buy_rows`, `exp_gain`,
  `sell_surplus` and `_upgrades_to_top` settles (0.8-1.2 s). Their tests pin
  the exact frame sequence the helpers read, the polls consumed frames those
  tests do not provide, and the "rows stopped moving" signal for a scrolling
  list was not reliable enough to re-tap a purchase or a swipe on it. Those
  waits stay fixed. See [WORKFLOW_TIMING_AUDIT.md](WORKFLOW_TIMING_AUDIT.md)
  "What is still a fixed wait".
- Review fixes (independent Sonnet review of 8a1973b, PASS with five P3s):
  `core/poll.py` ends on a deadline and shortens its last sleep, so a wait is
  never shorter than the old sleep either (the floored poll count ended 0.6 s
  after 0.5 s, P3-a); `close_floor_select` keeps the Floor Select title gone as
  the done condition, so a frame without the mine HUD can no longer cause a
  second close tap on a closed panel (P3-b); `targets.check_page` ends its
  purchase poll only on a positive read, so an unreadable frame keeps it waiting
  to the old 1.0 s (P3-c); the auto-fire slot poll keeps the pre-loop frame for
  the veinmorph debug write (P3-d). New tests, each verified to fail without its
  fix: `test_poll.PollFramesTests.test_the_wait_is_never_shorter_than_the_old_sleep`,
  `test_econ.CloseFloorSelectTest` (three cases: HUD absent, HUD present, panel
  still open) and
  `test_targets.TargetPageTest.test_unreadable_frame_does_not_end_the_purchase_poll`
  (P3-e).
- Second review round (CodeRabbit's 10 open threads on the same PR, 2026-12-14):
  the page-open steps settle on the destination page's own marker
  (`PAGE_MARKERS`, Major: the shared X is on the source page as well);
  `targets.move_to` waits for the *requested* world tab as well as for floor
  buttons (Major: the old tab's buttons were read as the new world's);
  `targets.check_page` counts a vanished row only when a later fresh frame
  still cannot see it (a transient unreadable frame was a purchase);
  `ui_nav.back_to_mine` keeps polling through an "unknown" transition frame and
  takes its next tap from a fresh frame, never from one the poll captured before
  it ended; `_settle_wait` and `_verify_bomb_selected` end on a deadline as well
  as on their poll count (a slow capture stretched the wait), a 0 s settle never
  waits, and a settle whose capture failed is not met (`not(...)` used to turn a
  failed capture into a pass); `core.poll.poll_frames` takes an optional
  `cancelled`, passed from the workflow floor_auto step, so a cancelled run stops
  within one poll instead of at the timeout. The poll-count truncation thread was
  already fixed in 8a1973b (deadline plus `ceil`). Each fix has a test that fails
  without it: `test_workflow_engine.BuiltInSettleTests` (marker, template files,
  no non-negated shared-X settle), `SettleTests` (deadline, 0 s, failed capture,
  fresh frame, `_cond_uses_template`), `BombVerifyTests`,
  `test_targets.MoveToWorldTests` and
  `TargetPageTest.test_a_gone_row_needs_a_later_frame_before_it_counts_as_bought`,
  `test_ui_nav.BackToMineTests` (unknown frame, stale frame, one-close) and
  `test_poll.PollFramesTests.test_cancelled_ends_the_wait_without_a_frame`.
- Verified: `tests/test_poll.py` (new), `tests/test_workflow_engine.py`
  (`SettleTests`, `SettleValidationTests`, `BuiltInSettleTests`),
  `tests/test_ui_nav.py`, `tests/test_floor_auto.py` (polling harness),
  `tests/test_dashboard_workflow_conditions.cjs` (settle field round-trip, bad
  JSON blocks Save), plus test_targets, test_floor_actuator, test_workflow_safety,
  test_config_safety, test_settings_patch_api, test_settings_migration,
  test_bomb_chain, test_drone_suits, test_screenshot_consumers, test_screen_cache
  and all 79 JS tests. `config.config_workflows.load_workflow_definitions()`
  validates the edited defaults; `tests/test_autoplay.py` also clears the kept
  charge memory (`floors._last_early`, `_last_exp_count`) it was inheriting from
  another test. The editor fields were checked in `tools/dashboard_preview.py`
  (phone width 390 via `tools/dashboard_shots.mjs`): the real page renders
  "Settle (wait for, read only)" as a JSON field carrying the built-in
  condition and "Settle Timeout (s)" as 0.8 for a close step. Not verified in
  game: the live frame cost
  after the change and whether the shared-X condition holds on every page the
  built-ins open; both show up as `[WF] settle: ...` lines in `bot.log`.

### Upgrades: the swipes to the list top follow the scrollbar thumb and drag slowly

- Every scan late in a run read nothing (21:29-21:42, 9 in a row): the list was left in the blank
  space below its last rows (~11000 px from the top at level 163), where two frames look alike, so
  `_upgrades_to_top` took the third blank frame as the top (or ran out of its 12 swipes). Screenshots
  of a scan (21:50) showed why the swipes fall short: a 1000 px fling in 300 ms moved the list only
  ~300 px; a 650 px drag in 600 ms moved it ~1:1.
- `features/upgrade_rows.py` `scroll_thumb`: the scrollbar thumb (x 886-898, ~110 px, drawn in
  every frame; its top at y ~165-170 at the list top), checked on all 9 upgrade fixtures and 40 live
  frames.
- `features/workflows.py` `_upgrades_to_top`: stops when the thumb is at the track top; a still view
  is judged by the thumb not moving (the frame comparison only without a thumb); the down swipes take
  900 ms; at most 16 swipes.
- Tests: `tests/test_upgrade_rows.py` (thumb on fixtures, blank frames with a moving thumb, a frame without a thumb keeps the last one, a thumb at
  the top, slow drags); the three fail against the old loop. 43 OK.
- Unverified live: the distance a 900 ms drag moves the list; the first late-run reading after deploy.

### Upgrades: the World 2 heading is told apart by its pink text

- The 21:29 scan (level 132, floor 33) read nothing: a floor banner dimmed the page and the World 2
  heading scored 0.879 against the 0.9 threshold, and a lower threshold alone would take the grey
  World 1 heading (0.851; World 1 is not maxed early in a run, so its heading is in the list).
- `features/upgrade_rows.py` `find_heading`: threshold 0.8 plus `heading_is_pink` (median hue and
  saturation of the brightest pixels in the match box: World 2 hue ~175 sat ~130 dimmed or not,
  World 1 sat ~46, World 3 hue ~62).
- Verified: `tests/test_upgrade_rows.py` (new fixtures `upgrades_early_world2_heading_dimmed.png`,
  `upgrades_early_world1_heading.png`; the test fails at 0.9 and at 0.8 without the colour check).

### Buff zone: reopen the stats panel when it is collapsed (owner)

- Owner 2026-12-14 ~21:00: the stats panel on the left of the mine was collapsed (arrow ">", not
  "V"); "When that is toggled shut send a single click to it to open it." Saved frames show it
  collapsed at 17:13 and 19:50 already. The buff rows the buff zone reads (star, 3x Exp, recharge)
  sit in that panel, so while it is collapsed the bot sees no buff. The automator opened it by hand
  at 21:05:3x (pause, one 120 ms tap at (75, 540), checked open, resume).
- `features/buff_zone.py` (owner: "There is the code that does all the monitoring of stats there"):
  watcher `stats_panel_closed` (every 30 s, cooldown 120 s) finds the collapsed arrow
  (`images/workflows/hud/stats_panel_closed_tpl.png` in (0, 380, 160, 800): 1.0 collapsed at y 526
  and 573, 0.565 open) and triggers the new helper workflow `stats_panel_open`: one optional
  `click_template` on the arrow under the action lock, one tap.
- Verified: new `tests/test_stats_panel.py` (fixtures from live frames in `tests/data/stats_panel/`),
  test_buff_zone, test_challenges, test_watchers, test_config_safety, test_workflow_*,
  test_star_catcher. BUFF_ZONE_MODE off or observe: no tap (CodeRabbit).

### Upgrades: caps, rows hidden at their cap, and gold in each reading

- Owner 2026-12-14 ~20:55: the Dwarf quest counts World 2 upgrade purchases; the data should show
  what extra run time buys and whether gold or resources are the limit. The readings before a
  prestige lost rows: the game hides a row at its cap (20:45 Pickaxe Ultra Crit 12, gone at
  20:47), so its levels dropped out of the total.
- `features/upgrade_rows.py`: `level_cap_at` keeps the cap from the "level/cap" box (`read_frame`
  fills an optional `caps` dict); `maxed_rows` counts a World 2 row that an earlier reading of the
  same run saw and a complete scan no longer shows, at its read cap (else its last level);
  `world2_total` includes them. Records gain `caps`, `maxed` and `gold` (HUD gold, metric `gold`);
  the `[UPGRADES]` line shows `level/cap` and the maxed rows. Run start unknown: nothing carried.
- Verified: `tests/test_upgrade_rows.py` (37 OK; new: caps read from the list-top frame, a row gone
  from a complete scan counts at its cap, an earlier run's rows (by time or by a higher player
  level) do not, a partial scan infers none).

### Tests: the input probe's simulated clock no longer patches the time module

- `test_main_sweeps_cycle_gaps_and_restores_the_selection` failed once on CI (run 49253666190,
  Windows 3.14, full suite): the 8 ms cycle gap read "final right 3/3". The test replaced
  `time.sleep`/`time.perf_counter` on the `time` module with the FakeGame clock, which is
  process-wide: a thread left over by another test that sleeps between a lift and the next DOWN
  stretched the simulated gap past the game's 30 ms (the reviewer reproduced this with a thread
  sleeping 50 ms after every lift).
- Change: `tools/input_timing_probe.main()` takes `clock`/`sleep` (defaults the real functions, so
  the tool behaves as before) and passes them to the Probe and `recover_pending_lift`; the test
  injects the FakeGame clock. PR #68. Verified: tests/test_input_timing_probe.py and
  tests/test_frame_stream_probe.py; CI.

### World 2: Craft + Buy every 2 minutes; Exp Gain gate off (owner)

Owner 2026-12-14 ~20:20: "Switch off the limited exp buy mode for now. Always buy all. Keep logic
that sells resources selectively. Increase the craft/buy timer to once per 2m when in W2. For data
collection purposes."

- New workflow `world2_craft_buy` (`config/config_workflows.py`, every 120 s, on by default): on a
  known floor of 43 or deeper (`floor_gte` 43, `game/zones.py` WORLD2_FIRST) it calls
  `craft_and_buy`. Its own 300 s timer keeps running on every floor (no floor gate), so on World 2
  a pass comes every 2 min plus the odd extra one. Toggle: dashboard workflows.
- Verified: `tests/test_econ.py` (new: the workflow, its condition at floors unknown/42/43/51),
  `test_config_safety`, `test_workflow_*`, `test_strategy_store`, `test_policy_activities`.

| File | Key | Old | New |
|---|---|---|---|
| `config/user_settings.json` | `prestige.EXP_GAIN_TARGET` | 24 | **0** (patched 20:20:58, live key, no restart): Buy All every pass, Sandcasium no longer kept from the surplus sale, the Exp Bomb no longer held back until Exp Gain; `buy.sell_surplus` stays on |
| `config/user_settings.json` | `tapping.TAP_HOLD_MS`, `tapping.INPUT_MIN_GAP_MS` | 40, 40 | **30, 30** (patched 19:30:32, restart 19:30:34; window from the 19:40:24 restart) for the owner's 40/30 tap test; back to 40/40 at ~21:10 |
| `config/user_settings.json` | `tapping.TAP_HOLD_MS`, `tapping.INPUT_MIN_GAP_MS` | 40, 40 | **30, 30** again (patched 22:41, restart 22:41:32): the standing setting by owner direction 2026-12-14 ("switch to the 30ms delay setting, which has been confirmed working") after the 40/40 comparison window 21:10:14-22:40:19 (required template misses 1/418, the one covered by a star buff; event clicks still there 4.9 % at 40 ms vs 8.6 % at 30 ms; 0 duds either way) |
| `config/user_settings.json` | `prestige.EXP_GAIN_TARGET` | 0 | **24** (patched 2026-12-15 04:28:09, live key): owner stopgap, the Exp Bomb waits for Exp Gain 24 again, and buying is limited to pickaxe + Exp Gain until then; back to 0 once the bomb-only gate is live |

### Event collect: every 150 s, an error on a full field, timing for gRPC (owner)

- Owner 2026-12-14: "Looks like I have increased auto mine enough that non auto spawns have slowed
  right down. Switch to 150s. However log an error if there is 20 present on arrival. Look through
  the timing code to see if any of it can be reduced." Event stats (owner screenshot): spawn time
  3.2 s, Max On Field 20, Tap Damage 213, Auto Mine 78.50 %. The live visits (2026-12-14) found a
  median of about 6.5 ores per ~71 s and took about 8 s each (4.6 s collecting); every visit switched
  the drones on and off, interrupting transmute+pulse (296 of 552 drone switch-ons, 2026-12-13
  23:50 - 2026-12-14 09:45).
- `config/config_workflows.py` `event_collect`: `interval_s` 60 -> 150. The steps "While you were
  away" (1.0 s after a hit) and Fight tab (tapped on every visit, then 1.0 s) are gone, and the Event
  tap's `sleep_after` 1.5 -> 0: the `event_collect` step's new `arrive_s` (4.0) polls fresh frames
  every 0.1 s until the Fight page shows (`event_collect.arrive`). The summary is closed, and the
  Fight tab tapped (at most twice, 0.8 s apart), only on a frame that shows them; a frame still on the
  mine 1.5 s after the start ends the wait (the tap did not open the page, or no event runs).
- New step key `field_cap` (20, the event's Max On Field; 0 = off): at least that many occupied slots
  on arrival log `[EVENT] ERROR: the field was full on arrival ...` (bot.log and dashboard) and save
  the frame as `temp/catch_debug/eventfull_*` (at most one set a minute, shared limit).
- Hold and path frames: `CAPTURE_S` 0.22 (the adb screencap) was the lead of the frame taken at the
  end of each hold. Over gRPC a capture takes ~0.01-0.04 s, so that frame came ~0.18 s before the
  lift and an ore broken by the last hit read as occupied (held again). Now the last measured capture
  time (`_capture_estimate`) plus a 20 ms margin; the path estimate adds the adb shell overhead
  (30 ms per stop + 80 ms) only when input goes over adb.
- Not changed: `dwell_ms` 260 (a held or walked finger hits on touch-down, then every ~200-250 ms:
  a shorter dwell would miss the second stop's hit) and `hold_ms` 500. Whether one hit of 213 breaks
  every ore is not measured; the re-hold rate after this change (holds per slot in `[EVENT]
  collected`) says whether `hold_ms` can drop.
- Dashboard: the workflow editor has "Wait for Fight Page (s)" and "Max On Field" for the step;
  validation accepts `arrive_s` (0-30) and `field_cap` (0-100).
- Verified on triton: tests/test_autoplay.py (new `EventTimingTest`: config, full-field error, arrival
  poll on the first Fight frame, Fight tab on another event page, no tap on the mine, measured
  capture, path estimate per input method), the workflow and stuck-guard tests, the config tests and
  tests/test_dashboard_editors.cjs. Not verified in game: the page-open time under the poll, the
  re-hold rate with the new frame timing, and whether 150 s ever fills the field.

### Event collect: click mode, one ordinary tap per ore per round (owner)

- Owner 2026-12-14: "Switch to normal minimum length clicks with normal time between (I think the new
  setting is 40ms.). Send a single click to each resource detected, sequentially. Then repeat with
  what remains. Log enough information that we can detect if the clicks aren't working."
- New `event_collect` mode `click`, now the workflow default (was `path`): each round sends one
  `tapper.tap` with the default press (`TAP_HOLD_MS` 40 ms, humanized) to every occupied slot, top to
  bottom with the HUD-row slots last; `tapper` keeps `INPUT_MIN_GAP_MS` (40 ms) between taps. A fresh
  Fight-page frame comes after every 4 blind clicks and before each HUD-row slot (its ore must still
  show), as the old holds did. 0.1 s after the round a fresh frame judges it, and the next round
  clicks what remains; `max_holds` (6) caps the clicks per slot, `max_passes` (8) the rounds.
- Logs: per round `[EVENT] round N: C click(s) -> K cleared, still there [...]` with the slots that
  kept their ore; a round of 2 or more clicks that clears nothing logs `[EVENT] WARNING: ... cleared no
  ore: the clicks may not register` (dashboard too) and saves `temp/catch_debug/eventdud_*` (shared
  one-a-minute limit). The visit line gives clicks, cleared and the share of clicks that cleared an
  ore, rounds that cleared nothing, and clicks the tapper failed to send.
- Hold and path modes stay as options (dashboard Mode select: click, hold, path).
- CRQ c345fc2f (head b701c23) finding F1: the capture-time test now uses a controlled clock.
- CRQ 8783c307 (head 34e3d5c) finding F1: `arrive` never accepts a frame that shows the "While you were
  away" summary, even when the page check passes; still open at the time limit, the visit collects nothing.
- Verified on triton: tests/test_autoplay.py (169 OK; new `EventClickModeTest`: one default tap per
  ore then the survivors, the warning on rounds that clear nothing, HUD-row slots last after their
  own frame, a closed page stops the clicks), test_workflow_* (53), test_config* (14, 1 skipped),
  tests/test_dashboard_editors.cjs (9). Not verified in game: that a 40 ms tap breaks each ore with
  one hit (Tap Damage 213), and whether 0.1 s is enough for a broken ore to leave the judging frame
  (an ore still shown would be clicked again and logged as "still there").

### Upgrades: the swipes up stop at the World 2 heading

- Owner 2026-12-14: "Why is the upgrades page not detecting the W2 and W3 lines and stopping?"
  The swipes to the list top did not look for the "World 2 Upgrades" heading; they ran until the
  list stood still (two still views), one or two swipes and two frames past the heading.
- `_upgrades_to_top()` now returns as soon as a frame shows the heading; the top-down scan reads
  from there (a fling that carries the heading off the bottom is caught by the scan's next frame).
  Downwards nothing changes: the scan stops at the first frame without unlocked World 2 rows,
  above World 3, while any World 2 row is locked by level (all are until level 200).
- Verified: `tests/test_upgrade_rows.py` (33 OK; new: the swipes stop once the heading is in view, a heading carried off screen is found again;
  the still-list tests use frames without the heading). Live: pending.

### Run review: the sample at the prestige second belongs to the old run

- The 17:53 run's review read "best level 171, minutes to level 100@0 ... 160@0" and the Exp Bomb
  "first on auto-fire at 0 min (level 171, floor 1)": the metrics line stamped 17:53:04, the run
  start, still held the old run's level 171 (that run's best was 163, per the [RUN] line).
- `tools/run_review.py` now takes a run's samples after its start up to and including its end.
- Verified: new `tests/test_run_review.py` (fails without the change).

### Upgrades: the row scan swipes to the list top until the list stops

- The 17:24 and 17:25 scans (level 149-164) read nothing: their first frame showed World 3 and 4
  locked rows. The game keeps the list where the previous scan left it (the bottom), about 7500 px
  from the top late in a run, and the four fixed 1000 px swipes fell short of the heading.
- `_upgrades_to_top()` in `features/workflows.py` now swipes towards the top until two frames in a
  row match the one before (a single still view may be a dropped swipe; a failed capture counts as
  no view), at most 12 swipes with a fresh frame 0.6 s after each, and logs when the top is not
  confirmed; then the top-down scan runs as before. A cancel stops the swipes.
- Verified: `tests/test_upgrade_rows.py` (31 OK; new: eight swipes from the bottom, a dropped swipe
  and a missing frame are no top, the cap with its log line, a cancel on the way up). Live: pending
  the next buy cycle.

### Perf logger: machine load and the game's frame rate every 15 s

- Owner 2026-12-14: "Can we easily keep logs of the load on the machine and the frame rate over
  time?" ... "Build and set that up to collect some timings under activity." Touch reliability
  follows the game's frame interval, so press/gap settings (now 40 ms) are judged against it.
- Change: `tools/perf_logger.py` (no bot imports): host load, free memory and swap, qemu and bot
  CPU % (cputime delta), guest load and CPU % (/proc/stat delta), and the game's frame timings
  from `dumpsys SurfaceFlinger --latency` (fps, interval p50/p95/max, frames over 33/50 ms, only
  frames not counted before). `--report` buckets the log. Set up on saturn as the launchd job
  `local.obelisk-perf-logger` (not in git; nice 10, Background), writing
  `logs/perf/perf-YYYY-MM-DD.jsonl` in the live checkout, 14 days kept.
- Verified: tests/test_perf_logger.py; live `--once` and the first launchd samples (59 fps, p95
  20 ms). Not verified: behaviour across an emulator restart (the layer is re-found by name).

### Taps: 40 ms press and 40 ms gap over gRPC (dashboard settings)

- Owner 2026-12-14: "change the time holding and between to 40ms. But make that configurable in
  the UI." The frame probes showed the game reads touches once per frame (~17 ms at 58 fps): 20 ms
  presses and 25 ms gaps registered 98-100 % at normal load (DEVELOPMENT_NOTES.md "Touch timing is
  per frame").
- Change: `TAP_HOLD_MS` 100 -> 40 and `INPUT_MIN_GAP_MS` 120 -> 40 (both already in the dashboard's
  tapping section; hints updated). `core/tapper` raises a short press to the backend's minimum,
  `min_press_ms()`: 100 ms over adb as before, 20 ms over gRPC (`GRPC_MIN_PRESS_MS`), where it was
  100 for both. Explicit holds of 20-99 ms now go out as given over gRPC (snowflake taps, 40 ms).
  `TRANSMUTE_HOLD_HAND_PRESS_MS` keeps its own 100 ms. The transmute phase press plans around the
  gap (`next_free_at`), so it gets up to 80 ms less pacing delay.
- Verified: tests/test_tapper.py (new gRPC floor test), settings/config/registry, transmute hold,
  autoplay, workflow engine and JavaScript tests. Not verified in game yet: whether 40 ms misses
  anything live; next are the perf log and 40/30 ms tests under normal play.

### Upgrades: header-clipped rows skipped; Pickaxe Super Crit named

- Live check of the top-down scan (17:18 and 17:23, both complete): the heading was found, the 12
  unlocked World 2 rows were read downwards to the locked ones. Early in a run nothing is hidden:
  every World 2 row starts at level 0 after a prestige and shows (Bomb Damage, Pickaxe Super Crit
  Chance, Golden Vein Chance, P.Dmg Per Statue Owned, Experience Gain, Pickaxe Ultra Crit, Bar
  Output Multiplier, P.Omega Crit, Bomb Ultra Crit, Lootbug Loot Multi; then locked from 155).
  World 1 had one row left (P.Dmg Per Card Owned) above the heading.
- Two fixes: a row whose top edge lies right under the page header (y <= 165) is skipped (its icon
  crop was shifted and learned as a new row, its level box hidden; the next frame reads it whole);
  the learned `row_1` is named `w2_pickaxe_super_crit`.
- Verified: tests/test_upgrade_rows.py (a frame scrolled so a row's top sits at y 163; fails
  without the rule).

### Upgrades: the row scan reads top-down from the "World 2 Upgrades" heading

- The 16:42-16:44 scans (PR #58 live) ran out of frames: the World 2 heading is not green like World
  3's (each heading has its own colour: All Worlds gold, World 1 grey, World 2 pink, World 3 green),
  and the scan reached the top of the list after 3 frames and re-read it 7 times. The frames also
  showed the list as it is now: "All Worlds Upgrade" (pickaxe), "World 1 Upgrades" collapsed to "All
  World 1 Upgrades Maxed!", "World 2 Upgrades" with the unlocked rows (Bomb Damage 30/47, P.Dmg Per
  Statue Owned 33/97, Experience Gain 39/97, Bomb Ultra Crit, Lootbug Loot Multi, a second P.Dmg Per
  Statue Owned row, Increase Upgrade Caps at level 161), then the locked rows and World 3. Maxed
  rows are hidden (Golden Vein, Pickaxe Ultra Crit, Bar Output, Omega Crit no longer show).
- Change: `read_upgrade_rows` scrolls to the top, finds the heading by template
  (`upgrades/world2_heading_tpl.png`, the pink text; 0.98-1.0 on it, <= 0.79 on the World 3
  heading), reads the rows below it and downwards until a frame shows no unlocked row (the locked
  rows follow) or the list stops moving; at most 12 frames. `complete` = that end was reached.
  Rows are named by their icon beside their bar-cost icon (the two P.Dmg Per Statue Owned rows share
  an icon; star vs pink gem bar), the library re-seeded with 11 World 2 rows (same row 0.85-1.0,
  different rows <= 0.58). The green-line divider rule of the previous entry is gone.
- Verified: tests/test_upgrade_rows.py with two more live frames (`upgrades_top_world2_heading.png`,
  `upgrades_w2_rows_lootbug_statue2_caps.png`), econ, verified taps.

### Upgrades: the row scan runs to the World 2 heading

- The kept frames of the 16:18 scan (level 153) showed why scans missed rows: the bottom of the list
  is the World 3 section ("Reach World 3 To Unlock") and the World 2 rows still locked at the run's
  level ("Unlock At Level 155" ... 200: P.Dmg Per Statue 155, Increase Upgrade Caps 160, Pickaxe
  Damage 165, Bomb Damage 170, Triple Contract 175, 10x Super Star 180, Fuel Save 185, P.Dmg Per
  Poly Card 190; read from the frames, game sorts locked rows last). Four frames ~3 rows apart
  mostly read that region, so the unlocked rows above were cut off.
- Change: `read_upgrade_rows` reads up to 10 frames (`frames` default 4 -> 10), a step up of 650 px
  swipe (~800 px of list) after each, and stops at the "World N Upgrades" heading (green lines
  (86,142,86) each side of the label, `upgrade_rows.find_dividers`) above the rows read; rows above
  it are not read or learned. The World 3 heading, below every World 2 row, never stops a scan.
  `complete` now means the heading was reached; a scan that ran out of frames is partial and not
  counted in `w2_upgrade_levels`.
- Unverified: that the World 2 heading has the World 3 heading's style (no frame of it yet; the kept
  frames will show it).
- Verified: tests/test_upgrade_rows.py with two new frames (`upgrades_bottom_world3_divider.png`,
  `upgrades_w2_unlocked_above_locked.png`), econ, verified taps.

### Upgrades: keep the last scan's frames

- The first live run (15:40-16:00) read 7, 6, 3 and 6 rows per scan: Experience Gain was missing at
  15:56 (level 148) although it read 40 two minutes later, P.Dmg Per Statue read unread at 15:52, and
  the pets prestige's scan at 15:59:45 found no rows on a page that showed Buy All. Cause not known
  from the log.
- Change: `read_upgrade_rows` keeps the last scan's frames as `temp/upgrade_rows/scan_<i>.png`
  (overwritten each scan; the library skips them). Verified: tests/test_upgrade_rows.py. The fix of
  the coverage follows from those frames.

### Upgrades: World 2 row levels recorded after every buy cycle (Dwarf quest data)

- Owner 2026-12-14: "Start collecting w2 upgrade data after every craft and upgrade cycle. Recording
  alongside level and floor." (to find the prestige level that levels the Dwarf pet quest fastest).
- Change: `features/upgrade_rows.py` reads the Upgrades page: a row is found by the red frame on its
  right edge (x 820-832; locked grey rows and clipped rows are skipped), its level from the level box
  above it (drawn from level 1; a pure black outline 40-49 px above the row top, digits via
  `core.digit_reader` "hud"; no outline = 0, an outline that does not read = unread), its name from
  its icon (TM_CCOEFF_NORMED >= 0.8; same row 0.89-0.97, different rows <= 0.61 on the two test
  frames). Library: `images/workflows/menu/this_prestige/upgrades/rows/` (7 World 2 rows named from
  `tests/data/metrics/upgrades_w2_*.png`); unknown icons are saved as `temp/upgrade_rows/row_<n>.png`
  for naming later. New step `read_upgrade_rows` (`frames` default 4, `label`): 4 fast swipes to the
  bottom, then frames ~3 rows apart upwards, merged per row (a read level beats an unread one, the
  higher read wins); one JSON line per call in `temp/upgrade_rows.jsonl` (`level`, `floor`,
  `deepest`, `w2_total`, `rows`), metric `w2_upgrade_levels`, log `[UPGRADES]`. Read-only: scrolls,
  never taps a Buy. Added at the end of the `craft_and_buy` buy branch (every Buy All, pickaxe-only
  and Exp Gain cycle, also via `exp_gain_rush`) and after the pets prestige's Buy All.
- Floor and level over time were already recorded: `temp/metrics.csv` keys `level` and `floor`
  (about once a minute since 2026-12-03).
- Verified: tests/test_upgrade_rows.py (both frames read row by row, learning, unread box, merge,
  record, the step with mocked frames, the step's places); workflow engine, safety, verified taps,
  econ, autoplay, config safety and dashboard JS suites. Live: pending (the first records name
  World 1 and other rows `row_<n>` until their icons are named).

### Frame stream probe: the game samples touches once per frame (tool + findings)

- Owner 2026-12-14: "make the stream based probe, experimenting with that. (Leave notes on key
  findings so that future testing may consider the mechanism.) ... Make a note of performance load".
- New `tools/frame_stream_probe.py`: watches every frame through the emulator's `streamScreenshot`
  (seq + frame timestamp, zero-copy scan, panel-crop slot read) while touching bomb slots over
  gRPC with spin-timed presses. Phases: `stream` (frame rate, jitter, drops, latency, qemu and
  own CPU against a baseline), `react` (selection on DOWN or UP), `phase` (short press at a random
  offset to the frame grid), `gap` (two presses G ms apart). Reuses input_timing_probe's panel
  gate, settle and restore.
- Findings (window 2026-12-14 11:06-11:14, bot stopped, original selection restored each run): touch
  state is sampled per frame; press and gap success ~ duration / 16.7 ms; 25 ms press + 25 ms gap
  60/60; selection acts on DOWN; stream costs no measurable qemu CPU. `time.sleep` overshoots
  16-40 ms in processes spawned from Claude Code shells on saturn (the live bot very likely too).
  Details: [DEVELOPMENT_NOTES.md](DEVELOPMENT_NOTES.md#touch-timing-is-per-frame-grpc-measured-2026-12-14).
- Under artificial load (window 11:19-11:25: guest busy loops via `adb shell`, host busy loops) the
  game fell to 30-45 fps and the 25/25 and 33/33 ms results dropped to 57-78 % and 77-95 %: thresholds
  scale with the frame interval. Theory (web research) and the APK (GameMaker: `game.droid`,
  `libyoyo.so`) agree with a per-step state-flag input model.
- Not changed: `MIN_EFFECTIVE_PRESS_MS`, `INPUT_MIN_GAP_MS`, how the bot is started.
- Review fixes (PR #54 r1): frames for the panel gate, settle check and restore are never stale (a
  stream frame older than 0.25 s, or from a failed stream, is replaced by a fresh `getScreenshot`);
  a dead stream stops the trials (exit 5); `react` lifts through `itp.lift`; main recovers a pending
  lift before and after the restore, exits 3 when the panel left the screen, 4 when the restore is not verified, 5 on any other stop (a changed selection, a retried lift, a dead stream);
  `--phases` and durations are validated.
- Verified: `tests/test_frame_stream_probe.py` (8 tests: scan, RGB slot reader, grid, stream stats,
  stale/dead-frame fallback, dead-stream stop, argument checks, ps time parse); the runs above. The final spin-wait path is input_timing_probe's `wait_until` (the runs
  used an equivalent 80 ms-margin spin).

### Prestige: the forced bomb is a choice, pets prestiges on Plenty

- Owner 2026-12-14 (pets mode): "Make it switch to bop instead of transmute". The prestige workflow
  forced the Transmuter onto auto-fire (`buy.prestige_transmuter`, the log's `prestige in progress:
  the workflow forces transmuter`).
- Change: new strategy field `buy.prestige_bomb` (`transmuter` / `plenty`, dashboard "Bomb before
  prestige: which"); `buy.prestige_transmuter` (relabelled "Bomb before prestige") stays the on/off
  switch, so saved overrides keep their meaning and no store migration is needed. The record's
  `before_prestige` is `(prestige_bomb,)` while the switch is on. The prestige workflow's
  `exp_autofire` step names `bomb: before_prestige`, which the step resolves to that bomb; the
  `prestige_transmuter_on` condition is true for either bomb. Presets: pets (and happybot, which
  extends it) `plenty`; prestige keeps `transmuter`.
- Unchanged: the legacy World 1 Transmuter preference (`legacy_autofire`, shadow) still applies
  only when the bomb is the Transmuter.
- Verified: tests (test_econ per-preset record and flat row, test_autoplay step resolution,
  strategy store, policy autofire, transmute hold, verified taps, dashboard strategy). Live: pending
  the next pets prestige (`the workflow forces plenty`).

### Founders: a claim runs the whole bomb rotation at once

- Owner 2026-12-14: "Alter the founders workflow to immediately run the bomb rotation. (This is so the
  founders cherry charges are not wasted.)"
- Change: `features/founders.py` `FOLLOWUP_WORKFLOW` `bomb_spend_cherry` (Battery-only Fire All) ->
  `bomb_basic_rotation_all` (Battery, Gem, Cherry, Battery, D20, then Chain/Infinity above their
  excess), queued with priority `urgent` (Smart Craft yields). `bomb_spend_cherry` stays as an unused helper.
- Fix found in review (CodeRabbit, PR #52): an urgent trigger stays in `workflows_waiting_urgent` until the
  next tick after it starts, and inside a `call_workflow` helper `workflows_running` names the helper, so the
  urgent rotation's `bomb_rotation_fire` yielded to its own parent and fired nothing. `_urgent_waiting` now
  treats the whole running chain (top-level slug `_run_top`, `_call_stack`, `workflows_running`) as self; a
  different urgent trigger (Grainbow) still ends the run.
- Verified: `test_founders` (new test: a claim queues `bomb_basic_rotation_all` urgent), `test_workflow_safety`
  (new: an urgent parent's helper does not yield to its parent but does to `grainbow_fire`; fails without the
  fix), `test_workflow*`, `test_bomb_chain`, `test_verified_taps`, `test_autoplay`, `test_action_results`,
  `test_lootbug`. Not verified live yet (next Founders claim).
- Exp Bomb in prestige presets (owner same day: "exp bomb can be prioritised after the exp upgrades have
  been purchased"): already the table's rule (`_lower_rows`: vein spend yields to Exp once the Exp Gain gate
  `after_exp_gain` is met); live 12:49:13 Exp Gain 27/24 -> 12:49:41 Exp ahead of vein spend. No change.

### Prestige (pets / Happy-Bot): Buy All after the Sell All

- Owner 2026-12-14: "In the prestige process, which does a sell all, move that before the buy all.
  Allowing a few more upgrades."
- Change (`config/config_workflows.py`, `prestige`): the pets-mode branch before the sale keeps only
  Craft All (ore becomes bars first; Sell All sells ore rows only, bars stay); a second pets-mode branch
  after `after_sell` goes back to the main menu -> Upgrades -> Buy All (metrics `before_prestige_buy` /
  `after_prestige_buy` unchanged), then the Drones pin is tapped from that page as it was from the Sell
  page. The drone-point exchange now gets only the gold left after the Buy All. Non-pets presets are
  unchanged (no Buy All in the prestige).
- Verified: `test_econ` (new order: Craft branch < Sell tile, `after_sell` < Buy branch < Drones pin),
  `test_verified_taps` (menu-open order and tries), `test_workflow*`, `test_autoplay`,
  `test_policy_buy`; `load_workflow_definitions()` OK. Not verified live yet (next pets prestige).
- Local settings (`config/user_settings.json`), same day: `EXP_MIN_FLOOR` 60 -> **30** (11:53, owner
  "Move exp bomb threshold back to 30"); `TRANSMUTE_HOLD_BANDS` `60:long,1:transmute+pulse` ->
  **`60:long,1:pulse`** (12:19, owner "Switch to BoP > transmute": Plenty on auto-fire with the
  Transmuter tapped on floors 1-59 too). Backups `~/scratch/obs/user_settings.pre-*.json`.
- Infra (saturn, owner): `obelisk-bot` runs the bot as a launchd job with ProcessType Interactive
  (8f67e29, d96e0db; spawned from an agent shell a 10 ms sleep overshot 12-40 ms, Interactive ~2 ms).

### obelisk-bot: `stop` stops the bot only; `stop-emulator` (infra)

- Owner 2026-12-14: "Make stop emulator a separate command. The original stop command can print the
  emulator stop command after doing the reduced bot stop." Infra 4eb81e6 (pushed to infra main, live on
  saturn). Cause: the automator used `obelisk-bot stop` for the input timing probe window (PR #49);
  it also stopped the emulator, qemu hung after `reboot -p` and needed `kill -KILL`. The save survived.
- Verified: `bash -n`; `stop` with an empty state directory prints "bot: not running" and the
  `stop-emulator` hint, qemu kept running; usage lists the new command. AUTOPLAY.md updated.

### Input timing probe: shortest gRPC press and gap (tool; first run done, cycle sweep pending)

- Owner 2026-12-14: "Test both how long the press must be and how long the gap between must be. For
  example by selecting through bombs in a cycle and seeing whether all selections occur."
  `INPUT_MIN_GAP_MS` 120 (#43) was a guess (no gap fails, adb's ~200 ms works), and the 100 ms
  minimum press was measured over adb only.
- New `tools/input_timing_probe.py`: with the bomb panel open, selects bomb slots over gRPC and
  reads the gold selection frame (`features/bomb_select`) from the end state, so frame rate does
  not matter. Phases: `press` (one tap of 0-100 ms), `gap` (two taps 0-120 ms apart: second
  registered / second dropped / neither / unreadable), `cycle` (the owner's example: tap through six slots back to
  back while a second gRPC channel records the selections seen). Restores and verifies the
  original selection (Fire fires it). Needs a window with no other input (via the automator).
- First run (automator, owner go, 2026-12-14 10:44, head 5fd46c5, bot stopped): presses labelled
  0/8/16-100 ms registered 2/10, 6/10, 10/10; two touches: a 0 ms gap dropped the second 10/10,
  gaps labelled 8-120 ms 10/10. The short labels overstate precision: that head slept to 2 ms before
  each deadline and `time.sleep` overshot 16-40 ms there, so the real durations were longer
  (see DEVELOPMENT_NOTES "How to click"). A back-to-back cycle at 33 ms / 8 ms ended on the wrong slot once (a tap
  dropped in the sequence); that head's second cycle could not fail (fixed since). Follow-up:
  `--cycle-gaps` / `--cycle-reps` sweep the sustained gap (share of cycles ending right).
- Guards (review of 20de570): the run starts only on the bomb panel (`panel_open`: the open bomb
  toggle `floors.BOMB_OPENED` and no Floor Select title; the gold frame alone also matched the
  floor panel's theme label and the bag's card borders); every panel check (each trial read, the
  pre-trial settle check, the cycle recorder's frames) stops the run before the next touch when the
  panel is gone (exit 3). The two gap-trial touches (<= 120 ms apart) have no check between them; an unreadable end state is its own outcome;
  a failed recorder is reported; every trial starts >= 0.4 s after the probe's last lift; the
  restore retries a failed capture and never taps without the panel. Measured facts:
  [DEVELOPMENT_NOTES.md](DEVELOPMENT_NOTES.md#how-to-click-settled-2026-12-12).
- Review fixes since 489d278: a cycle stops its remaining taps when the recorder sees the panel
  close; the restore reads once more after its last press; holds run from the DOWN call's return;
  waits sleep only to 50 ms before a deadline and spin the rest (`SPIN_S`); bad `--reps` /
  `--cycle-gaps` are rejected; exit 4 when the trials ran but the restore is not verified; the cycle's "frames saw" count excludes the selection seen before the first tap (the 11:02 sweep's "90 selections for 80 taps" counted it); negative `--press-ms` / `--gap-ms` and unknown `--phases` are rejected; every trial re-reads the
  panel and its start selection after the settle, before its first touch (`settled_on`); a failed
  lift is retried (3 tries; a press that needed a retry stops the run, its hold ran long), and a
  lift that still failed is tried once more before and after the restore (the pending lift is
  recorded before the first try); the restore settles 0.4 s before its first read; the cycle
  summary counts frames only from cycles whose recording worked. A recorder still running 2 s after
  a cycle's stop marks the cycle's counts incomplete. Exit codes: 0 done, 1 an unexpected error
  (traceback; e.g. a lift failed every try), 2 not started (panel not open / bad arguments), 3 the
  panel left the screen, 4 trials done but the restore not verified, 5 stopped (a selection changed
  during a settle, a slot would not select, or a lift needed a retry).
- Verified: `tests/test_input_timing_probe.py` (44 tests) recovers simulated thresholds, the cycle
  sweep through `main()`, the guard paths, and `panel_open` on real frames from `tests/data`.

### craft_and_buy: the lit-only pickaxe Buy reads a colour frame (it crashed on every run)

- Owner 2026-12-14 ~09:55, after a manual prestige into the prestige strategy: "Look into anything that
  has become disabled in the prestige workflow ... the buying ... And exping priority."
- Problem: `tap_while_lit` (Upgrade Pickaxe Buy only while lit, d266701, 2026-12-12) took the workflow's
  default gray frame, and `targets.buy_lit` reshapes a BGR patch: `ValueError: cannot reshape array of
  size 5000 into shape (3)` on every run (25 times 09:03-09:46). The step aborted `craft_and_buy` before
  the pickaxe and Experience Gain purchases, so `exp_gain_rush` failed too and the stuck guard flagged
  `step_abort_loop`. It went unnoticed during the deep run, which never reached that branch. The unit
  test mocked the frame as BGR. Incident frame 09:46:44: the pickaxe Buy was lit (BGR 84,76,172), 406 -> 435.
- Change: `_wf_screen(color=...)`; `tap_while_lit` asks for BGR and stops (no tap, no error) on a
  frame without colour channels.
- Verified: `TapWhileLitTest` (the step requests colour from `get_screen`; a gray frame ends the step
  without a tap), `test_autoplay`, `test_policy_buy`, `test_targets`; `buy_lit` is True on the
  incident frame. Not verified live yet.
- Local setting (`config/user_settings.json`, bombs): `EXP_MIN_FLOOR` 1000 -> **60** (09:59:04, live).
  1000 was the deep-run "no Exp Bomb while the goal is stars and gold" (2026-12-12); under the prestige
  strategy guard 7 blocked every Exp pick (09:54 "no Exp Bomb below floor 1000 (floor 64)") while the
  prestige buffer waited to 185 "while the Exp Bomb lasts" (3716 charges). 60 is the owner's earlier
  limit ("disable exp bomb use below floor 60", 2026-12-12). Backup
  `~/scratch/obs/user_settings.pre-expfloor60.*.json`.

### Transmute phase press: skip a landing instead of pressing late behind other input

- Automator 2026-12-14 (pr30b phase trace, gRPC, latency 70, after `INPUT_MIN_GAP_MS` #43): 3.3 % of
  phase presses took 0.3-0.65 s from the call (queued behind another sender's touch and both
  pacing waits) and landed 0.16-0.29 s after the tap instead of ~0.07 s. A late hand bomb is worse
  than none.
- `core/tapper.py`: `next_free_at()` (last lift + `INPUT_MIN_GAP_MS` over gRPC, else 0) and
  `input_busy()` (the gate is held or waited for). `features/transmute_hold._sched_tick`: when a
  phase press is due and the gate is busy, or the pacing gap would delay it past
  `PHASE_TAP_LATE_S` (40 ms), the landing is skipped (trace `press-skipped-busy`, summary
  "N skipped for busy input"); a gap that ends within the tolerance is waited out first, so the
  press itself never paces. adb input: `next_free_at` is 0, only a busy gate skips.
- Verified: `PhaseSim` cases in `tests/test_transmute_hold.py`: busy windows with a tap that
  queues 0.3 s when sent busy (every landing stays in the 0-133 ms window; fails, 0.36 s late,
  when the scheduler ignores the busy gate), a sender lifting every 0.77 s (skips counted, no tap
  inside a gap), and the gap check on the lateness-corrected `due`; the summary reports skips
  even when no phase press went out; `next_free_at`/`input_busy` unit tests (gRPC, adb, gap off,
  replay sink). Not verified live.

## 2026-12-13

### Buy-only targets with `on_done` settings; Platinize Statue 1 on

Owner 2026-12-13 ~23:10: the costs of Platinize Statue 1 are being gathered
by the 2-7 star tracking (`STAR_PREFER_ZONE` `stone_2_7`); buy the statue
automatically, then switch star tracking to the deepest floors and the bomb
priority back to the Veinmorpher before Plenty. Similar plans will follow for
the later statues.

Change: target_upgrade steps take `farm: false` (buy only: no prestige or
floor hold, no bomb bank, no queueing behind farming targets; the row is
looked at every `check_every_s` and bought when lit) and `on_done` (live
settings applied once after the purchase, through the dashboard's settings
patch, so they are saved and live at once; applied after a restart too).
`Platinize Statue 1 (Stone)` is no longer disabled: buy only, a look every
900 s (60 s after a look found no mine HUD), `on_done` `STAR_PREFER_ZONE` deepest and `PLENTY_FIRST` off
(a failed `on_done` is retried after 300 s, not on every run). `on_done`
numbers must keep the registry bounds, a challenge target cannot be buy-only,
and a platinize step waits behind any unfinished Gild step (one Statues tab,
one row template; CodeRabbit)
(the owner's "void bomb > plenty": Void is the Veinmorpher's drone suit; the
Veinmorpher has no setting of its own beside `PLENTY_FIRST`).

Verified: `tests/test_targets.py` (new `BuyOnlyTest`: looks without holds or
charges and despite a star-buff yield, the check interval, off the mine, the
missing-row back-off, on_done once / after a restart / after a failure,
queueing, saving(), validation, the live step), `test_workflow_engine`,
`validate_workflows` on the built-in definitions. Unverified until it buys
in game: the Platinize Buy (one or two taps, no dialog expected; the layout
was measured on a frame, the button never pressed). Costs at 19:45 on
2026-12-11: Stone veins 100e3, Tin 18.0e12, Copper 10.8e12, Mithril 7.20e12,
Adamant 6.30e12 and 2500 gems.

### Inputs keep a least gap (`INPUT_MIN_GAP_MS`): Craft All misses under gRPC

Problem (watcher flag, 21:51-22:56): `craft_and_buy` missed Craft All at
step 4 eight times, always with the same score (0.349): the Craft pin tap at
step 3 had not opened the panel. All eight misses came after gRPC input went
on (21:37), and each followed the drone-toggle restore (the leave-mine or
first-input hook), which taps immediately before the caller's tap. Over adb
every command takes about 200 ms, so two taps were never closer than that;
over gRPC the pin's DOWN followed the toggle's UP at once and the game
dropped it. Of the 14 craft runs since 21:37, every run without the toggle
tap hit; 8 of 10 with it missed.

Change: `core/tapper.py` waits out `INPUT_MIN_GAP_MS` (new, tapping section,
default 120, 0 = off, restart required) from the last finger lift before any
touch goes out over gRPC: taps, swipes, paths, passive taps and holds, under
the input gate. adb input is never paced: an adb command's start-up already
parts two touches, and pacing it would add the whole gap to every tap (the
lift is stamped after the command returns; review P2). A failed hold press
counts as a lift. The replay sink is never paced. Trade-off: a time-critical
press (transmute pulse, star catch) queued right behind another input goes
out up to the gap later.

Verified: `tests/test_tapper.py` (new `InputGapTests`: back-to-back taps, the
remainder only, off, every sender, a failed press, a failed hold press, adb
never paced, the replay sink; settings
validation and API round trip), plus test_lock_at_input, test_transmute_hold,
test_transmute_pulse, test_star_catcher, test_star_stream, test_mine_holds,
test_verified_taps, test_settings_patch_api, test_settings_migration,
test_registry, test_emu_grpc, test_workflow_engine, test_floor_auto. Unverified
until deployed: Craft All hits after a drone-toggle restore.

### gRPC hardening: wire types of the screenshot reply, int32 paths and holds

- Follow-up to #26/#30 (CodeRabbit queue findings answered there as out of scope). `core/emu_grpc.py`:
  the Image, ImageFormat, Rotation, EntryList and config-entry fields the bot reads must have
  their protobuf wire types (like EmulatorStatus since #26); a wrong one is a failed call, so the
  process falls back to adb. `core/tapper.py`: a path with any point, or a hold at a point, outside
  Java's int goes to adb whole (protobuf int32 would wrap; no partial gRPC gesture), like swipes.
- Tests for both, and the two publisher tests the #30 review asked for (every queued slot busy waits
  instead of spinning; a requeued busy frame keeps the backlog cap). Not reachable from the bot's
  own inputs; no behaviour change on normal frames and coordinates.

### gRPC frames return before their PNG (deferred publication)

- Owner 2026-12-13: "Can the conversion to png be deferred until the processing of the shot and
  reaction has been processed? This can be the difference between reactive actions being viable
  or not." With `SCREENSHOT_CAPTURE_METHOD=grpc`, `capture_screen` now returns the frame as soon
  as it has the image; the PNG encode, slot file and flight recorder entry follow on a background
  thread. Gray comes from a libpng-built sRGB table (`srgb_gray`), identical to the decode of the
  published PNG. Cache reads, `get_latest_cached_screen` and `detect_floor` see the pending frame
  at once; a later adb capture of the same slot always wins over a queued gRPC frame. Details:
  [GRPC_MODE.md](GRPC_MODE.md) "Deferred publication".
- Measured on saturn, real 900 x 1600 frames, gRPC call excluded: gray 35.2 -> 5.6 ms, color
  25.2 -> 1.0 ms per capture (medians); the table builds in ~0.4 s once per process.
- Verified: new cases in `tests/test_screen_cache.py` (pending reads, ordering against adb and
  newer gRPC frames, max age, caller copies, table fallback, table parity on recorded frames and
  noise), plus the 687 tests of every file touching the screen cache, recorder and floor
  detection. Not verified live: gRPC capture is still off on the live bot.

### Local settings: gRPC on, re-fitted timings, star target 2-7 (no code change)

Owner 2026-12-13 ~21:35: "Switch grpc on", and the star target (#37, then #40). Applied by the
automator through `/api/config/settings/patch`. The timings were re-fitted with the gRPC coordinator.

| File | Key | Old | New |
|---|---|---|---|
| `config/user_settings.json` | `screenshot_capture.SCREENSHOT_CAPTURE_METHOD` | `exec_out` | `grpc` (patched 21:37:41, restart 21:37:50) |
| `config/user_settings.json` | `tapping.INPUT_METHOD` | `adb` | `grpc` (patched 21:37:41, restart 21:37:50) |
| `config/user_settings.json` | `transmute_hold.TRANSMUTE_HOLD_PHASE_LATENCY_MS` | 235 | 40 (21:40), 85 (22:38), then **70** (23:51:07) |
| `config/user_settings.json` | `star_stream.STAR_CATCH_LEAD_MS` | 200 (default) | **70** (22:30) |
| `config/user_settings.json` | `stars.STAR_PREFER_ZONE` | `stone` | `stone_2_6` (21:52:53), then **`stone_2_7`** (22:36, the #40 load-time migration of the saved `stone_2_6`; no `[SETTINGS]` line) |

- gRPC: captures 30-40 ms (adb ~200 ms). Taps verified on a live screenshot: Plenty marks and the
  drone toggle took effect.
- Latency 85: an `OBELISK_PHASE_TRACE` run (22:25-22:37, setting 40) bracketed the landing at
  43-129 ms after the tap call over 120 brackets (the frame-sourced lows give 43; the first
  cleared frame gives 129); 85 is the midpoint. The value includes the frame age at arrival, so re-read
  the brackets after PR #30 (deferred PNG, ~25 ms sooner) deploys. `OBELISK_PHASE_TRACE` is a
  file path (the run used `=1`, a file named `1` in the bot directory).
- Latency 70: after PR #30 (deployed 23:05:15) a trace at setting 85 (23:05-23:49,
  `~/scratch/obs/phase_trace.pr30.jsonl`) bracketed 399 landings at 49-94 ms (highest frame-sourced
  low 49; lowest high 94, the next ones 118, 121); 70 is about the midpoint (the gRPC coordinator
  expected ~60). Backup: `~/scratch/obs/user_settings.pre-latency70.2352.json`. The trace continues
  in `phase_trace.pr30b.jsonl` (restart 23:49:30).
- Catch lead 70: 5-minute windows at 200 and 70 ms both caught 100% (20/20, 33/33). The metric
  saturates (an upper bound), so the choice follows the gRPC latency.
- Rollback: `~/scratch/obs/user_settings.pre-grpc.2137.json`, `user_settings.pre-latency.2140.json`;
  the later values are in the table (the deploy backups `~/scratch/obs/deploy-20261213-*/` hold the
  file as of each restart).

### `STAR_PREFER_ZONE` `stone_2_7` replaces the strict `stone_2_6`

Owner 2026-12-13 ~22:30: "Please change the 2-6 stone target to 2-7. Remove the 'strict'. Outside of
2-7 just fall back as usual."

- `stone_2_7` is a plain preference `(2, 7)`: the deepest star floor 2-7, else the deepest star
  floor (as every zone choice). `stone_2_6`, `StarPrefer.strict`, `floors.strict_prefer`, the
  strict STAR_SIGN filter and `activities._park_allowed` are gone (`features/floors.py`,
  `features/policy/activities.py` back to their state before #37).
- `config/user_overrides.normalize_user_settings` rewrites a saved `stone_2_6` to `stone_2_7`
  instead of letting validation drop it to `auto`.
- Tests: `tests/test_policy_activities.py` `StoneTwoToSevenTest` (pick, fallback, migration).

### Workflows take the action lock at their first input

Owner 2026-12-13 ~21:35: "Yes, change the workflow engine to lock at first tap." Measured before
(18:00-19:05): floor_manager took the lock 258 times and tapped in 37, target_upgrade 58 / 1. Each
of those lock takes stopped the transmute pulse and the drone/Chain restore machinery for nothing.

- `core/tapper.py`: `set_lock_hook(fn)` runs first before every active input (`tap`,
  `send_input`, `path`), before the input and leave-mine hooks; its exceptions propagate (a
  BaseException passes `tap()`'s `except Exception`). `active_inputs()` counts active inputs of
  every thread.
- `features/workflows.py` `_run_workflow`: a scheduled top-level run with the lock free starts
  lock-free (`_lazy.run`). `_lock_at_input` (the hook) takes the lock at the run's first input,
  named for the workflow (`acquiring_for`, so floor_manager stays a hold decider). Busy -> the
  run ends "busy" without the input (retried as before, listed in `workflows_waiting`); paused ->
  "paused" (retried like busy, not listed); another active input since the run started -> the run
  starts over under the lock it now holds. A lock already held at the start still postpones at once.
- `state.workflow_lock_holder`: the workflow that holds the lock now. `workflows_running` is set
  during the lock-free checks too, so `transmute_hold._held_by_hold_decider` and the
  `prestige_running` belief read the holder instead (review P2/P3); `prestige_running` is the
  innermost run being `prestige` while any workflow holds the lock, so a prestige nested in
  `auto_prestige` still counts (CodeRabbit).
- A restart also clears the abandoned pass's `read_number` values, hits and defer
  (`_reset_defer`, CodeRabbit).
- Triggered queue runs (floor_manager wakes) run lock-free like scheduled ones; only a dashboard
  click takes the lock at the start (review P3).
- Unchanged: dashboard runs and reserved locks (`action_hold`) hold the lock from the start;
  `ignore_action_lock` never takes it; nested `call_workflow` runs inherit the outer run's state.
  Passive taps (transmute pulse, star catcher) are not counted as inputs.
- Tests: `tests/test_lock_at_input.py` (16), `test_transmute_hold` (lock-free decider).
- Unverified live: how often runs start over; the effect on pulse uptime.

### Star catch aim-ahead is a setting; the stream reports catch outcomes

- Automator 2026-12-13, after the owner switched gRPC input on (21:37): the catch aim-ahead
  (`features/catcher.py` `LEAD`, 0.20 s) was a constant fitted to adb's ~0.2 s tap latency, and gRPC
  taps land about 0.2 s sooner. New live setting `STAR_CATCH_LEAD_MS` (star stream card, default 200,
  0-1000) read at call time by the Stars bursts, the star stream and event flakes
  (`catcher.lead_s()`).
- Each ended star-stream track now logs an outcome: `caught` (tapped, not seen after its last tap),
  `missed` (still seen after it), `cut` (the stream reset: off the mine, no frame, blocked) or
  `untapped`. Every 5 minutes `[STREAM] catches (N min): ... catch rate X%; lead Y ms` sums the
  live tracks, the metric for tuning the lead. A catch animation still detected on the next set
  counts as missed (a proxy, like the retap count before).
- Verified: `tests/test_star_stream.py` (`CatchOutcomeTest`, the setting), test_star_catcher,
  test_registry, test_settings_patch_api, every test touching the catcher and event collection
  (665), the dashboard editor test. Not verified live; the default keeps today's behaviour.

### `STAR_PREFER_ZONE` `stone_2_6`: star tracking limited to floors 2-6

Owner 2026-12-13 ~21:35: "Add a star tracker target limited to 2-6 within stone and set it on."

- New choice `stone_2_6`: `floors.star_prefer` returns `StarPrefer((2, 6), strict=True)`. Inside
  2-6 the deepest star floor wins (as the plain zone choices do); a strict preference has no
  fallback, so `floors.pick_sign` answers None when no star floor is in 2-6 and the star claims
  (`star_park`, `star_follow`, `vein_spend`) step aside.
- `activities._park_allowed`: a remembered park outside a strict range is released (not kept,
  not returned to). Other choices keep their parks as before.
- Like the other explicit zones, it overrides `auto`'s target-vein zone; platinize keeps its own
  lowest-Stone preference.
- The strict range also holds for `STAR_SIGN`: a wanted sign outside 2-6 is not picked (review P3).
  A released park's views (`star_floor_active`, park flags) are cleared by
  `actuators/floor._sync_legacy` once a non-star claim wins.
- Tests: `tests/test_policy_activities.py` `StoneTwoToSixTest`.
- Local setting: `STAR_PREFER_ZONE` `stone` -> `stone_2_6` after the deploy.

### `PLENTY_FIRST`: the table's own vein-spend claim gives way too (live fix)

Live 2026-12-13 20:59, after #35: floor 60, Plenty 3629 and the Veinmorpher 3532 both in excess,
the switch on, and the table still answered "vein spend: the Veinmorpher is in excess" (the shadow
answered Plenty). #33 taught `activities.vein_spend` the switch, but the table builds its claims in
`facts._claims`, whose vein-spend placeholder did not know it; and `autofire._plenty_first` asked
only the available row, which stops at the destruct floor.

- `facts._plenty_first_claims`: with the switch on, a deep run whose order ranks Plenty and Plenty
  in excess or available, an excess Veinmorpher claims nothing (the delve claim can follow).
- `autofire._plenty_first` also counts Plenty in excess (excess rows fire on any floor).
- Both claims (`facts._plenty_first_claims`, `activities._plenty_first`) use
  `facts.plenty_fires_here`: Plenty in excess fires on any floor, merely available only below the
  destruct floor on an exact floor (or past it with mine holds and MINE_HOLDS_BOMB_MIN charges),
  never with resource bombs off or a "target ..." saving - the table's `_resource_eligible`;
  otherwise the excess Veinmorpher keeps its move (review P3, CodeRabbit).

Checks: `tests/test_plenty_first.py` (the floor-60 parity case, `test_no_vein_spend_claim_while_plenty_can_fire`
which fails without the claim fix, and an excess-past-the-destruct-floor case).

### Emulator gRPC mode for screenshots and input (opt-in, not enabled)

- Owner 2026-12-13: "Implement docs/GRPC_MODE.md." New `core/emu_grpc.py` (optional package
  `grpcio`, no `protobuf`: a small wire codec for the four messages used), a third capture method
  `SCREENSHOT_CAPTURE_METHOD=grpc` in `core/screen_cache.py`, and a new setting
  `INPUT_METHOD` = `adb` (default) | `grpc` below every input primitive of `core/tapper.py`. New
  setting `EMULATOR_GRPC_DISCOVERY_FILE` (adb section; empty = search the emulator's discovery
  directory). All three need a restart; WebUI help text added. Defaults are unchanged, so the live
  bot behaves as before.
- Gray stays identical: a gRPC frame is published as a PNG with an `sRGB` chunk, whose gray decode
  equals today's screencap gray on 100 % of pixels (127 recorded frames). PNG level 1 (~25 ms,
  ~200 KB). The brief's heartbeat check was replaced by an `exec_out` audit capture every 30 s:
  the heartbeat moved 6 -> 8 in ~4 min on this image. Failures fall back to `exec_out` / adb for
  the rest of the process; a failed gRPC press is never re-sent.
- Verified: `tests/test_emu_grpc.py` (new), gRPC cases in `tests/test_screen_cache.py` and
  `tests/test_tapper.py` (`GrpcInputTests`), plus test_screenshot_consumers, test_registry,
  test_config_safety, test_settings_patch_api (139 tests, saturn, `tools/run_tests.sh`). Codec
  bytes checked against protoc-generated classes. End to end against a throwaway AVD on saturn
  (`grpcsmoke`, `-grpc 8582 -grpc-use-token`, deleted afterwards): discovery, health check,
  capture (median 47 ms), color and gray identical to `adb exec-out screencap -p`, tap, swipe
  (opened the launcher's app drawer), `hold_until` and `path` over gRPC. Details in
  [GRPC_MODE.md](GRPC_MODE.md), "Implementation (2026-12-13)".
- Not verified: anything in the game (touch acceptance, scroll distances, edge and bottom-bar
  touches, the adb-fitted timings).
- Owner, same day: "grpcio is fine. Go ahead with restart." `grpcio` 1.86.0 is in the bot's
  `.venv`; the live emulator was relaunched with `-grpc 8554 -grpc-use-token` at 16:50 (coordinated
  with the automator). `restart-all` did not relaunch it at first (`emu kill` ignored, then qemu
  hung after a guest power-off; ended with `kill -KILL`), see docs/AUTOPLAY.md; the save survived.
  Bot down 16:44-16:51. A read-only gRPC status and frame call against the live emulator worked.
- CodeRabbit queue review (request 29647461, head 1d4827f, 3 minor): the audit interval and the
  start-up lift are now per device, and the doc names the stale-frame window between audits.
- DeepSeek review (PASS at 6c82999, four P3s, all fixed): `decode_status` also reads
  `platformConfig`; the switch to adb lifts only a finger that may be down, on the emulator it went
  down on; a test for a failed first DOWN; GRPC_MODE.md "Risks" no longer names the heartbeat or
  `protobuf`.
- CodeRabbit queue reviews of 6c82999, 5444d50 and 0508b59 (all minor/major fixed): the channel
  never uses an inherited `http_proxy` (`grpc.enable_http_proxy=0`); an up goes to the emulator its
  finger went down on, even if the active device changed (and a start-up lift elsewhere no longer
  forgets it); undecodable status or frame responses are call errors; discovery files are read only
  as regular files, non-blocking; `EMULATOR_GRPC_DISCOVERY_FILE` rejects NUL bytes; the audit
  interval restarts only after a successful audit, with captures on adb while one runs; the fake
  gRPC in the tests dispatches on the full service path.
- CodeRabbit (GitHub app) on the first head: a hold whose gRPC lift failed reported a successful
  release after the adb UP, though the emulator's touch slot stays held. The switch to adb now tries
  the gRPC lift three times and `hold_until` reports "failed" while a gRPC finger may still be down.
  Its other finding (a frozen guest's frame can look fresh between audits) is the documented gap: the
  emulator offers no per-frame freshness signal; the pending-audit change narrowed it.

### The legacy reverse shadow knows `PLENTY_FIRST` (coordinator)

Coordinator 2026-12-13: the legacy_bomb reverse shadow is the evidence R13 relies on, and
`tools/arbiter_journal.py --ready` counts its differences; without the switch every deep tick where
Plenty wins would be a false "differs".

- `floors.legacy_obs` reads `PLENTY_FIRST` at call time into `Obs.plenty_first`, only where the
  strategy's order ranks Plenty (`facts.plenty_ranked`), like the table.
- `bomb_policy.deep_value(..., plenty_first=True)` moves the Veinmorpher to just after Plenty in the
  flat deep order `deep_pick` reads for both stock levels, the same effect as `deep_order` per level.
- `legacy_autofire._plenty_wins`: with the switch on, a deep run and Plenty in excess or available,
  the Veinmorpher's star preference no longer sets the pick (the table's `_star_vein_row` gives way).

Checks: `tests/test_plenty_first.py` `LegacyParityTest` (four situations, switch on and off, table
and legacy agree; fails without the legacy change) and `LegacyObsTest`; `test_legacy_autofire`,
`test_arbiter`, `test_arbiter_cutover`, `test_star_parity`, `test_policy_autofire`,
`test_hold_stock_start`, `test_transmute_pulse`, `test_autoplay` pass.

### Founders and notices look without the action lock (owner)

Owner 2026-12-13: "What is taking a lock without making a tap? That should be considered a bug in all
instances I can think of here. (There is a time for prospective locks ... seeing the first frame of
a super star ... But watchers shouldn't.)" Founders took the action lock every 3 minutes and nearly
always logged "not present"; notices took it every 5 minutes and usually found nothing. Each take
stopped the transmute+pulse presses.

- `founders._try_run_with_lock`: the first scan runs on the shared (or own) screenshot without the
  lock. No bundle: it logs and returns. A bundle seen: it takes the lock, and the claim chain uses
  that scan as its first one (`_run_claim_chain(first=...)`), so a cycle makes the same scans as
  before. A follow-up after a claim goes straight to the chain.
- `notices._cycle`: the first detection runs without the lock. No notice: it ends there. A notice
  seen: it takes the lock and taps on that same frame. That is the cached frame, at most
  `NOTICES_SCREEN_REUSE_AGE_S` old, which the lock-first version also used. Every later notice is
  checked on a fresh frame.
- Not changed: workflows that hold the lock through a check (floor_manager, part of target_upgrade).
  They need the engine to take the lock at the first input, which needs the owner's agreement first.
  `docs/ARCHITECTURE_REMAINING_PLAN.md` R8/R9 have status lines.

Checks: `tests/test_founders.py` (a busy lock only postpones a seen bundle; a new no-lock case) and
`tests/test_notices.py` (the same) pass. Unverified in game.

### `PLENTY_FIRST`: the Bomb of Plenty before the Veinmorpher, one switch on the Home card (owner)

Owner 2026-12-13 ~20:30: "Repriorioritise bop over veinmorpher. Make simple way to switch." At the
time both stocks were in excess (Plenty 3602, Veinmorpher 2437) and the deep order's first entry,
the Veinmorpher in excess, took the slot ("value order: veinmorph excess -> veinmorph").

- New live setting `PLENTY_FIRST` (bombs section, `off` | `on`, default `off`), also on the dashboard
  Home card "Run settings" as "Plenty before Veinmorpher". Deep runs only; a prestige order is
  unchanged.
- `on`: `bomb_policy.deep_order(..., plenty_first=True)` moves each Veinmorpher entry to just after
  the Plenty entry of the same stock level (`plenty_before_vein`): Plenty in excess before the
  Veinmorpher in excess, Plenty available before the Veinmorpher available. An excess Veinmorpher
  still goes before a merely available Plenty.
- `on`, while Plenty is at least available: the Veinmorpher's own rows give way - the star floor
  preference row (`autofire._star_vein_row`), the vein-spend row (`_lower_rows`) and the vein-spend
  claim (`activities.vein_spend`, no floor move for the veins). transmute+pulse pulses the bomb the
  rows pick, so it pulses Plenty.
- Only where the strategy's order ranks Plenty (`facts.plenty_ranked`; deep, delve_stars). A preset
  without a Plenty entry (farm, and platinize with its generic `resource` rows) keeps its order and
  the Veinmorpher's rows (review P2s: farm fired neither bomb). Target farming and Grainbow hunting
  keep their own picks. The vein-spend claim checks Plenty's stock level only (it decides a floor
  move before the floor's own eligibility is known); the auto-fire rows check the full pick.
- The legacy reverse shadow (`legacy_autofire`) does not know the switch: with it on, its journal
  rows differ where Plenty now wins.

Checks: `tests/test_plenty_first.py` (new, 10), `test_policy_autofire`, `test_policy_activities`,
`test_policy_facts`, `test_arbiter`, `test_arbiter_cutover`, `test_registry` (golden regenerated:
the new key only), `test_settings_patch_api`, `test_settings_migration`, `test_strategy_replay`,
`test_legacy_autofire`, `test_star_parity` and the JS tests pass. Unverified in game.

### transmute+pulse: drones go back on at the interrupter's first input, not at its lock (owner)

Owner 19:10: "Turning on drones sometimes appears to happen *after* the interruption activity", then
"Definitely the broader one. workflows that do checks and often abort before taking actions share an
implementation, but they are distinct in most practical implications. They should be as
unobtrusive as possible." Log 19:00:06-19:00:17: event_collect ended, the worker paused the drones
again, two postponed floor_manager runs sat in `workflows_waiting`, the worker gave way to them and
switched the drones on itself, and floor_manager only retried 10 s later.

- `floors._acquire_hook` only stops the presses and marks the restore due; `floors._before_input`
  (new `core.tapper` input hook, before every `send_input` and `path`) runs it before the lock
  holder's first active input. The release hook drops a restore that never ran and wakes the
  worker (`transmute_hold.wake_resume`), so a check that ends without input leaves the drones
  paused and the presses resume at once.
- `transmute_hold.busy(waiters=False)` for the transmute+pulse presses (the step gate and the phase
  scheduler's pre-press check): a waiting workflow no longer stops them, since a press never holds
  the action lock. Setup and the re-pause still give way to waiters (`_repause` now checks `busy()`
  first).
- The worker no longer calls `_restore` on a yield; `transmute_hold.hold_active()` (pressing, or
  given way and not resumed or ended, `_yield_open`) replaces `pressing_recently` in the acquire
  hook and `restore_for_hold`, so the restore still covers a holder that arrives after the presses
  stopped.
- Star taps are unchanged: the star catcher never takes the action lock; its passive taps and the
  presses drop each other when another input went out after their frame, and the next press
  follows on a fresh frame 0.3 s later.

- Review fixes: `tapper.tap` runs the input hook before the leave-mine hook, and the input hook
  never runs inside the leave hook, so a holder whose first tap leaves the mine gets one restore
  and one toggle tap (P2: both restores read the toggle paused and tapped it twice). The
  given-way state expires `YIELD_OPEN_MAX_S` (30 s) after the last worker step that kept it (P3).
- CodeRabbit fixes: `resume_drones_for_leaving` consumes the due restore when it covers it
  (`restore_for_hold` via `_open_panel`, the leave hook), so the input hook cannot run a nested
  second restore under its taps; a hold that ends while drones / Chain are still paused and the
  wake is in its cooldown keeps `host.yielded`, so the retry fires once the cooldown has passed.
- PR #31 review P3s (accepted trade-offs of the one-click drone toggle): a missed resume tap
  right before leaving the mine, or a capture taken before the toggle redraws, is corrected on
  the next mine frame.

Checks: `tests/test_transmute_hold.py` (hook tests now drive `_before_input`; new no-input case;
press checks: a waiting workflow does not stop presses), `tests/test_transmute_pulse.py`
(yields do not restore; `InputHookTest` incl. a leave-box tap through `core.tapper` with a restore due, which fails on the first head; `YieldExpiryTest`), `test_hold_phase`, `test_inverted_hold`,
`test_drone_pause`, `test_autoplay`, `test_workflow_engine`, `test_workflow_safety` pass.
Unverified in game.

### transmute+pulse gives way without ending; target_upgrade skips idle runs (owner)

Owner 18:40, after "Transmute is on but pulse isn't applying. Why?": "this is intended to be an
ongoing state that temporarily yields to an interrupt. Do 1 and 2." The log 18:32-18:37 showed
29 presses in 5 min (of ~500 possible): every lock taker stopped the presses, and each stop
queued an urgent `floor_manager` run (27 in an hour) that interrupted the hold once more;
`target_upgrade` took the lock about once a minute although every target was done or waiting.

- **Yield is not an end** (`features/transmute_hold.py` `step`). When the worker leaves pressing
  because another feature has or wants the lock (`_YIELDS`), it no longer queues the floor check:
  the lock taker's acquire hook puts drones and Chain back, and the release hook wakes the resume
  transition. `host.step_why` keeps each step's reason (yields included; `_note` does not store
  them in `host.reason`). A Transmuter that runs out during the interruption still queues the
  check once when the worker next looks (`host.yielded`). Other stops are unchanged.
- **Idle target runs skip the lock** (`features/workflows.py` `_targets_idle`,
  `features/targets.py` `idle_reason`). A scheduled workflow made only of `target_upgrade` steps,
  none of which would act (bad step, queued behind another, done and not holding, yielding the
  floor while not holding it, a short veins/gems cost before its next look), returns `ok` before
  it takes the action lock and logs "skipped without the action lock" once per change. A
  challenge step, a held or armed target, or any other step type runs as before; a manual run
  always runs. The step's config and queue checks moved into `_target_cfg` / `_target_skip`.
- **Drone toggle: one click** (owner: "Remove the wait and recheck. If it failed it will be caught
  later"). Each side of an interruption was one tap on the right toggle (bomb panel already open)
  plus a 0.8 s settle and a verifying capture, median ~1 s. `drone_pause.TOGGLES["right"]` now has
  `"verify": False`: `fix_toggle` taps and returns True at once (log "tapped"). The re-pause records
  the look with `floors.note_drones_look` instead of a capture. A tap that did not land is caught on
  the hold worker's next frame (`_step` now calls `floors._note_drones` on every mine frame, so the
  drone gate re-pauses) or by the auto-fire check's fresh frame. The Chain and Cherry toggles still
  verify.
- Review P3s (PR #31): after a yield, if the hold has not resumed and drones / Chain are still
  flagged paused (the lock holder's restore did not land), the floor check is queued once, as
  before.

Checks: `tests/test_transmute_pulse.py` (YieldNoWakeTest, 5 new; UnverifiedDroneTapTest, 3 new), `tests/test_targets.py`
(IdleSkipTest, 6 new), `test_transmute_hold` (the busy-lock case now expects no wake; a setup test's toggle mock answers per toggle),
`test_workflow_engine`, `test_workflow_safety`, `test_challenges`, `test_veinmorph`,
`test_inverted_hold`, `test_hold_phase`, `test_hold_stock_start`, `test_drone_pause`,
`test_autoplay` and `test_prestige_safety` pass. Unverified in game.

### Suits follow the transmute+pulse pulse slot; new suit protocol `stars_bars` (owner)

Owner 17:35: "Make the switch honour whatever is in the pulse slot of a transmute+pulse build. Make
a new mode stars_bars. chain bomber + Void when plenty is engaged in either auto or pulse. Elixir
and star[burst] when no plenty."

- **Pulse slot.** The suit rows only knew the auto-fire bomb, so during a transmute+pulse hold (the
  Transmuter in the slot) `stars_gold` had no row and left the suits as they were.
  `floors._hold_seen` now keeps the published hand (not just "a hand"); `floors.hold_pulse()` gives
  the press-style hand bomb while `hold_running()` holds. It reaches the suit rows two ways:
  `facts.live(pulse_bomb=...)` from the auto-fire step's suit block, and the arbiter's table facts
  through the new belief `hold_pulse`. New `Facts.plenty_engaged` (`plenty_firing` or pulsed Plenty)
  and `veinmorph_engaged` (`veinmorph_in_use` or pulsed Veinmorpher) back the `plenty_in_use` and
  `veinmorph_in_use` rows, so every protocol's Plenty and Veinmorpher rows honour it (no shipped
  protocol has a `transmuter_in_use` row). With `stars_gold`, a pulsed Veinmorpher now
  wears Void + Elixir, and a pulsed Plenty wears Chain Bomber + Midas.
- **`stars_bars`** in `strategies.SUIT_PROTOCOLS`: `plenty_in_use` -> Chain Bomber + Void, `always`
  -> Elixir + Starburst for any known slot (`off` included; an unknown slot leaves the suits, review
  P2). It is a new choice of the strategy field `drones.protocol`; no store version
  change. A golden clear wears the Plenty pair (chain_clear).
- Unchanged: the guards (paused, guessed floor, Grainbow hunting, `drones.switching` off), the
  75 s hold / 120 s interval / back-off in `drone_suits.settle`, the one suit decision per
  auto-fire step.

Checks: `tests/test_suits_pulse.py` (new, 13 cases), and `test_drone_suits`,
`test_policy_chain_drones`, `test_policy_facts`, `test_drone_pause`, `test_strategy_*`,
`test_hold_stock_start`, `test_transmute_pulse`, `test_arbiter`, `test_arbiter_cutover`,
`test_policy_autofire`, `test_autoplay`, `test_prestige_safety` and
`tests/test_dashboard_strategy.cjs` pass. Unverified in game. Whether Starburst is owned is
unchecked (not owned on 2026-12-10).

### `transmute+pulse`: the inverted hold's new name, and auto-fire of the pulsed bomb when the Transmuter runs out (owner)

Owner 16:55: "rename the inverted pulse mode (transmute auto + pulsed bop/vein) to transmute+pulse.
Also, that mode should immediately switch to auto of the pulsed bomb when transmute runs out."
Before, the worker logged `stopped: Transmuter empty` and the slot stayed on the empty Transmuter
until the next scheduled floor check happened to pick another bomb (16:24:54 -> 16:25:05 on
floor 5, 11 s with nothing auto-firing).

- **Name.** `hold_bands.LABELS` / `ALIASES` with `canon()` (settings -> internal id) and `label()`
  (id -> name). The code keeps the id `inverted`; `parse`, `effective`, `floors.transmute_hold_on`
  and `transmute_hold.mode` accept both names. The registry choice for `TRANSMUTE_HOLD` and the hints
  of `TRANSMUTE_HOLD_BANDS`, `_HAND_BOMB` and `_HAND_TIMING` say `transmute+pulse`.
  `user_overrides.normalize_user_settings` rewrites a saved `inverted` (master or band text) to the
  new name; without it, validation would drop the master to off. Visible text renamed: the
  `[DECIDE]` reason (`transmute+pulse: the Transmuter on auto-fire, ...`), the
  `[TRANSMUTE_HOLD] transmute+pulse: ...` lines, the status tag (`transmute+pulse:plenty@phase+60`)
  and the Chain reasons. Anything that greps the old log text must use the new one.
- **Pulsed bomb on auto-fire.** New table row `autofire._pulsed_on_auto` inside the hold rows: on
  a transmute+pulse floor where the Transmuter is known and short (`hold_bands.stocked`: below
  `stocks.start`, any charge while the hold runs), the bomb the hold pulses
  (`hold_bands.pulsed_bomb`, split out of `inverted_hand`) goes on auto-fire, reason
  `transmute+pulse: the Transmuter is short (N charges), <bomb> on auto-fire (picked <pick>)`. When
  the rows already picked that bomb, their reason stays. An unread Transmuter changes nothing. The
  legacy shadow's row (`bomb_policy.transmute_hold_pick`) does the same.
- **At once.** The worker's leave-pressing edge with `host.reason == "Transmuter empty"` queues the
  urgent floor_manager check every time, also when it put drones back itself and inside
  `WAKE_COOLDOWN_S` (log: `... queued (the Transmuter is empty: the pulsed bomb goes on
  auto-fire)`). Once per edge: the switch takes the Transmuter off the slot, so pressing cannot
  resume until the Transmuter has `stocks.start` again.

Checks: `tests/test_transmute_pulse.py` (new, 17 cases: names, load rewrite, the table and legacy
rows, the worker wake) and the renamed expectations in `test_inverted_hold`, `test_transmute_hold`,
`test_hold_stock_start` and `test_settings_patch_api`. `test_policy_autofire`, `test_arbiter`,
`test_arbiter_cutover`, `test_autoplay`, `test_prestige_safety`, `test_registry`, `test_hold_phase`,
`test_settings_migration`, `test_drone_pause`, `test_legacy_autofire` and `test_strategy_replay`
pass. Unverified in game until deployed; the live `TRANSMUTE_HOLD_BANDS` (`60:long,1:inverted`) is
rewritten to `60:long,1:transmute+pulse` on the first load.

### The transmute hold respects `stocks.start` (owner)

Live 16:25 on floor 5 (band `1:inverted`, hand bomb auto): right after `[TRANSMUTE_HOLD] stopped:
Transmuter empty`, the next decision re-armed the inverted hold with 11 Transmuter charges ("picked
veinmorph; 11 / 2319 charges"), and the owner saw it start on 30. The hold rows checked only "has
charges" (`inverted_hand` and `_hold_applies` for long / pulse / alternate), so a bomb refilling
from 0 re-armed the hold at once, although `stocks.start` (300 since 16:23) is the threshold every
other bomb needs to begin. The owner asked that the hold respect it.

- `hold_bands.stocked(count, start, running)`: a hold bomb needs `start` charges to begin, any
  charge while the hold runs. That matches `facts.stock_level`'s "available" level, so a running
  hold still spends its stock down to 0.
- "Runs" is the new belief `hold_running` (`floors.hold_running()`): the last published decision
  carried a hold hand, at most 90 s ago (`HOLD_RUNNING_MAX_AGE_S`, the worker's `HAND_MAX_AGE_S`).
  It is its own record (`floors._hold_seen`), set only when a decision is published and cleared by
  a prestige, so one check that publishes no decision (which clears `last_decision`) does not end
  a hold running below `stocks.start` (review round 2 P3). Review P3 on the first version: the slot bomb alone is no proof,
  because Plenty in the slot is also the ordinary resource bomb, so the long modes could have begun
  on a short Transmuter. `Facts.hold_running` carries it to the table.
- `inverted_hand` checks the Transmuter and the hand bomb with it (`start` and `running` default to
  0 and False, so the old any-charge answer stays for callers without them); the live table
  (`policy/autofire.py`) passes `f.stocks.start` and `f.hold_running`, and `_hold_applies` checks
  both stocks the same way for the Plenty-slot modes.
- The legacy chain's row (`bomb_policy.transmute_hold_pick`, the reverse shadow) gets the same
  check through `Obs.stocks_start` (from `BOMB_EXCESS_START`) and `Obs.hold_running` (the same
  `floors.hold_running()`, read before this check decides, as the snapshot is), so the journal keeps
  agreeing.

Checks: `tests/test_hold_stock_start.py` (new, 14 cases: the live case, begin from start, keep
running below it, the hand bomb, the long modes, the slot bomb alone is not "running", the legacy
row, and `floors`' own record through `_decide_bomb`: set by a hold decision, kept over a skipped
check up to the age limit, ended by a decision without a hand and by a prestige) and `test_inverted_hold`,
`test_transmute_hold`, `test_policy_autofire`, `test_arbiter`, `test_arbiter_cutover`,
`test_prestige_safety`, `test_autoplay` pass. Unverified in game until deployed.

### Bomb stock buffers set to 300 (owner, local config only)

The owner asked (16:23) for 300 as the buffer on both bomb-count thresholds: below 300 a bomb counts
as empty unless it is already firing, and auto-fire on excess stays on until 300 below the excess
count. Two live settings, applied through `/api/config/settings/patch` with no restart (the dashboard
logged `stocks.start: 100 -> 300` and `stocks.band: 100 -> 300`). No code change.

| File | Key | Old | New |
|---|---|---|---|
| `config/user_settings.json` | `stocks.start` (`BOMB_EXCESS_START`) | 100 (default) | 300 |
| `config/user_settings.json` | `stocks.band` (`BOMB_EXCESS_RANGE`) | 100 (default) | 300 |

`stocks.excess` stays 2000, so excess auto-fire now runs from 2000 down to 1700. A bomb already
firing below 300 (the inverted hold's Veinmorpher press was at 40 charges) keeps going to 0. Backup:
`~/scratch/obs/user_settings.json.bak-*-stocks300`.

### Audit fixes B1-B8 on the phase redesign (branch `fix/audit-bugs`)

An independent architecture audit of `saturn-autoplay` at `c9d9d02` found five behaviour defects and
three structural ones in the merged phases; this PR fixes those eight (the audit's B6, the dead
reverse shadows and the legacy star code, belongs to the separate cleanup PR). Each fix is its own
commit with one test that fails on `c9d9d02` and passes after; nothing else changes and the prestige
path is untouched.

- **B1 (`57e8f04`), Exp floor after the guards.** `arbiter.decide` re-applied
  `bp.exp_floor_block(..., unknown_blocks=True)` after the guard chain, so a decision the guards had
  already resolved (a Transmuter on a depleted Exp, say) could be replaced by the buff row. The tail
  is gone; `guards.exp_floor_limit(f)` is the one limit (`EXP_MIN_FLOOR` or the preset's
  `bombs.exp.min_floor`) and guard 7 and the buff row use it. Decision (coordinator): on an unknown
  floor the table's own rule stands (guard 1 keeps the applied bomb, no forced switch); the deleted
  tail was the only place that guessed otherwise.
- **B2 (`38a1ab0`), one suit decision per step.** `_step_exp_autofire` ran its own
  `drone_suits.settle`/`protocol_decision` after `manage_autofire` had already decided, so a step
  could settle twice and the interim pair could override the protocol. The step now only runs the
  interim `manage_pair` while `SUIT_PROTOCOL_ACTUATE` is off; `manage_autofire`'s settle passes the
  urgent flag (golden clear).
- **B3 (`afdd241`, `REVIEW-N1`), claim memory only after an applied claim.** Three places wrote the
  memory for a claim that was not applied: `actuators.floor` before the auto switch,
  `workflows._step_star_floor`, and `arbiter.shadow_star`. The floor actuator is the only writer
  now, and it remembers the delve claim only after an accepted queue or standing hold. The Opus
  review found a third writer still live, `arbiter.shadow_check` (it runs after the star step and
  recomputes the claims without the memory), which stored a delve claim on exactly the paused or
  resumed tick B3 is about; that call is gone too, so a journal pass can neither store an unapplied
  claim nor extend a contract hold.
- **B4 (`2e93c1a`, corrected in `REVIEW-N3`), guard 7 before the hold rows.** With Exp picked below
  the floor limit, the transmute-hold and buff rows fired on the Exp pick and guard 7's substitute
  ran after them, so the inverted band lost its hand press. Guard 7's own substitute (Veinmorpher
  when its row qualifies, else the resource bomb, else off - the owner's rule, unchanged) is now
  computed before the hold rows, which then reshape it and `hand()` follows it.
  `guards.exp_floor_blocks(f, bomb)` is the shared trigger and `guards.exp_floor_substitute` the one
  substitute. The first version of this fix re-ran the order without the Exp entries instead, which
  changed the substitute to `off` in the prestige presets (no live effect: the deep order drops Exp
  below the limit itself); the review caught it and the parity test below pins every preset.
- **B5 (`d6ceedc`), the suit facts see the farm pulse.** Plan 11.2 defines Plenty in use as the slot
  read plus the farm pulse, and `facts.build` implemented that, but `facts.live` (the builder behind
  the chain/drone/suit tables the floor check actuates) accepted only `applied == "plenty"`. During
  a pulse the suit rows never saw Plenty. `facts.plenty_in_use` is the one definition; the floor
  check passes `target_veins` with the target floor.
- **B7 (`d5e7068`, `3db05d5`, corrected in `REVIEW-N2`), `floor_auto._blocked` is a pure read.** The
  predicate published the saved target hold as a floor claim through
  `targets.restore_after_restart()`; it ran three times per check and once per arbiter journal
  entry, from whichever thread read it. The restore is now `restore_target_once()`, called from
  `check_once` and, first of all, from the top of `workflows._step_star_floor` before its snapshot: a
  fresh process reads `_blocked()` as "waiting for the first floor claim" for the whole
  `BOOT_CLAIM_WAIT_S`, so `check_once` never reached its call and the first claim after a restart was
  `climb` with Auto on (the 2026-12-03 21:25 symptom). A trip or the owner's pause defers it and does
  not latch it. `test_targets`' restart test calls the restore explicitly, and its cold-start test
  starts the start-up timer.
- **B8 (`81b7bf6`), one source each for the delve hold and the prestige rule.** The 45 s hold was in
  three places (the claim's expiry, `_queue_delve`'s `floor_hold_until` and its landed-jump
  tolerance) while `Params.delve_hold_s` stopped at the claim. `Claim.hold_s` carries it (and
  `to_json` keeps it), the actuator holds for that length and scales the tolerance, and
  `beliefs.build` reads `activities.DEFAULT_DELVE_HOLD_S`. `facts.is_prestige` replaces
  `Facts.prestige`'s `in (level, xp)` and `build`'s `!= never`; identical for every valid rule, but a
  fourth rule would have split them.
- **Review follow-up (N1-N4, Opus review of `5201801`).** N1: `arbiter.shadow_check` no longer
  remembers the claim (`test_arbiter.ClaimMemoryTest.test_shadow_check_does_not_remember_in_either_mode`,
  cutover and shadow mode). N2: the restart restore moved to the star step and the start-up path is
  tested with `_started_ts` set
  (`test_targets.TargetFlowTest.test_a_fresh_start_holds_the_target_before_the_first_claim`), and a
  trip or pause no longer latches it (`test_floor_auto`). N3: guard 7's substitute is the owner's
  rule again, moved only in position
  (`test_policy_autofire.PresetGuard7ParityTest`: every preset against the base ordering, below and
  above `EXP_MIN_FLOOR`, the resources-available / Plenty-in-excess / Veinmorpher / star-park cases),
  and the inverted-band press
  (`test_inverted_hold.TableInvertedTest.test_guard_7_substitute_runs_before_the_hold`). N4: the
  claims above. B8 nits: the `f` rebinding in `arbiter.decide` is `table_facts`, and the stale module
  docstrings of `activities`, `arbiter`, `actuators/floor` and `facts` (D11) are corrected.
- **CodeRabbit review of `9c40d9a` (merge of `main`), three findings.** (1) The one-time restore
  latched before `targets.restore_after_restart()` ran, and that function publishes nothing while
  another activity's claim owns the floor, so a restart with a live star/delve claim lost the saved
  target hold until the target step's own tick (`floor_auto.restore_target_once` returned True and
  never retried; the base retried on every check). `restore_after_restart` now reports whether it
  settled (published, or nothing to publish) and a claim-blocked restore stays pending; the latch is
  taken only then (`test_targets.TargetFlowTest.test_a_restore_blocked_by_another_claim_is_retried`:
  the first star step publishes nothing and latches nothing, the next one after the claim ends
  publishes the `target_farm` hold). (2) The guard-7 parity test's star-park case passed
  `star_floor_active`/`parked_floor` to a `make()` that ignores them, so it compared value order
  twice; the beliefs are set after `make()` and the test asserts `facts.build` selects `star_park`
  before comparing. (3) The open-items note named `check_once` as the first publisher of the
  restored hold; it names the star step's restore before its snapshot and the boot-wait
  `"blocked"` answer instead.
- Checks: the new tests in `test_arbiter`, `test_arbiter_cutover`, `test_autoplay`,
  `test_floor_actuator`, `test_floor_auto`, `test_inverted_hold`, `test_policy_activities`,
  `test_policy_autofire`, `test_policy_facts` and `test_targets` (each verified failing on `c9d9d02`),
  and 1090 tests over 25 affected modules OK after merging `main`. Not deployed; no live behaviour
  observed yet.

### Branches: `saturn-autoplay` merged into `main`; the bot runs from `main`

- Owner 2026-12-13: "Merge saturn autoplay into main and adjust any relevant documentation. Move to
  main." `fork/main` was an ancestor of `fork/saturn-autoplay` (945 commits behind), so `main` was
  fast-forwarded to it; no merge commit. The live checkout `~/repos/Idle-Obelisk-Miner-Bot` now runs
  local branch `main` tracking `fork/main` (it was `smart-craft-early-game` tracking
  `fork/saturn-autoplay`). Open PRs #22 and #23 were retargeted to `main`. `saturn-autoplay` is kept
  as it was (not deleted) and is no longer pushed to.
- Docs: AGENTS.md (the push branch), docs/AUTOPLAY.md ("Where the code lives", the watcher),
  docs/ARCHITECTURE_IMPLEMENTATION_PLAN.md (branch base, deploy note) and
  docs/ARCHITECTURE_REMAINING_PLAN.md. Historical mentions of `saturn-autoplay` stay as they are.

### Stars: re-read the signs right after a rotation, seen on the HUD

- Owner 2026-12-13 ("Implement your suggestion"): the game rotates the zodiac signs every ~10 min
  ("Next Online Star Rotation" in the Stars menu), and the bot re-read the panel only every
  SIGN_RECHECK_S (600 s), so it could sit up to 10 min on a floor that no longer had the wanted sign
  (12:21-12:32 on floor 39 while Virgo was on 58/12).
- Change, passive (no menu visit, owner preference): parked on an exactly read star floor, the HUD
  box beside the telescope shows that floor's sign glyph. `floors.note_hud_sign` remembers it after
  parking and marks a rotation once ROTATION_FRAMES (2) distinct frames show the box gone or another
  glyph (TM_CCOEFF_NORMED < 0.7). `workflows._star_signs_due` feeds it the shared `game_scr` frame (no
  capture) while a star claim holds the parked floor, and makes the panel read due at once (at least
  SIGN_ROTATION_MIN_S 30 s after the last look). A fresh panel read restarts the memory.
- Review r1 (Sonnet, PASS with P3s; `game_scr` refreshes only every 15-45 s): the star stream now
  feeds every frame (~0.43 s) to `floors.offer_hud_frame`, which queues an urgent floor check on the
  first frame that marks a rotation; two agreeing frames set the reference (an overlay cannot); only a
  successful panel read clears the mark (a read blocked by a pause happens later).
- Unverified in game: that the box disappears or changes glyph at a rotation rests on one frame of
  the box (12:36) and the panel reads; the first live rotation confirms it (look for "rotation seen
  on the HUD" followed by a panel read).
- Checks: new tests/test_sign_rotation.py (frame `tests/data/targets/mine_hud_virgo_floor12.png`),
  test_star_parity, test_zodiac, test_autoplay, test_star_stream.

### Auto-fire check: the previous decision stays readable while a check runs

- **Problem:** the inverted hold logged "stopped: the decision names no
  auto-fire slot" at every floor check (offset sweep, 2026-12-13, about every
  30 s, ~2 s each, ~7 % of pressing). `manage_autofire` cleared
  `last_decision` at its start (review follow-up 1, M3) and published the new
  one ~2 s later, after the screenshot and panel reads.
- **Change:**
  - `manage_autofire` keeps the previous decision during the check (now
    `_manage_autofire`) and replaces it in one assignment.
  - A check that ends without a decision of its own (an early return, a
    decide failure, an exception) clears it at its end, so M3's guarantee
    holds: no stale decision or timestamp outlives a check.
  - `_settled` records only this check's decision.
  - The switch log's "charges None" for a non-"early" pick now shows the
    switched-to bomb's last-read count. Counts are read only for "early";
    this was not a read failure.
- **Tests:** in `test_arbiter_cutover`:
  - the previous decision is readable mid-check, and cleared at the end of a
    check without one (fails on the old code);
  - an exception clears it;
  - the M3 test is unchanged and passes.
- **Review (Sonnet, three P3):**
  - the `off_reason` docstring now describes the kept decision;
  - the switch line's text is built by `_switch_why`, with a test of the
    last-read count;
  - a test that `_settled` records only this check's decision.

### Live settings: the inverted transmute hold is on again (owner request)

- Owner 2026-12-13 14:15: "Switch on the mode that does the auto bomb and manual
  click with a transmute and bop/vein pulse and the 60ms after auto target." That is the
  inverted hold (`docs/INVERTED_HOLD.md`) with phase timing.
- Local `config/user_settings.json` `transmute_hold`, applied live through
  `/api/config/settings/patch` and saved: `TRANSMUTE_HOLD_BANDS` "" -> **60:long,1:inverted**,
  `TRANSMUTE_HOLD_HAND_BOMB` plenty -> **auto** (the Veinmorpher where its row picks it, else
  Plenty), `TRANSMUTE_HOLD_HAND_TIMING` mark -> **phase**. `TRANSMUTE_HOLD_PHASE_OFFSET_MS` stays
  **60**, period 600 ms, latency 235 ms. `TRANSMUTE_HOLD` stays `long`: it is the master switch
  and the bands pick the mode per floor (long from 60, inverted from 1), so the deep behaviour is
  unchanged and the low floors get the hand pulse. No restart (all are `LIVE_KEYS`); the bot kept
  running.
- Verified in `bot.log`: the three `[SETTINGS]` lines at 14:18:25; `[DECIDE] ... transmute hold
  inverted: the Transmuter on auto-fire, plenty pressed`; `[TRANSMUTE_HOLD] inverted: pressing
  Plenty (slow) while the Transmuter auto-fires` at 14:19:10. Current floor 4 (star follow), so the
  hand bomb is Plenty there; the Veinmorpher hand needs a Veinmorpher pick.
- Verified further: the 14:23:34 5-minute summary has 159 hand presses, **all 159 on phase**, 2 clears
  seen, latency 235 ms, period 600 ms, cycle 0.65 s average; counts plenty 3379 -> 3436, transmuter
  3491 -> 3195. (The summary line still prints the master switch name `long:`; the presses are the
  inverted band's.)
- Not yet verified: the phase bar read across a whole run and the Veinmorpher hand path.

### Stars: the Virgo sign glyph is labelled (owner: Virgo on floor 58)

- The owner reported Virgo on floor 58; the 12:21 panel read saved its icon as unknown
  (`temp/zodiac_unknown/f058_*`, a brown "m" whose last stroke curls back left), now
  `images/floors/signs/virgo.png`. It is distinct from the Scorpio crop (dark, tail down-right), which
  confirms the 07:03 Scorpio label. 11 of 12 signs are labelled (Pisces is not seen yet). STAR_SIGN set
  to virgo (owner).

### Audit cleanup: dead shadows, the old star step and the legacy floor owner deleted (behaviour-neutral, PR #23)

- Problem: the 2026-12-13 architecture audit (triton
  `~/scratch/obelisk-arch-audit-20261213.md`) found code that no live path reads
  or that can never agree with the actuated tables, so reading it misleads and
  every change pays to keep it passing:
  - **B6, reverse shadows that cannot agree.** The 4c Chain and drone mirrors
    (`floors.drones_wanted`, `chain_wanted`, `chain_floor`, the
    `_sign_checked_floor`/`_tele_misses` block of `manage_autofire`) read a
    retired setting or predate owner decision f, so they journaled a difference
    on every check.
  - **D5, the old star step.** `floors.manage_star_floor` and its helpers
    (`_star_buff_park`, `_hold_floor`, `_move_to_deepest_sign`, `_off_park`,
    `deep_run`, `pets_mode`, `happybot_mode`, `chain_kept_running`,
    `_resource_rest`) had no production caller since phase 4b, which moved the
    floor decision to activity claims and `features/actuators/floor.py`.
  - **D6, the arbiter's legacy floor-owner model.** `intents_from`, `priority`,
    `PRIORITY`, `CONTRACT_HOLD_BEATS_STAR`, `GUARD_SUSPENDERS`,
    `STAR_BLOCKERS`, `compare_star`, the `STAR_HELD`/`STAR_AUTO` labels,
    `Decision.floor_owner/desired_floor/floor_guard/star_move` and
    `legacy_owner`/`_CLAIM_OWNER`. Its guard label compared the claim with
    itself, so it agreed by construction and nothing outside the journal read
    it.
  - **D11, stale descriptions.** Phase 4a/4b-era docstrings in
    `features/policy/activities.py`, `features/policy/facts.py`,
    `features/actuators/floor.py`, `features/arbiter.py` and
    `features/transmute_hold.py` described the old shadow; the status table's
    phase rows now carry the real merge dates.
- Change: one behaviour-neutral cleanup. `arbiter.decide(beliefs, now,
  claim_memory=None)` journals only what is actuated or measured: the bomb and
  its background hand, the Chain, drone mode, suit pair, right toggle and
  mine-hold answers, the activity `claim`/`claims`/`claim_error` and the
  reverse-shadow `legacy_bomb`/`legacy_bomb_in`/`legacy_because` (kept: only a
  prestige run can judge it). `compare()` diffs against the applied answers
  only. The reverse-shadow owner map, the star-move permission and the
  contract-vs-star arbitration are gone. `_step_star_floor` calls `decide`
  directly. The dashboard "Why?" card shows the claim (activity, floor,
  expiry) instead of a floor owner and an intents list; `decision.claims` is a
  list of activity names and only the winning `decision.claim` carries a
  floor, an expiry and a reason, so the winner renders these and the other
  claiming activities are listed by name. `features/floors.py`
  2936 -> 2560 lines, `features/arbiter.py` 720 -> 518; the D4 file split
  itself is still open (out of scope here).
- Old journals still replay: `tools/strategy_replay.py` keeps a private
  `_owner_from_guard()` (the deleted `legacy_owner` mapping) and
  `CLAIM_LEGACY_OWNER`, and `tools/arbiter_journal.py` reads both the new
  `claims` list and the old `intents`. `features/report.py` keeps the
  `_DIFF_KIND` names for records written before this change.
- Kept on purpose: the prestige reverse shadow (`features/policy/
  legacy_autofire.py`, `buy.legacy_buy`), the prestige gate and interlock, the
  workflow condition `pets_mode` (a saved-workflow condition kind, now read
  from the strategy's `buy.craft_buy_before_prestige`) and the actuator's
  legacy flag views (A3/A4 stay as the audit's remaining items). The review
  date for whatever still cannot be judged is 2027-01-15
  ([ARCHITECTURE_IMPLEMENTATION_PLAN.md](ARCHITECTURE_IMPLEMENTATION_PLAN.md)
  section 11.8).
- Review fixes (Sonnet, 2026-12-13): the table-error path keeps its
  pre-cutover answers through `floors._table_fallback` (Chain on the strategy's
  `chain.run_floor`, `chain.always_running` first on an exact or guessed floor,
  rainbow pause mode, right toggle left alone; the deleted
  test is back as `test_a_table_error_keeps_the_chain_run_floor_and_pause_off`),
  and the deleted Grainbow intent's 120 s deadline is back as
  `arbiter.GRAINBOW_HOLD_S` on the pause-mode override
  (`test_the_paused_rainbow_hold_expires_after_its_120_s`). The
  `test_inverted_hold` fixtures set the strategy's Chain run floor instead of
  the ignored `chain_floor` cfg key. `tools/arbiter_journal.py` now reads
  `claims` as activity names (CodeRabbit review: new records carry
  `claims: ["delve"]`, not claim dicts, so the contract jump, Grainbow and
  target farming counts would have stayed zero with the old reader;
  `test_new_records_name_their_claims_as_activity_strings`).
- Merged the base again after PR #22 (the audit's B1-B8 fixes, `452b341`)
  landed, resolving six conflicts (four `features/` docstrings, the arbiter's
  `shadow_star`, a plan section and `test_floor_actuator`). The merge keeps
  #22's contracts (`guards.exp_floor_limit`/`exp_floor_blocks`/
  `exp_floor_substitute`, `facts.is_prestige`/`plenty_in_use`,
  `Claim.hold_s`, `floor_auto.restore_target_once` at the top of the star
  step, the claim memory written only by the floor actuator) and this PR's
  deletions. Both sides reached the same place on B3, so `shadow_star` and
  the star step remember nothing and `shadow_check` still does not. Two #22
  tests were written against the deleted `intents_from` and the removed
  cutover switch: `test_arbiter.ClaimMemoryTest.
  test_shadow_check_does_not_remember_in_either_mode` became
  `test_shadow_check_does_not_remember` (one path, no legacy owner) and
  `test_autoplay` dropped its `arbiter.intents_from` patch. A stray
  `||||||| e11844b` marker left in this file by an earlier merge is removed.
- Checks: two batches over the modules that import the touched code: 26
  modules, 720 tests OK, then `test_econ`, `test_buff_zone`,
  `test_arbiter_cutover`, `test_arbiter`, `test_challenges`, `test_autoplay`,
  `test_config_safety`, `test_policy_autofire`, `test_prestige_hold`,
  `test_mine_holds`, `test_veinmorph`, `test_zodiac`, `test_smart_craft`,
  `test_policy_buy`, `test_star_catcher`, `test_prestige_safety`,
  `test_screenshot_consumers`, `test_strategy_adapter`, `test_items`,
  `test_verified_taps`, `test_floor_actuator`, `test_emulator_restart`,
  `test_detect_floor`, `test_inverted_hold` (872 tests OK, 1 skipped), each
  single-module run as needed while fixing (all OK). CI on the exact head is
  the authority. JS: the whole dashboard suite, 78 tests (new:
  `test_dashboard_shell.cjs` renders the Why? panel for a settled claim, a
  free open-ended claim and no claim). Old-journal path on a real copy
  (`~/obelisk-journal/2026-12-12c`, 402 records, 2026-12-12 pre-cleanup
  shape): `tools/arbiter_journal.py` summarises it (402 checks, 88 with a
  difference) and `tools/strategy_replay.py` replays 227 auto-fire records
  (217 table == arbiter) and keeps the `legacy_owner` comparison (226 claims,
  164 agree). Nothing here was run in the live bot, and the branch is not
  deployed on its own.

### Screenshots: review follow-ups for the decoded-frame cache (PR #19)

- One helper `_frame_age` for the freshness and future-timestamp check, used by both
  `_read_cached` and `_cached_data` (it was duplicated; behaviour unchanged).
- Comment on the cache's invariant: every slot write goes through `capture_screen`'s staging file
  and `os.replace` (nothing else writes `temp/<slot>.png`, checked); an in-place rewrite keeping
  inode, size and mtime_ns would be served the old decode.
- Checks: new direct test `test_frame_age_boundaries` (just inside and beyond the 0.05 s future
  tolerance, age == max_age, max_age 0, clamped negative age; fails if expiry becomes `<=` or the
  tolerance widens); test_screen_cache, test_screenshot_consumers (51 tests, including the timestamp tolerance
  and expiry tests for both paths).

### gRPC mode brief: review against the emulator (docs only)

- Problem: `docs/GRPC_MODE.md` had four claims that the emulator or the code contradict, and it
  left out costs and failure cases that decide the design.
- Corrected:
  - The token of `-grpc-use-token` is a random value per launch in the discovery file
    (`grpc.token`), not the console auth token. With the flag the port binds loopback only.
  - Gray frames do not differ "by 1 level": today's gray (screencap PNG with an `sRGB` chunk decoded
    as grayscale) differs from `cvtColor` on 80 % of the pixels by up to 32 levels.
  - Input does not go through one place: `core/tapper.py` calls adb at five sites, and
    `passive_tap` bypasses `send_input`.
  - The PNG encode cannot be skipped for quiet slots (slot file, flight recorder and dashboard need
    it); it costs 15 to 29 ms, so a gRPC capture is about 22 to 36 ms end to end, not 7 ms.
- Added: section "Verified Emulator Facts" (auth, discovery file and its loss on a long-running
  emulator, the 4 MB grpcio message limit, frame metadata, color and gray parity numbers, input
  semantics), endpoint and token from the discovery file instead of an address setting
  (`EMULATOR_GRPC_DISCOVERY_FILE`), a guest heartbeat check against stale frames, the rule that a
  failed gRPC press is never re-sent over adb, the list of timing constants fitted to adb, an offline
  step 0 that decides the gray function, and the open decisions.
- Checks: emulator 37.3.10 on saturn with a throwaway AVD (`-grpc 8582 -grpc-use-token`), deleted
  afterwards; a real mine frame for the gray and encode numbers; the live emulator only through its
  log, its process arguments and `settings get secure navigation_mode`. Scripts in
  `~/tmp/grpc-review/` on saturn.
- Not verified: anything in the game (the throwaway AVD has no game), color parity on game screens,
  whether an adb UP after a gRPC touch-down reaches the app as UP or CANCEL.

### Screenshots: decoded-frame cache for cached reads; gRPC mode brief

- Problem: every cached read (`get_cached_screen`, `get_latest_cached_screen`,
  `get_screen(force=False)`) decoded the slot's PNG again, ~19 ms at 900 x 1600 on saturn,
  although the file had not changed since the capture that decoded it.
- Change: `core/screen_cache.py` keeps the decoded image per slot file and colour mode, valid while
  the file's inode, mtime (ns) and size are unchanged. Captures seed it (identity taken from the
  staging file before the atomic rename, so it can only match the file this capture published).
  Callers get copies. Age and future-timestamp checks run before the lookup as before. LRU bound of
  12 entries (at most ~50 MB of color frames). Cache hit: 0.07 ms gray, 0.18 ms color.
- `docs/GRPC_MODE.md`: brief for an opt-in emulator gRPC backend (capture method `grpc`,
  `INPUT_METHOD`), with adb as default and fallback. Not built.
- Checks: 6 new tests in `tests/test_screen_cache.py` (decode once per mode, capture seeds the
  cache, same-size in-place rewrite and new captures miss, corruption after a cached decode is
  still caught, copies are independent, age limit on a hit, LRU bound). Deliberately breaking the
  identity check or the copies makes them fail. All 15 test files that use `screen_cache` pass
  (539 tests). Not yet observed in the live bot.

### Phase trace: a landing event for every press, inferred where frames are too sparse (logging only)

- **Problem:** at about 0.4 s between frames, the trace's `landing` events
  were almost all `no-clear` / `missed`, with no bracket, marks or bars (live
  part (b), 2026-12-13: 90 events for 511 presses, none `clear`).
- **Change:** the trace observes each press itself (`_shadow_press`,
  `_shadow_frame`, `_shadow_close` in `features/transmute_hold.py`):
  - `clear` (observed bracket);
  - `clear-inferred` (`inferred` true, with a bracket from the set's return);
  - `no-clear` (only with a proving frame);
  - `unseen`;
  - `missed`.

  `marks` and `bars_lo` come from the last frame before the landing. The
  refill gate and the presses are unchanged (`phase_pending` drives them; a
  simulator test checks the presses with and without the trace).
- **Tests:** in `tests/test_transmute_hold.py`:
  - slow frames infer every clear inside the bracket, one event per press;
  - fast frames keep `clear`;
  - an empty field infers nothing;
  - the previous clear is never inferred;
  - `no-clear` needs proof;
  - the presses are identical with and without the trace.
- **Review (Sonnet, two P3):**
  - no trace write happens under `_phase_lock`: the overflow closes from the
    press path are written after the lock (test: any write under the lock
    fails);
  - the inferred bracket's low end is the before frame's capture start, not
    its arrival (`pre_start` and `pre_arrival` are both recorded).

### Star detector: blob hue from a table over blob pixels only (speed, same results)

- Problem: profiling on saturn (real star-stream frame) showed `catcher._blob_list` at 12.7 ms per
  frame, about 41 ms per star-stream step (3 frames), the largest processing cost after the adb
  capture itself (~205 ms) and the PNG decode (~16 ms). The time went to numpy `sin`/`cos` and a
  multiply over the whole ~580k px field, although only the few thousand blob pixels carry weight.
- Change: the hue sums use only the pixels inside the dilated mask, and the sine/cosine of the
  integer OpenCV hue come from a 256-entry float32 table built with the same operations as before
  (non-integer hue falls back to computing them). Same per-pixel values and summation order, so the
  results are identical. 13.2 -> 2.0 ms per frame; `moving_targets` on 3 frames ~41 -> 7 ms. Also
  speeds up the event snowflake detector (`event_collect`), which calls `_blob_list` too.
- Checks: new `tests/test_blob_list_parity.py` (exact equality with the old implementation on all
  labelled star sets for STAR, SUPER and SUPER_STAR, static-drop masks, 40 synthetic frames, the
  float-hue fallback; a 1e-6 change to the table makes it fail); test_star_dataset, test_star_holdout,
  test_star_parity, test_star_stream, test_super_star, test_star_catcher, test_detect_floor,
  test_mine_holds, test_transmute_hold. Not yet observed in the live bot.

### Archaeology at level 36 with all three cards gilded (docs and tools only)

- `tools/arch_optimizer.py` profile updated from the owner's screenshots: level 36, highest stage 8,
  build 11/0/14/0/11, upgrade rows, all three cards gilded (new default), Axolotl rank 3 and gem row 5
  at level 1 (inferred from fragment gain 1.77x and loot mod chance 6.45%, not read in game).
- `docs/ARCHAEOLOGY.md`, new section "Level 36, All Three Cards Gilded": the current build stays (most
  XP and epic; best rare split +10% rare for -17% XP), per-upgrade values and the order (Flat Damage +2
  with a Str respec per level, Loot Mod Gain, then Max Stamina and Enrage; Enrage is small, not zero).
- Verified: `check` matches the game except crit damage (2.31x vs 2.29x); finalists at 20,000 runs.

### Bomb counts: capped (yellow) counts read again; the inverted hold engages

- Problem: part (b) of the hold trial (11:00-11:04) never engaged: the decision's Transmuter count
  was None (`bombs.transmuter` unread since ~10:46), and `hold_bands.inverted_hand` needs it. The
  Transmuter, Exp and Mega stocks sit at the cap, 3457, drawn in yellow whose shaded top-left edges
  are orange (RGB 177,130,38) and drop out of the ink, so "3" and "5" no longer matched the white
  templates.
- Change: yellow variants `images/digits/cnt/{3,4,5,7}_yellow.png` from the live frame, used only
  when a count's ink is mostly yellow (`digit_reader._mostly_yellow`), so white and green counts keep
  their old templates (the yellow 3 would otherwise take a white 5). Digits 0-2, 6, 8, 9 have no yellow
  variant yet.
- Checks: test_autoplay (new `test_capped_yellow_3457_reads_on_every_capped_bomb`, frame
  `tests/data/targets/bomb_panel_yellow_cap_3457.png`), test_arbiter_cutover, test_arbiter,
  test_drone_pause, test_econ, test_targets, test_transmute_hold.

### Dashboard: "Star sign" on the Home card's Run settings

- Owner asked where the tracked-star setting is: `STAR_SIGN` was only in the full Settings form
  (Floors). It is now a QUICK key beside "Star zone" (live, applies at once).
- Checks: test_settings_patch_api, test_registry, test_econ; node test_dashboard_editors /
  test_dashboard_shell.

### Phase 6 review: four P3 fixes

- Problem: (1) `floors.chain_floor()` read the retired `CHAIN_RUN_FLOOR`, so the
  reverse shadow and the table-error fallback answered the destruct floor
  instead of the strategy's `chain.run_floor`; (2) a stale tab or script
  posting an old settings key was saved under the new name but reported
  `apply: none` and did not change the live attribute; once the new name was
  already saved, the old-name PATCH changed nothing because the migration kept
  the saved new value; (3) the migration tests iterated `MOVED` itself, so
  deleting an entry kept them passing.
- Change: `chain_floor()` reads `policy.current().chain.run_floor` (the same
  row as `features/beliefs.py`) and keeps the destruct-floor default for 0;
  `patch_settings` translates every posted old key through
  `settings_migration.MOVED` before merging it into the saved document, so an
  old-name PATCH overwrites a saved new-name value, applies live (when the new
  name is a live key) and is named in the response; a PATCH remains the latest
  intent. `tests/test_settings_migration.py` pins literal 41-entry and
  15-entry lists and asserts they equal `MOVED` / `RETIRED`. The deploy note
  now asks for exactly one backup after the first restart, none after a second,
  and the backup restored after any WebUI save on rollback.
- Checks: `test_arbiter_cutover` (the strategy row and the table-error fallback),
  `test_settings_patch_api` (old `floors.MINE_HOLDS_BOMB_MIN` applies live; an
  old `floors.STAR_MAX_FLOOR` overwrites a saved `account.veins_unlocked_to`),
  `test_settings_migration` (17 tests including the pinned lists); targeted
  suite OK; CI is the authority.
### Phase timing: fixed latency and period, anchor fitted over recent frames, landing log

- Problem: the inverted hold's phase timing (`TRANSMUTE_HOLD_HAND_TIMING`
  phase) corrected its latency live from seen clears and fitted its period
  live; the owner (2026-12-13) wants both fixed and the data logged for
  analysis after the fact, and the cycle position less exposed to capture
  jitter (sd ~26 ms live).
- Change (`features/hold_phase.py`, `features/transmute_hold.py`,
  `config/registry.py`; docs/INVERTED_HOLD.md 12 "Fixed timing"):
  `PhaseClock.observe_clear` no longer moves the latency (returns the
  bracket); the latency is always `TRANSMUTE_HOLD_PHASE_LATENCY_MS`. New live
  setting `TRANSMUTE_HOLD_PHASE_PERIOD_MS` (transmute_hold, 200-4000, default 600):
  the period the plan uses; the least-squares period of the frames is only
  logged (`fit_period`, trace `period_fit` / `period_off`, the 5-minute
  summary's "frames imply"). The anchor is the median of `ts_i - c_i x period`
  over the last 5 ramp frames within 2.5 s (single-frame sync when only one
  is usable, as before); `set_period` re-anchors at once on a setting change.
  `_press` records the tap call's return (`host.tap_return`). The
  `OBELISK_PHASE_TRACE` trace gains fields on `sync` (anchor, frame count,
  spread, period fit, field state, marks, bar rows), `press` / `press-skipped`
  (`tap_start`, `tap_return`, `tap_dur`, field state) and a new `landing`
  event per clear observation (bracket, setting inside or not, marks on the
  last fresh frame, field states, bar rows before / after and bars gained).
  The lateness integral and the refill gate are unchanged. With the trace off
  nothing extra is read.
- Commit: feat/phase-timing-fixed, merged into `saturn-autoplay` as `c95b576`.
- Verified: `tools/run_tests.sh` on saturn with OBELISK_NO_DEVICE:
  `test_transmute_hold.py` (152, the PhaseSim runs every tick, landings in
  0-133 ms), `test_hold_phase.py` (33), `test_inverted_hold.py` (43),
  `test_settings_patch_api.py` (25), `test_phase_calibrate.py` (11),
  `test_registry.py` (10), all OK. Simulated anchor error at 26 ms capture
  jitter: rms 26 -> 13 ms.
- Unverified: not run live; the trace's new fields, the bar rows around a
  clear (the panel may update after the clear frame) and whether 600 ms
  holds on other floors or game speeds need a live trace.

### Phase 5 (5a): prestige table in shadow, buying table live

- Problem: the prestige check and the five `craft_and_buy` buy conditions were
  scattered expressions; stage 5 moves them behind one strategy-driven table
  each, with precedence kept.
- Change: `features/policy/prestige.py` (`decide(beliefs, strategy)` in the
  design's order: never, target hold, level rule with the Exp stock buffer and
  the 30 min stall net, the `prestige_hold` holds, XP rule) plus
  `gather`/`shadow_record`; `features/prestige_hold.py` gains read-only
  `reasons_now()`, `held_s_at()`, `would_hold()` and `check()` shares them;
  `_step_prestige_check` calls the table in **shadow only**
  (`[PRESTIGE] shadow: <result> (<why>); check: <result>`, journal stage
  `prestige`) and keeps returning the live check. `features/policy/buy.py`
  replaces the five Upgrades-branch conditions with `upgrades_action`
  (`none` while buying is off or a target collects, also yielded; `pickaxe`
  on a World 2 target floor; `exp_gain` while Exp Gain pends or the passes are
  spent; else `buy_all`), keeps today's expression as
  `legacy_upgrades_action` (journal stage `buy`, `legacy_buy`), and
  `econ.buy_all_spent` delegates to it. `craft_and_buy` now asks the four
  `buy_action_*` condition kinds (registered in `features/workflows.py`,
  `config/validation.py` and the dashboard editor), both pickaxe Buy taps stay
  `tap_while_lit` at most 20. 5b is **not** built: the step, `prestige_allowed`
  and the watcher path are unchanged; it waits for one prestige run's journal.
- Checks: new `tests/test_policy_prestige.py` (level/XP parity with the live
  check on the same patches, rows, gate not delegated, shadow log/journal,
  failure never changes the step) and `tests/test_policy_buy.py` (every preset
  x floor mode x target state x econ-economy grid against the legacy
  expression, the four rows, lit-only pickaxe structure, condition kinds,
  table-error fallback, cutover journal, cold start mid-pass and stale econ
  file). `test_prestige_safety` cases 17 (watcher queues only the check) and
  18 (never presets over the full grid); `test_autoplay`/`test_targets`
  structural assertions updated. Listed modules pass; no device, no bot
  started. Not deployed; the live shadow comparison is unverified.
- Review follow-up (PR #16, two P3 findings): the shadow now journals and logs
  only when its answer changes (shadow result, reason kind or live result),
  plus one heartbeat record per 30 min, so auto_prestige's 60 s checks no
  longer fill the shared decisions journal; a disagreement is logged at once
  and on every check while it lasts (the journal stays on the change and
  heartbeat cadence). The shadow also never captures a screen for the
  hold rules: `prestige_hold.would_hold(capture=False)` and
  `buff_reasons(capture=False)` use only a fresh star stream frame, else the
  hold answer is `unknown (no capture in shadow)` and the prestige is not
  postponed. The step also hands the shadow the reasons its own live check
  just used (`prestige_hold.last_reasons`, same step only): an XP-bar or buff
  hold the live check found is then agreement for the 5b comparison instead
  of a false disagreement, and only when there are no such reasons does the
  answer stay unknown. Tests: `test_policy_prestige.ShadowCadenceTest`,
  `ShadowStepTest.test_the_shadow_never_captures_for_the_hold` and
  `ShadowStepTest.test_the_shadow_reuses_the_live_xp_hold`.

### Inverted hold: a resume transition re-pauses the drones in the worker itself

- Owner 2026-12-13: "If possible it should immediately handle the pause once the interrupting
  activity is resumed. It is a distinct transitionary mechanism." Replaces eedf3a9's queued
  floor check.
- Change: `floors._release_hook` (lock released, inverted floor, drones left on by the leave-mine
  resume) calls `transmute_hold.wake_resume()`, which ends the worker's wait. The worker's next
  step passes its frame gates, and where the drone table wants the drones paused and they are not,
  `_repause` takes the action lock without waiting (own take, no acquire hook), pauses the right
  drone toggle on that frame (verified by `drone_pause.fix_toggle`), notes it and presses at once
  ("drones paused again after the interruption (resume transition)"). Retries every 2 s while the
  lock is busy or the toggle is not confirmed. Other floors: unchanged.
- Checks: test_transmute_hold (ReleaseRepauseTest, 4 tests), test_inverted_hold, test_floor_auto,
  test_drone_pause.

### Phase 6: settings tiers, one floor belief, and the migration

PR [#17](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/17), commit `0da1717` (merged with `eedf3a9`).

- Problem: the settings were a flat list of sections whose names reflected the
  code's history (`floors`, `bombs`, `star_stream`), with strategy-owned keys
  still saved next to the settings the owner changes. The plan's phase 6 asks
  for four tiers, a `game/` data package, one floor belief and the removal of
  the old strategy-owned keys.
- Change: the registry sections now carry a tier (`Account`, `Strategy`,
  `Tuning`, `System`) and the dashboard groups Settings by it (`cfg-tier`).
  New sections: `account` (`veins_unlocked_to`, the old `STAR_MAX_FLOOR`),
  `stocks` (`stocks.excess`, `stocks.start`, `stocks.band`,
  `stocks.excess_overrides`), `stars`, `prestige`, `contracts`, `mine_holds`,
  `transmute_hold`, `operation`. `config/settings.py` keeps the old attribute
  names for one release (`STAR_MAX_FLOOR`, `BOMB_EXCESS`, `BOMB_EXCESS_START`,
  `BOMB_EXCESS_RANGE`, `BOMB_EXCESS_OVERRIDES`), so no reader changed:
  behaviour is unchanged and every live value keeps its number.
  `config/settings_migration.py` moves every old key (41 mappings, table in
  `docs/ARCHITECTURE_IMPLEMENTATION_PLAN.md` section 9), retires the 15 keys
  the strategy store took over, writes one
  `user_settings.json.phase6-<stamp>.bak` and then rewrites the file once.
  The rewrite keeps the old keys in the file for one release, so the previous
  commit starts on the migrated file and reads the same values; the loader
  drops them in memory. A second start is a no-op.
  The in-memory loader applies the same mapping on every load. The store
  seeding reads retired values from the raw document, because the normalizer
  drops them before the settings module loads.
  `features/beliefs.floor_beliefs` now publishes one floor belief with
  `exact`, `estimate` and `deepest`; `chain_floor` reads
  `strategy.current().chain.run_floor`.
  `stocks.excess_overrides` is validated (`bomb=count,...`) and the fact
  table uses a bomb's own excess count; empty (the default) changes nothing.
  The old band also becomes `stocks.start` on migration (the old model
  started a bomb at the band), so a non-default band keeps its meaning.
- Checks: `tests/test_settings_migration` (16 tests: realistic fixture,
  empty/odd documents, input not mutated, idempotence, backup bytes, every
  moved key through a cold settings load, retired keys seeding the store
  from the raw document),
  `tests/test_stocks_settings` (5), `test_registry`, `test_config_safety`,
  `test_strategy_store`, `test_settings_patch_api`, `test_floor_priority_api`,
  `test_strategy_adapter`, the policy/arbiter/floor suites, `test_game`,
  `test_prestige_safety`, `test_inverted_hold`, `test_econ`, the drone
  suites, `test_autoplay`, `test_workflow_engine`, `test_strategy_api`,
  `test_star_parity`, `test_targets` and `test_veinmorph`: 950 tests OK
  (1 skipped). Dashboard `test_dashboard_editors.cjs` (tier order and legacy
  sections as System); all 76 JavaScript tests pass. A 390x844 screenshot
  through `tools/dashboard_preview.py` shows the four tier headings. CI is
  the authority for the 3.10/3.13/3.14 matrix.
- Live-copy dry run (2026-12-13, triton, a private copy of the live settings;
  no values recorded): original 9 sections / 56 keys, migrated 16 / 80 with
  the new sections added and the old keys retained. 52 common registered
  values unchanged and the two new stocks settings are additions; the
  strategy section, current strategy and payload are equal. A second start
  leaves the file byte-identical with one backup. The previous commit
  `eedf3a9` starts on the migrated file with dropped-section warnings, no
  crash, and 67 of 67 registered values plus the strategy equal to its
  pre-migration run. The live base was merged as `35ecc9c` (`1a519ee`,
  `856e234`, `eedf3a9`); those commits read strategy-store rows or the
  already-migrated `TRANSMUTE_HOLD_BANDS`, no new setting.
- Unverified: no real game action and no live restart; the migration has run
  on test fixtures and on a copy of the live settings, not on saturn itself.
  A settings save from the new WebUI writes the new names only, so a rollback
  after a settings change still needs the timestamped backup.

### Inverted hold: the drones are paused again as soon as the action lock is released

- Problem: trial a2 (floor 2, 09:18-09:28) lost about half its pressing time. Every lock taker
  (event_collect and others) switched the drones on (the leave-mine rule) and the press waited
  20-60 s for the next floor check to pause them again ("drones not paused yet (re-pause
  pending)"), against docs/INVERTED_HOLD.md section 6.
- Change: `ActionLock.set_release_hook` (runs in the releasing thread after the release, same
  guards as the acquire hook). `floors._release_hook`: when the leave-mine resume switched the
  drones on (`_repause_pending`), they are not seen paused yet, the bot is not paused and the read
  floor's hold mode is `inverted`, it queues `floor_manager` (urgent, 60 s expiry) once; that
  floor check pauses them through the drone table. Other floors: nothing, so normal play is
  unchanged.
- Checks: test_transmute_hold (3 new tests in ReleaseRepauseTest), test_inverted_hold,
  test_floor_auto, test_autoplay, test_drone_pause.

### Bomb facts: the `vein_spend` claim follows its switch

- Problem: trial prep 08:52 had `activities.vein_spend` off, yet the bomb table's decision named
  "vein spend" for 2.5 min (`features/policy/facts._claims` derived it from the Veinmorpher
  excess alone).
- Change: `_switch_on(strategy, "vein_spend")` gates that claim; a strategy view without
  activities (legacy adapter) keeps the old behaviour. Live is unchanged: every floor mode but
  leveling has the switch on. Test fixtures that built strategies without `vein_spend` now carry
  it (test_policy_facts, test_policy_autofire, test_arbiter).
- Checks: test_policy_facts (new test), test_policy_autofire, test_arbiter, test_veinmorph,
  test_autoplay, test_targets, test_star_parity, test_legacy_autofire, test_inverted_hold,
  test_arbiter_cutover, test_strategy_replay, test_transmute_hold.

### Activities: an explicit `activities.hold` switch holds in stars mode too

- Problem: trial prep 08:48 set DEEP_HOLD_FLOOR 2 with the star activities off; the miner still
  climbed ("floor claim: climb -> floor Auto on", 2 -> 10). `activities.hold` is off by default
  in stars mode, and `policy.activities.hold` also vetoed never runs in the stars and leveling
  modes, so even an explicit switch could not hold (the floor-mode veto #14 removed for
  star_follow).
- Change: the veto is gone; in never runs the `activities.hold` switch decides (its per-mode
  default is unchanged, so live behaviour is the same until the switch is turned on).
- Checks: test_policy_activities (new test), test_strategy_replay, test_arbiter_cutover,
  test_floor_actuator, test_star_parity.

### Floor Auto guard: wait for the first floor claim after a start

- Problem: 5 s after the 07:03 and 07:13 restarts the floor Auto guard found Auto off (the star
  floor hold from before the restart) and switched it on before any floor claim existed; the miner
  climbed (07:03: 21 -> 72) for ~40 s until the first claim moved it back. PR #14's cold-start
  read worked, but the guard ran first.
- Change: `state.floor_claim_published` (set by the floor actuator's `_remember`); the guard's
  `_blocked()` answers "waiting for the first floor claim after the start" until it is set, at most
  `BOOT_CLAIM_WAIT_S` 180 s after the worker started (workflows off: no claim comes, so it acts as
  before).
- Checks: test_floor_auto (two new tests), test_floor_actuator, test_arbiter_cutover,
  test_detect_floor, test_targets, test_strategy_replay.

### Stars: chase one zodiac sign (STAR_SIGN, owner request: Scorpio)

- Problem: the owner asked for star chasing to chase one particular star, Scorpio.
- Change: `features/zodiac.py` reads the sign glyph in each zodiac floor's teal icon on the floor
  panel (labelled crops in `images/floors/signs/`: aries, taurus, gemini, cancer, capricorn,
  sagittarius, and from the live reads libra, aquarius, scorpio (07:03) and leo (07:13); same sign >= 0.97, different signs <= 0.26). `floors.sign_map` records
  `{floor: sign}` with every panel read (both tabs); `pick_sign` (the live mover and the activity
  claims both use it) takes the deepest usable floor with the STAR_SIGN sign first, whatever the
  zone; without one the old rules pick. New live setting `floors.STAR_SIGN` (any or one of the 12
  signs). The panel log lines now name the signs, e.g. "(59 sagittarius)".
- Scorpio: labelled from the first live read (07:03:56, floor 21: a dark "m" whose tail runs
  down-right without a loop, so Scorpio, not Virgo; Virgo is still unseen, so this is an inference
  by eye). Virgo and Pisces have no crop yet. Every unrecognised glyph is saved to
  `temp/zodiac_unknown/` (newest 24); copy it to `images/floors/signs/<sign>.png` (no restart: the
  folder is re-read when it changes).
- Checks: tests test_zodiac (frames of both tabs), test_autoplay, test_policy_activities,
  test_star_parity, test_targets, test_veinmorph, test_strategy_replay, test_arbiter_cutover,
  test_settings_patch_api.

### Drones: a "Suit switching" toggle (owner request)

- Problem: the owner had no drone fuel and asked to suspend suit switching, and asked for a toggle
  that turns suit switching on and off.
- Change: a new strategy field `drones.switching` ("Suit switching", Strategy card, Drones group;
  on in every preset). Off means no suit changes from either actuator: the suit policy
  (`features/policy/drones.suit`) answers "suit switching off: suits left as is" before any row
  (golden clears included), and the interim pair switcher's `switch_enabled()` also requires it
  (`drone_suits.switching_allowed()`). The protocol choice is kept for when it is back on. No store
  version bump: a store without the field takes the preset's value.
- Live meanwhile: `floors.SUIT_SWITCH` patched to off (live key) at the owner's request, before
  the deploy (backup `~/scratch/obs/suitoff-*`).
- Checks: tests test_drone_suits, test_policy_chain_drones, test_strategy_store, test_strategy_api,
  test_strategy_adapter, test_strategy_replay, test_settings_patch_api, test_inverted_hold,
  test_arbiter_cutover, test_drone_pause; node tests/test_dashboard_strategy.cjs.

### Floor: a one-shot warning when the post-resume read keeps failing

- Problem: after a resume, floor claims wait for `floor_confirm`; a panel
  that never opens (or a mine HUD that stays hidden) froze the floor silently
  apart from the per-tick workflow logs.
- Change: `state.floor_recheck_failures` counts consecutive failed reads
  while `floor_recheck_now` is set. At `FLOOR_RECHECK_WARN_AFTER` (5) the
  bot logs one `[FLOOR] WARNING: floor re-read after a pause failed N
  times (...)` and sets `state.floor_recheck_warning`; the floor tile's
  tooltip shows it (`detect_floor.recheck_warning` in `/api/state`). A
  successful panel read, or a new resume, clears the count and the warning;
  an open but unreadable panel counts as a failure. No timeout: the flag
  stays set until a read succeeds.
- Tests: `test_detect_floor.FloorConfirmStepTests` drives four failures
  (no warning), the fifth (one warning), a sixth (still one) and a success
  (flag, count and warning cleared); `test_dashboard_status.cjs` checks the
  warning in the floor tile tooltip. Full suite 76 files / 2044 tests OK;
  JS 75 tests OK.
- Unverified: no game run; the warning is observed through the log and the
  floor tile tooltip.

### Floor: a resume after a pause re-reads the floor

- Problem (live 2026-12-13 06:05, inverted-hold trial): the miner was moved 60 -> 2 by hand while paused. On resume the bot still believed 60 (source "move"): the long hold fired the Transmuter on floor 2, star follow saw "on a star floor", and floor_confirm said "floor known (60)". It recovered 54 s later through a look read and the panel check.
- Change: resuming (dashboard/command) calls `detect_floor.recheck_after_pause()`. That marks the floor stale, so nothing acts on the old belief (`known_floor()` is None), and sets `state.floor_recheck_now`, so the next `floor_confirm` reads the panel at once instead of after 60 s stale.
- Verified: `tests/test_detect_floor.py` (new test_resume_after_a_pause_reads_the_panel_at_once), test_workflow_engine, test_settings_patch_api OK.

### Phase 4b (#14): a resume holds every floor action until the panel read

- Problem: live `1a8b564` marks the floor stale and forces `floor_confirm`
  after a resume, so legacy sees `known_floor() == None`. The #14 claim path
  would still act on the stale belief: `star_follow` saw the remembered park
  as `_on_park()` (an unknown floor cannot disprove it), and a move claim
  could publish a hold or toggle floor Auto before the panel read.
- Change: merge `fork/saturn-autoplay` at `1a8b564` (`7fd4992`) and again at
  `f959597` (`70b4cf2`, the inverted-hold phase calibration) into the PR
  branch. `features/actuators/floor.py` `reconcile()` now returns
  "pause resume: floor not read yet, no floor action" when
  `state.floor_recheck_now` is set and the beliefs' floor is not exact. It
  makes no move, hold or Auto change until `floor_confirm` reads the panel and
  clears the flag; the next step claims on the read floor.
- Tests: `test_floor_actuator` pins no move, no Auto toggle and no published
  claim on the stale resume belief. `test_star_parity` drives the real
  `_step_star_floor` from the live 60 -> 2 hand move: the pre-read pass makes
  no move/hold, the real `_step_floor_confirm` reads floor 2 and clears the
  flag, and the next pass moves back to star floor 60.
- Also confirmed the activity switches drive the claims through the real
  step (live took its mode from `active_priority()` and ignored
  `activities.star_follow` / `activities.vein_spend`):
  `StrategySwitchClaimTest` turns `star_follow` off (`climb`, no
  `star_follow`), turns `vein_spend` off with the Veinmorpher in excess
  (`climb`, no pre-empt; on gives `vein_spend`), and runs `contracts` without
  an excess Veinmorpher (`climb`, no star claim).
- Verified: targeted `test_floor_actuator`, `test_star_parity`,
  `test_detect_floor`, `test_workflow_engine` and `test_arbiter_cutover`
  (162 tests OK), the merge suite with the live hold modules (334 tests OK),
  and the full Python suite file by file under the 3 GB cap (76 files, 2040
  tests, 0 failures). The docs merge also drops a stray committed
  `||||||| 087890d` diff3 marker from the 2026-12-12 section. Unverified: no
  game run; the automator restart check is the live confirmation.

### Phase 4c merged to live `8e8e904`; the 4c entry states the crit-floor Chain row

- Problem: the phase 4c entry here, and PR #6's body, said the seeded rows
  reproduce the old answers. They do for the floor and the default questions,
  but not for one row: Chain runs on every crit-requirement floor ahead of
  `chain.run_floor` and `chain.default` (owner decision f,
  `docs/ARCHITECTURE_PROPOSAL.md` section 7.3 and section 10). With the live
  settings (`CHAIN_RUN_FLOOR` 55, `DRONE_PAUSE_BELOW_FLOOR` 62) live paused
  Chain on the "Super crit+ only" floors 43-44 and 49-52 and the branch runs
  it there; 55-58 and 61-64 already ran. The crit floors are a Game fact from
  `ore_map.floor_mods`, not a setting.
- Change: the 4c entry now names that one row as the intended live
  difference and records that #6 went live as `8e8e904` (2026-12-13 ~04:19);
  PR #6's body carries the same correction. The same commit drops six entry
  blocks that the earlier union merges had duplicated inside the 2026-12-12
  section (identical text, later copy removed) and restores the blank line
  between two 2026-12-13 entries.
- Also: live `8e8e904` merged into `arch/p4d-suit-protocol` (`97c1d01`,
  changed no file: 4d already carried every path from live), and PR #9's copy
  of `docs/DRONE_SUIT_PROTOCOL.md` synced to this branch's (`fdbe7b7`), so the
  design doc and the branch that implements it hold the same text.
- Verified: no code changed since the tested head (`git diff --stat 5665bd3
  8977407 -- ':!docs' ':!*.md'` is empty); the focused suites ran again on
  `8977407` (252 tests OK: policy chain/drones, drone suits, drone pause,
  arbiter, arbiter cutover, strategy store, settings patch API, secret key)
  with `OBELISK_NO_DEVICE=1` under `systemd-run -p MemoryMax=3G`. The full
  suite was 1765 OK (1 skipped) and `node --test tests/*.cjs` 74/74 at
  `5665bd3`.
- Still unverified: the crit-floor Chain row has not been observed in game
  under the new table; no suit has been swapped by the protocol (shadow).

### Windows CI: a secret key read denied with `Errno 13` and no `winerror` is retried

- Problem: `tests/test_secret_key` failed on the Windows CI runners of PR #13
  (`PermissionError: [Errno 13]` on `web_secret.json` with no `winerror`) when
  eight concurrent starts raced: the winner renames its temporary file into
  place and a loser's read is denied. The retry in `web/secret_key.py` only
  accepted winerror 5/32/33, so it re-raised and the start failed. Live code,
  untouched by this branch.
- Change: on Windows, `Errno 13` is transient for that read too (the same
  bounded seven attempts, last one re-raises); elsewhere it stays fatal. New
  `test_windows_errno_13_without_winerror_is_retried` pins both halves. The
  same change is on `arch/p4c-chain-drones` (`00c6782`).
- Verified: `tests.test_secret_key` 10 tests OK, full suite and Windows CI in
  the PR body. Proposed to live: a retry widening only.

### Phase 4d: the live base `eea501c` (bomb cutover, activities shadow) and `0a29c50`

- Merge `6a899c0` of `arch/p4c-chain-drones` at `5e78dc5`, which carries
  `fork/saturn-autoplay` at `eea501c` (PR #3, #4, #7 the bomb cutover, #5 the
  activities claim shadow) and the live suit fixes `1364c36`, `0a29c50`,
  `39fd7b2`. The arbiter now actuates the bomb table (`autofire.judge`) and
  journals the activity claim next to this branch's Chain, pause-mode, suit,
  toggle and mine-hold answers; the store runs live's floor-mode-to-activities
  upgrade before the 4d version-4 migration.
- Live `0a29c50` reaches the pair visit (`_apply_pair`): the padlock read is
  trusted only for a suit that is not worn. A wanted suit that is worn and
  reads locked is owned, so it stays in the target list (notice plus a kept
  frame) instead of being dropped and freed; equipping a locked suit is still
  refused with the "not owned" notice. `_toggle` keeps live's rule unchanged.
- Tests: two new `test_drone_suits.PairTest` cases (a worn-but-locked wanted
  suit is not dropped; an unworn locked suit is skipped), plus the whole live
  and 4d suites on the merged tree. Unverified live: nothing on this branch
  has run in game, and the protocol is still shadow (`SUIT_PROTOCOL_ACTUATE`
  off) with the live interim as the only actuator.
### Phase 4d: the live settled grid read, and the live merge into 4c

- Merge (`68bb3c8`, `1a76361`): `fork/saturn-autoplay` at `1364c36`
  (`_fresh_grid` settles after a tap, failure frames in `temp/suits_fail/`,
  `test_grid_settles_after_a_mid_redraw_frame`) and `d0c4e5c` (live carries
  PR #3). The stores and the strategy section merged cleanly; live's settled
  read was re-applied by hand, because the 4d side had the single-frame
  reader (the transient `Suits grid not read` / `slots full but not capped`
  right after a tap is what the settled read fixes).
- `features/drone_suits.py`: `SETTLE_S` (1.5 s), `_fresh_grid(screen, sleep)`
  re-reading every 0.3 s while the grid does not read consistently, and
  `_save_fail` keeping the last 8 unsettled frames. `_toggle` and
  `_apply_pair` already pass their `sleep`, so the interim and the protocol
  share the same settled read (parity kept, item 10 of the design's section
  8).
- Merge (`3428179`, then `913f343`): `arch/p4c-chain-drones` at `070907a`
  and at `7796528`. The first adds nothing 4d lacks (the two-actuator note is
  4d's own text) and a `-X ours` merge had reverted 4d's plan amendments, so
  they were restored from `1a76361`. The second brings 4c's changelog section
  (kept here verbatim, so the two branches no longer differ there) and its
  test pin, which conflicts by design: on 4d the same test asserts
  `drones.protocol` and the retired `drones.suit`, so 4d's expectations are
  kept and the same file will conflict on every later 4c merge until the
  stack lands.
- `tests/test_strategy_store.py`: live's
  `test_the_live_2026_12_12_settings_survive_the_migration` expected the
  phase 2 store and failed here (the 4c/4d migration claims
  `chain.default`, `chain.run_floor`, `drones.pause_below_floor`). It now
  keeps its intent (every setting the phase does not own stays as written)
  and pins the owned rows: those three as overrides, `drones.protocol` a
  field, `drones.suit` retired, and `DEEP_RESOURCE_BOMBS`, `SUIT_SWITCH`,
  `EXP_MIN_FLOOR` still plain settings for later phases.
- Verified after both merges: full Python suite 1620 tests OK (1 skipped),
  node 74/74, `OBELISK_NO_DEVICE=1`, 3 GB cap. Unverified live: the settled
  read has not run a real swap on this branch; the interim on live is the
  one that has.
### Phase 4c: merged the live base `eea501c` (bomb cutover, activities shadow, suit fixes)

- Merge of `fork/saturn-autoplay` at `eea501c` (PR #3, #4, #7 the bomb
  cutover, #5 the activities shadow, the live suit fixes `1364c36`,
  `0a29c50`, `39fd7b2`). Conflicts resolved keeping both sides:
  - `features/policy/facts.py`: the 4c `plenty_firing` / `golden_clear` facts
    and `target_floor` next to live's `value_order` order and `delve_live`.
  - `features/arbiter.py`: live's bomb cutover (`autofire.judge`, `d.bomb`,
    `d.activity`, `d.hand`) and the activities claim shadow stay the
    decision, and the 4c tables (Chain, pause mode, suits, toggles, the
    mine-hold field, with `legacy_*` beside them as the reverse shadow) run on
    the same beliefs; the 3a `table`/`table_because` journal fields are gone
    with live's cutover, and the journal keeps the 4c table fields plus the
    activity claim (`claim`, `claims`, `claim_error`, `claim_memory`).
  - `features/policy/strategy.py`: live's `_floor_mode_activity_upgrade`
    (floor-mode overrides become activity overrides) runs first on an
    existing store, then the 4c version-3 seed; both are kept.
  - `tests/test_arbiter.py`: live's rewrite (the cutover is the decision) is
    the base, because it supersedes the 3a-era CASES grid; the 4c chain and
    drone expectations it lost are covered by `test_policy_chain_drones`,
    `test_autoplay` and `test_arbiter_cutover`, which pass on the merge.
  - `tests/test_autoplay.py`: both sides' mocks (the 4c suit actuator and the
    live `_bomb_count` stub).
  - Docs: both sides' entries kept (the changelog, development notes, project
    context and the implementation plan).
- The live suit fix `0a29c50` arrives with the interim `_toggle`: a worn suit
  that reads as locked is tapped anyway (the padlock read is wrong) and the
  frame is kept; a locked suit is only refused when it is not worn, which is
  the equip case. The same rule now holds on the pair visit (`_apply_pair`):
  a wanted suit that is worn and reads locked counts as owned and stays in
  the target list, so the slot search does not free it; an unworn locked suit
  is still skipped as not owned. Two `test_drone_suits.PairTest` cases pin
  both halves, and the cutover journal tests now expect the Chain reverse
  shadow's difference beside the bomb's (`test_arbiter_cutover`).
- Verified after the merge: named suites `test_arbiter`, `test_autoplay`,
  `test_drone_suits`, `test_policy_chain_drones`, `test_policy_facts`,
  `test_strategy_store`, `test_strategy_adapter` 329 tests OK; full suite and
  node results are in the PR body. Unverified live: nothing on this branch
  has run in game.
### PR #7 review: the two sweep groups explained, the body's live/rollback section completed

Review of PR #7 head `75f1d7c` (Sonnet PASS) asked for two sweep groups to be
traced and for the PR body's head and rollback to be corrected. Docs, the PR
body, and one runtime change that the review's rollback question exposed: the
dashboard's saved-settings read path now salvages a retired key instead of
failing (last bullet below, commit `c0f985d`).

- Group A (528 of 8640): floor 60 with the destruct stock unread - the legacy
  chain fires Mega (`pick_destruct`'s all-unknown fallback), the table falls
  to the next value row or `off`. Reproduced through `manage_autofire`: with
  the counts read both sides say `mega`; unread is the whole cause. It is
  design guard 3 (unknown stock never starts a bomb, accepted 2026-12-11),
  and it is narrow live: the destruct counts are read in the same call that
  decides, so only a fresh process whose panel read failed while a later
  frame shows the panel can reach it (otherwise the switch stops at "bomb
  panel not visible"). The three 2026-12-12 journal copies: 3,519 auto-fire
  checks, 537 at floor 60, `bombs.mega` read in every one; the panel read was
  missing in 10 checks (4 at floor 60 or deeper) with the remembered count
  present.
- Group B (48): floor below the destruct floor, Exp in excess,
  `EXP_MIN_FLOOR` 0 - legacy fires Exp from the stock-only excess ranking,
  the table's Exp rows need the Exp gate and start floor. Not one of the four
  owner decisions; not reachable at the live 1000 (both sides block Exp
  there; verified at floor 12: limit 1000 both `transmuter`, limit 0 table
  `transmuter` vs legacy `exp`).
- PR #7 body: the "Behaviours that change" table gained row 5 (guard 3 at the
  destruct floor), a paragraph per sweep group, the stale head `649706b` was
  replaced by a dated record line, and the rollback now says to restore the
  saved `config/user_settings.json` (and `user_workflows.json`) with the
  redeploy. The live file's `"arbiter": {"ARBITER_AUTOFIRE": "on"}` no longer
  validates on this build (the section is gone, so `normalize_user_settings`
  raises): the bot starts through the startup salvage, and since the fix below
  so does the dashboard, so removing the section at deploy is now
  belt-and-braces; the rollback restores the file (with the key gone the
  rolled-back build reads the default `off`).
- Dashboard settings API made salvage-safe (the one code change of this
  review round): `config.user_overrides._salvage` became the public
  `salvage_user_settings` (shared with `load_user_settings`, which now clears
  `DROPPED` in one place; `dropped_settings()` exposes the result), and
  `web/config_api._saved_overrides` uses it instead of normalizing the raw
  file. A saved document with a retired key or section (or a key a rollback
  brought back) no longer makes `GET /api/config/settings` answer 500 and
  every PATCH 400: the valid overrides are kept, the dropped ones are pushed
  to the dashboard log (`[CONFIG] saved settings: kept the valid values,
  dropped 1: arbiter.ARBITER_AUTOFIRE ...`), and the next save writes the
  cleaned file. Tests in `tests/test_settings_patch_api.py`: GET 200 with the
  retired `arbiter` section saved, a patch that succeeds and writes the file
  clean, and an unknown key inside a good section costing only that key.
- Written up in [ARCH_PHASE3B_DIFFERENCES.md](ARCH_PHASE3B_DIFFERENCES.md)
  section 13.

### Phase 3c: phase 3a merged on the phase 2 base; live's buff gate and fallback mirrored

Branch `arch/p3c-bomb-cutover`, merge of `arch/p3a-bomb-table-shadow` head
`4c9ee98` (itself the phase 2 base `d0c4e5c` merged). Pushed as `d642bab`
(PR #7, base `saturn-autoplay`). Not deployed, not verified in game.

- Conflicts: nine files, resolved keeping both sides' meaning - the table
  helpers and `facts` from the cutover branch (`deep_order`, `value_order`,
  `_deep_exp` were added identically on both sides, so one copy stays), guard
  7 from phase 3a (it now carries live's `exp_floor_early_ok` gate), the live
  test additions ported to the cutover branch's `_Check` harness (`star`
  scenario field, `test_exp_buff_below_the_floor_leaves_the_choice`,
  `test_blocked_helper`, the `OffParkTest` in `test_veinmorph`), and the docs
  as a union (this file, the plan's status table, the development notes).
- Live rules carried into the reverse shadow: below `EXP_MIN_FLOOR` the
  3x buff row does not fire (`floors.exp_floor_blocked`, the 2026-12-12 23:36
  fix), and the Exp floor block's fallback needs the resource rule's own
  go-ahead (`floors.exp_floor_early_ok` - not a saving target, not below
  `resource_min`; parking is no reason). `legacy_obs` now sets
  `exp_buff` with the blocked check, and `legacy_autofire` answers the
  fallback question with its own `bp.resource_rest` call, the same rule the
  table's guard 7 uses, so table == shadow holds.
- Tests updated to live's behaviour: `test_policy_autofire`'s
  `ExpFloorTest` cases that assumed `early_ok = resource_bombs` now drive
  guard 7 directly (the buff row no longer fires below the limit, so the
  buff cannot be the path into it), and
  `test_legacy_autofire.test_the_exp_floor_blocks_exp_below_it_like_the_live_chain`
  pins the new gate on hand-built observations.

- Merged again after the coordinator put phase 3a on the live branch:
  `fork/saturn-autoplay` at `20da259` (the PR #4 merge, which also carries
  live `1364c36`, the drone suit grid re-read after a tap). Clean merge, no
  conflicts: the suit change is phase 4 code this branch never touched, so
  `features/drone_suits.py` is live's file. Nothing new reaches the bomb path,
  so the reverse shadow needs no further mirror; PR #7 now targets
  `saturn-autoplay`.
- Verified at the code head `d642bab` (docs follow-up `a9b4696`): full
  Python suite file by file (memory-capped)
  68 files / 1617 tests OK, `node --test tests/*.cjs` 74 pass, named modules
  policy_autofire 95, legacy_autofire 19, arbiter_cutover 24, drone_suits 21;
  CI green on 3.10/3.13/3.14 at `d642bab` and at `a9b4696`. Replay on the
  read-only 2026-12-12 journal copy
  unchanged (954 agree actuated / 450 arbiter; no `legacy_bomb` records, the
  copy predates the shadow). PR #7's body now states what changes live, what
  stays the same and the rollback.

### Phase 3a: merged the phase 2 base `d0c4e5c` and mirrored the two new settings

- Merge: `fork/saturn-autoplay` at `d0c4e5c` (the phase 2 merge) into
  `arch/p3a-bomb-table-shadow`; 52 commits. Only two conflicts, both docs:
  the plan's implementation status table (kept the rich phase 2 row with its
  review note, separate 3a and 3b rows, and the base's 4a-4d, platinize and
  inverted-hold rows) and `docs/CHANGELOG.md` (both sides kept). Every file
  that exists only on the live side is byte-identical to `d0c4e5c`; the one
  shared file that differs from it is `features/bomb_policy.py`, which gains
  the shadow's `deep_order` helper. Prestige paths untouched.
- New settings mirrored into the shadow table, shadow only: `DEEP_RESOURCE_BOMBS`
  (`5bd9c50`) through `bp.deep_order` (`features/policy/facts.py`
  `value_order`; the choice reranks the Plenty/Transmuter rows of one stock
  level; a prestige order keeps its own order, owner decision b) and
  `EXP_MIN_FLOOR` (`0d58b78` + `dbcab11`) through guard 7 in
  `features/policy/guards.py`, which substitutes the Veinmorpher, else the
  resource bomb when the resource rule itself would fire one (live
  `floors.exp_floor_early_ok`: not while a target saves, not below the charge
  threshold; parking is no reason), else off - and drops the Exp entries from
  the deep value order below the limit.
- The same live base also moved the 3x buff row below the limit: live skips
  the buff there (`not exp_floor_blocked(exact or guess)`, the 2026-12-12
  23:36 fix after the buff's blocked Exp fell back to "off" on star floor
  46), so `autofire._buff_row` now leaves the choice alone below
  `EXP_MIN_FLOOR` instead of letting guard 7 substitute it.
- Shadow only, unchanged: `features/arbiter.py` still writes the table to
  `d.table`/`d.table_because` in the journal only, `ARBITER_AUTOFIRE` stays
  `off` by default, and `d.autofire` (the actuated bomb) still comes from the
  legacy/arbiter path. No `Decision.hand` and no cutover in this phase.
- Replay on the read-only 2026-12-12 journal copy reproduces the phase 3b
  baseline exactly: 955 comparable checks, 954 agree with the actuated bomb,
  450 with the arbiter's own choice, the same three difference groups
  (transmute hold, two guessed-floor keeps).
- Tests: `test_policy_autofire` 48 -> 70 (new `DeepResourceOrderTest` and
  `ExpFloorGuardTest`, the latter including a parity check against live's
  `bp.exp_floor_block`), `test_policy_facts` 21, and the rest as recorded in
  the PR body; full suite file by file on triton under
  `systemd-run --user --scope -p MemoryMax=3G -p MemorySwapMax=0`.

### Phase 2: merged the live base `dbcab11` and ran the migration dry run

- Merge (`10a7dfb`): `fork/saturn-autoplay` at `dbcab11` into
  `arch/p2-strategy-source` (the live base moved from `df09028` to the
  `dbcab11` head the coordinator named: 51 commits, including
  `DEEP_RESOURCE_BOMBS` and the deep order's Exp floor limit, `SUIT_SWITCH`
  and the drone suit pairs, saved-settings salvage, the tapper's minimum
  press, the item bag and the target changes). Conflicts kept both sides:
  `config/user_overrides.py` (the strategy section cleaner and the one-shot
  load next to `DROPPED`/`_salvage`) and the plan's implementation status
  table (the phase 2 row with its review note plus the 3a-4d, platinize and
  inverted-hold rows). Prestige paths untouched; the strategy mirrors keep
  the new live settings where the plan puts them (`DEEP_RESOURCE_BOMBS` ->
  `bombs.order` in phase 3, `SUIT_SWITCH` and the pairs -> suit rows in
  phase 4; no half-used store field yet).
- Dry run on copies of the live saturn files (`~/scratch/merge-dryrun/`,
  taken 00:09; `config.settings.BASE_DIR`/`TEMP_DIR` and
  `strategy.BASE_DIR` pointed at a scratch root, source hashes checked after):
  `load_user_settings` drops nothing and warns nothing (the salvage path of
  `4604169` is not needed for this file); the migration writes only the
  `strategy` section; the record is `deep`, `floor_mode` `stars` (override),
  `prestige.rule` `never`, and the first `[STRATEGY]` record line reads
  `[STRATEGY] deep: prestige never (PRESTIGE_TARGET_LEVEL)`; the six policy
  switches mirror unchanged.
- Tests: new `test_the_live_2026_12_12_settings_survive_the_migration` with
  the fixture `tests/data/strategy/live_2026-12-12.json` pins the same
  section and the phase 1 parity on that file; `MigrationTest.migrate` takes
  the legacy settings values as a parameter.
- Verified: named modules and the full suite file by file under
  `systemd-run --user --scope -p MemoryMax=3G -p MemorySwapMax=0` (counts in
  the PR body). Unverified: nothing has run in game; the deploy check stays
  the `[STRATEGY]` line and the backup of the two live files.

## 2026-12-12

### Inverted hold: phase timing from the auto-fire timer bar (off by default)

Branch `feat/hold-phase-calibration` (on `feat/inverted-hold` f1464f3), not
deployed, not enabled: `TRANSMUTE_HOLD_HAND_TIMING` keeps its default
`mark`. Design and model: [INVERTED_HOLD.md](INVERTED_HOLD.md) section 12;
measurements: DEVELOPMENT_NOTES "Auto-fire timer bar and bomb landing".

- Problem (owner 2026-12-12): pressing on the mark is too slow (0.87
  clears/s), fixed gaps drift through the window (a 0.6 s pulse left 105 of
  109 frames unmarked). The timer bar on the auto-fire button shows the auto
  cycle's phase.
- Measured from the 2026-12-12 floor 2 recordings (v1 Plenty, v2 Transmuter
  on auto): bar ROI (92,1042,148,1048), linear fill (0.514 s x fill +
  0.019 s), the auto bomb lands on the bar-reset frame, period 0.582 s (sd
  0.018), refill 0.450 s after a clear. One frame predicts the next landing
  to 18 ms (p95).
- New `features/hold_phase.py`: `read_fill`, `phase_of`, `field_state`,
  `PhaseClock` (anchor, online period, `plan` with the refill gate, latency
  resync from a seen clear). New `tools/phase_calibrate.py` (clip report;
  `presses` mode for the v3 clip's latency and screenshot age).
- `TRANSMUTE_HOLD_HAND_TIMING` gains `phase`; new live settings
  `TRANSMUTE_HOLD_PHASE_OFFSET_MS` (60, 0-1500) and
  `TRANSMUTE_HOLD_PHASE_LATENCY_MS` (300, 0-2000) in the registry `floors`
  section and `LIVE_KEYS` (dashboard form from the registry). No migration:
  the new choice and keys have defaults that change nothing.
- Worker: the phase press runs after every existing gate on its own fresh
  frame and goes out on that frame only when due within 40 ms; otherwise the
  next step is timed to capture just before the tap and gates and re-plans
  on its own frame. No sleep between a frame and its tap (review PR #12,
  first version slept on a pre-sleep frame). The restore, acquire-hook,
  owner-pause and rainbow rules are unchanged. Prestige code is not touched.
- Verified: `tests/test_hold_phase.py` (bar reader on 6 bar fixtures, 2
  field fixtures and synthetic bars, phase math, refill gate, period and
  latency resync), `tests.test_transmute_hold.PhaseTimingTest` on a
  simulated game (every press lands 0-0.133 s after an auto landing; 150 ms
  offset -> every other tick; 14 kinds of change during the wait each
  prevent the tap; fallback; resync converges from a wrong latency; zones;
  summary), registry, settings API and dashboard schema; full suite run.
  Fixtures: `tests/data/hold_phase/` (130 KB, manifest names clip and
  frame).
- CodeRabbit (PR #12): the period follows the game speed from the bar's
  slope (three agreeing readings re-seed it, faster or slower); the
  unreadable-bar fallback press sets the refill gate; `phase_calibrate`'s
  screenshot age matches only frames before arrival within 0.5 s and
  reports no age when two bar passes match; the master switch is the first
  check of the authorising step (test added).
- Test memory (PR #12, a reviewer's run OOM-killed triton): `_InvEnv` and
  `_Env` patched `transmute_hold.read` with a Mock, which kept every call's
  900x1600 frame in `call_args_list`; the simulated-game tests made that
  2.5 GB for `tests.test_transmute_hold`. Now plain functions: 110 MB (base
  224 MB); simulated runs are capped at 2000 steps.
- Press length: `TRANSMUTE_HOLD_HAND_PRESS_MS` stays the live press length
  (a zero-distance swipe); a change restarts the phase latency estimate.
  Control run 2026-12-12 evening (transmute-hold session): a 100 ms swipe
  fires in Fire Slow (3/3, set dark ~0.4 s after the swipe starts),
  `input tap` does not (0/7).
- Period tracking redone (Sonnet review, PR #12: a 15-20 % dead zone
  between the 20 % slope re-seed and the 15 % whole-tick tolerance, and
  false re-seeds under capture jitter): a least-squares fit of capture time
  over an unwrapped cycle count across a 4 s window replaces both. Steady
  bar with +-60 ms jitter within 2.8 %; changes of +-16-20 % and to 0.40 /
  0.80 / 0.291 s within 0.6 % after ~4 s (INVERTED_HOLD 12 has the table).
- Latency measured (v3, 5 presses): from frame arrival to the hand clear
  0.240-0.355 s, median 0.257, sd 0.042; `TRANSMUTE_HOLD_PHASE_LATENCY_MS`
  default 300 -> 260. The phase clock now stamps frames at their arrival
  (the passive tap keeps the pre-capture `since`), the clock the latency
  was measured on. `tools/phase_calibrate.py presses` matches each press
  frame into the video (field signature + bar fill) instead of aligning
  host and video clocks (screenrecord starts ~0.35 s late).
- `phase_calibrate presses` keeps field signatures only for frames within
  +-2 s of each press (~2.6 MB per press, flat with clip length; Sonnet
  review PR #12).
- Live trial 1 fixes (INVERTED_HOLD 12): the press step plans the next tap
  and times the next capture to end there (was: capture at once, then the
  press slipped a tick - every other tick live); tap lateness EWMA; the
  period fit counts one-frame-per-tick gaps by rounding (6 s window; it
  never ran live); the latency resync no longer pulls to the bracket middle
  and drops presses with no clear by 0.45 s (it drifted to 280 ms against
  226 measured); latency default 260 -> 230 ms; `phase_calibrate` skips a
  press without `frame_ts`. A test-harness clock bug (`clock += step()`)
  had hidden the capture and tap time from the simulated tests. Simulated
  at the trial's timings: 1.57 presses/s (every tick 1.67), median landing
  +60 ms, 99.9 % in the window.
- Sonnet review (0bada28): documented the period-fit limits (aliasing;
  at one frame per tick a change is followed only between ~0.75x and ~1.5x,
  outside it the clock keeps the old period); unit tests for `_phase_nap`
  and the lateness EWMA bounds (`_note_late`).
- Live trial 2 fixes (INVERTED_HOLD 12): still every other tick live (0.90
  presses/s) - not the refill gate (it blocked none of 134 next ticks) but
  late press timing from a delay outside the step; the lateness EWMA
  measured its own compensation and learned only from presses. Now integral
  control over every timed capture (pressed or not). Reproduced with the
  real step() and the trial's timings (0.90 presses/s); fixed: 1.43-1.49 in
  the same simulation. Latency default 230 -> 235 ms.
- Trial 3 (4f0dcae): 1.04 presses/s, landing +64 ms; the missed ticks
  were timing spread (capture time, loop jitter), not gates. Wait window
  (coordinator 2026-12-12): captures aim 50 ms early and a gated frame may
  wait out up to `PHASE_WAIT_MAX_S` 100 ms from its arrival (interruptible
  by the stop event and the acquire hook; every condition that needs no
  frame re-checked after the wait; frame age at the tap <= capture time +
  W). Simulated at the trial-3 timings: 1.03 -> 1.42 presses/s. Per-step
  debug trace behind `OBELISK_PHASE_TRACE`.
- Clock-driven phase pressing (owner 2026-12-12 / 13; replaces the wait
  window of 4d5fcbc): captures only sync the PhaseClock and arm the gates
  for 0.6 s; a scheduler thread presses at auto landing + offset - latency
  every tick on the monotonic clock, with only non-frame checks before each
  press. Documented as the exception to the precaution-shot rule
  (INVERTED_HOLD 12). Rainbows are no stop in the phase path (logged per
  press). The sync reuses the star stream's frames (new
  `star_stream.wait_frame`), else captures itself. Latency resync: only
  frames captured after the tap, edge-targeted moves. Simulated with trial
  3's timings: 1.67 presses/s (every tick), 100 % in the window.
- Review (Sonnet, ff1b49f): a stream frame older than GATE_VALID_S is
  never a sync frame (`wait_frame(max_age)`); the stream wait ends when its
  next frame is due, and after a miss the worker probes without waiting;
  `step()` disarms in a `finally`; rate-limited scheduler error log; the
  scheduler also refuses after a stream frame off the mine
  (`star_stream.off_mine_since`); tests for `_publish` / `wait_frame`.
- Not verified: phase timing live after these fixes; whether the every-tick 0.133 s window
  is reliably reachable with the measured latency jitter;
  no live run. Pulse timing (Plenty on auto, hand Transmuter, offset ~0.51 s)
  is a follow-up.

### Phase 4b: merged the latest live base `8e8e904`

- Merge (`4a2d7c3`): `fork/saturn-autoplay` `8e8e904` (PR #5 bomb cutover and activities shadow, PR #6 chain-drone tables) into `arch/p4b-floor-cutover`, after the parity fix `9e70210`.
- Conflicts: `features/policy/strategy.py` kept the platinize `min_floor` and the 4c `_chain_fields`/`_drones_fields` (one duplicated `min_floor` line removed); `docs/PROJECT_CONTEXT.md` kept the combined feature line and the 4a/4b heading; `docs/CHANGELOG.md` kept both sides; `.cq/queue-evidence/.../report.md` stays deleted (absent from `MERGE_HEAD`, deleted on live).
- `.cq/queue-evidence/`: the merge only takes the live deletion; no queue evidence is restored on this branch.
- Tests after the merge: parity, policy, actuator, autoplay, arbiter/cutover, strategy store, chain/drone tables, suit protocol, mine holds and replay modules, then the full Python suite file by file (72 files, 1804 tests, 0 failures) and 74 JS tests.

### Phase 4b parity: star sign re-read and mode-aware buff parks

- Problem: 4b replaced `floors.manage_star_floor()`, the only writer of the
  remembered star sign list. A `star_park`/`star_follow` claim therefore kept
  the last panel reading forever: a deeper star floor that appeared after the
  last look was never learned, unlike live `stars` (which re-reads every
  `SIGN_RECHECK_S`, 600 s). The claim also called `star_park` a buff park in
  every mode, so `stars` published `floors._buff_parked` for what live treats
  as a normal follow, while `happybot`-style modes could move a buff park to
  a deeper known sign.
- Change (branch `arch/p4b-floor-cutover`, commit `9e70210`):
  `floors.refresh_sign_floors()`
  makes one verified panel visit through the same `_open_panel` seam (World 1,
  then World 2 when reached; a failed frame leaves the remembered list
  unchanged) and closes the panel, without moving. `_step_star_floor` calls it
  when a star claim is active or no list has been read and the list is older
  than `SIGN_RECHECK_S`, then takes a fresh snapshot and decides again.
  `star_park` keeps `Claim.buff_park` true only in the `_buff_only` parking
  modes; there an existing park holds even when a deeper sign is known, while
  `stars`/`platinize` follow the deepest usable floor on the re-read.
  `floor_actuator._sync_legacy()` uses that flag, so a `stars` `star_park` is
  a final follow view, not a buff park; old journal claims without the field
  keep the old park reading. The reverse-shadow owner map already maps both
  star activities to `star`; the replay claim comparison ignores the new
  optional field when absent from an old record.
- Tests: `tests/test_star_parity.py` (deeper sign after the last read moves at
  the next re-check under `stars`; a fresh list is not re-read; a failed frame
  leaves the list; the legacy owner maps both star activities; a `stars`
  priority claim is not a buff park), plus mode cases in
  `test_policy_activities.StarParkModeParityTest` (happybot keeps a park with
  a deeper sign, `stars` follows, buff end releases) and
  `test_floor_actuator` (the `buff_park` legacy view).
- Verified: named modules and the full Python suite file by file under
  `systemd-run --user --scope -p MemoryMax=3G -p MemorySwapMax=0` (counts in
  the PR body); JS is unchanged. Unverified: no game run; the first live
  `star_floor` check should show one `[FLOORS] star floor panel refreshed`
  line and the claim should move to the deeper floor on the next step.

### Phase 4b review follow-up 3: sign refresh guards (commit `03bb74c`)

- Problem (Sonnet ITERATE on `45751cf`): the parity refresh opened the floor
  panel without the live star step's guards. `_star_signs_due` fired for any
  claim when `_sign_floors` was empty and old enough (after a restart,
  `reset_after_prestige`, or a verified read that found no star floor), and
  `_open_panel` taps PANEL_BUTTON before it can validate the title. A
  rainbow/Grainbow, target, delve or prestige claim on a non-mine screen or a
  drone-paused rainbow floor could therefore tap the panel button and end the
  Grainbow pause.
- Change: `_star_signs_due` reads the panel only for a `star_park`/
  `star_follow` claim, or when no activity claims the floor and the list is
  empty; any other claim never refreshes. (`climb` was included by mistake;
  follow-up 4 makes it the free-floor exception.) `refresh_sign_floors()` now
  runs the
  live guards before `_open_panel`: it skips when `drone_pause._last_mode` is
  not `None`/`"off"` and `catcher.rainbow_lasting() > 0` (the Grainbow floor,
  not the general rainbow rule), and it skips when a fresh `screen()` is
  missing or `floors.on_mine(gray)` is false. A skipped attempt leaves
  `_sign_floors` and `_sign_floors_ts` untouched and taps nothing.
- Tests: `tests/test_star_parity.py` adds `StarSignsDueGateTest` (every
  non-star claim false; no claim plus an empty list due; a fresh list not
  due), an off-mine frame test, a paused-rainbow test that asserts the screen
  is not even captured, and a `_step_star_floor` sweep over grainbow, target,
  delve, contract and prestige claims with an empty list that asserts no taps.
- Verified: `test_star_parity` 12, the key affected modules 359/77, and the
  full Python suite file by file (72 files, 1810 tests, 0 failures) under the
  3 GB cap. Unverified: no game run; the guard's live effect on a real
  Grainbow pause.

### Phase 4b review follow-up 4: cold-start star read (commit `c2aa918`)

- Problem: #8 was deployed live as `8497580` and rolled back after 16 minutes
  (`dc63c2a`). After a restart, `_sign_floors` was empty and `arbiter.decide`
  returned the free-floor fallback `climb` (`{'activity':'climb',
  'floor':'free','why':'no activity claims the floor'}`). Follow-up 3 treated
  every non-star activity name as a floor owner, so `_star_signs_due` returned
  false forever, no sign was read and no star claim was made. Floor Auto
  stayed on and the game descended to floor 72 (`[WF] floor claim: climb ->
  floor Auto on`).
- Cause: `climb` is not an owner; it is `activities.climb()`, the free-floor
  fallback for "no activity claims the miner". Live `manage_star_floor` reads
  the signs on the first pass after a restart because its `following` branch
  is due whenever `_sign_looked` is 0. The timestamp was already due in the
  new path; the claim-name gate blocked it before the timestamp check.
- Change: `_star_signs_due` reads the panel for a `star_park`/`star_follow`
  claim, or for a free floor (`claim is None`, activity `climb`, or claim floor
  `FREE`) with an empty remembered list. Floor-owning claims (rainbow/
  Grainbow, target, delve, contract, prestige, hold) still never refresh. A
  free floor is read only when the resolved strategy mode follows stars now
  (`floors.active_priority()`: stars/platinize always, progression/pets/
  happybot after the climb floor, the veinmorph/delve_stars resolution), the
  same `following` test legacy uses before it opens the panel. Leveling and
  contracts without an excess Veinmorpher never visit. The first cold pass now
  reads the signs and re-decides; in `stars` the `star_follow` claim targets
  the deepest usable floor, as live does.
- Floor Auto direction checked: `climb` has floor `FREE`; `actuator.plan`
  turns that into `AUTO`, and `reconcile` calls `_auto(True)` ("floor Auto
  on"). That enables the game's auto-descend, so floor 72 is deeper, not a
  reversal. A test pins Auto ON for `climb`; no model change was needed.
- Tests: `ColdStartStarTest` drives the real `_step_star_floor` from a fresh
  state (empty signs, no claim memory, `stars` mode) and asserts one panel
  read, signs recorded and a `star_follow` claim for floor 55.
  `ColdStartParityTest` runs legacy `manage_star_floor` and the new step from
  the same cold state: both read once on the first pass and not on an
  immediate second pass. `StarSignsDueGateTest` pins `climb` as due in a star
  mode and not due in leveling/progression before the climb; a
  `_step_star_floor` test asserts those modes make no panel tap on a free
  floor. `test_floor_actuator` pins the Auto direction.
- Verified: cold-start/parity tests 17, key affected modules 431, full Python
  suite file by file under the 3 GB cap (74 files, 1953 tests, 0 failures).
  Unverified: no game run; the automator restart check is the live
  confirmation.

### Platinize preset: lowest Stone floor, no contract jumps, no Exp

- Owner 2026-12-12, branch `arch/preset-platinize` off PR #8 head `2de6c9a`: a
  new `platinize` preset for platinized statue resources. It extends `deep`
  and never prestiges: permanent star tracking on the lowest Stone floor
  (1-8; owner: "more time on 2 and less on 5"), Star Park and star follow,
  Stone veins after the Veinmorpher (which goes first), no station rainbow,
  no contract jump (`hold`/`delve` off) and no Exp row. The preset is shown on
  the Strategy card; nothing migrates into it.
- `config/strategies.py`: `platinize` in `FLOOR_MODE_CHOICES`,
  `FLOOR_MODE_ACTIVITIES` (`_STAR`) and `PRESET_NAMES`; preset data with
  `floor_mode: platinize`, the activity flags, `buy.contracts_on` /
  `buy.exp_gain_rush` false, `bombs.order` veinmorph then resource excess then
  resource available, an empty park and `bombs.exp.min_floor: 60` (no Exp row;
  the minimum also blocks the 3x-buff Exp pick without the user's
  `EXP_MIN_FLOOR`). `features/floors.py` maps the mode to `always` and adds
  `StarPrefer`, so platinize (and the sibling setting `stone_lowest`) picks
  `inside[0]` instead of the deepest floor. `config/registry.py` gains the
  `stone_lowest` choice and the retired `FLOOR_PRIORITY` choice/hint.
- Exp path: the preset has no Exp row, so only the 3x Experience buff can pick
  Exp. The preset's own `bombs.exp.min_floor` (60) blocks the buff below the
  floor and on an unknown floor, independent of the user's `EXP_MIN_FLOOR`;
  `floors.exp_floor_min()` uses the higher of the two in the live post-filter,
  the policy buff row receives the same minimum, and the arbiter's final Exp
  floor block replaces an Exp pick from any row (including an unknown floor).
  Stone floors 1-8 are blocked. Other presets keep the buff-driven Exp (their
  minimum is 0).
- Tests: `test_policy_activities.PlatinizePresetTest` (activity data, bomb
  order without Exp, floor minimum, record, no migration), `StonePickerTest`
  (lowest Stone in the mode and the setting, plain `stone` unchanged),
  `test_strategy_store.PresetShapeTest.test_the_platinize_preset_is_on_the_card_and_never_prestiges`.
- Not verified: no live game run; the preset is not switched on.

### Contract hold precedence (owner C1)

- Owner 2026-12-12: a 45 s contract hold is short, so a `target_farm` (or
  `star_park` / `vein_spend`) claim does not cut it. The active `delve` claim
  stays just below `prestige` until its expiry; only then does normal order
  return. While a higher claim waits, `delve` starts no NEXT hold, so the
  waiting claim takes the floor when the current one expires.
- Phase 4b's `delve_active` uses the same three waiters as live
  `floors.floor_waiter()` (armed target incl. climbing, star buff, Veinmorpher
  excess) and leaves `floor_hold_until` untouched, so a running hold finishes.
- Tests: `test_policy_activities.ContractHoldPrecedenceTest` (active hold
  before an armed target, target after expiry and no new delve, next hold when
  no waiter, star park and vein excess wait) and
  `test_veinmorph.ContractHoldPrecedenceTest` (workflow gate); the parity test
  compares the three waiters with `floors.floor_waiter()`.

### Phase 4b review follow-up 2 (Muse)

- **Muse B1-cycle, unowned delve gate token.** The one-shot
  `state.delve_claim_queued` token had no run identity: any `delve_active`
  gate check within 60 s consumed it, including a scheduler-started
  `contracts_delve` or the claim run's own inner re-check, and a
  duplicate-dropped queue could expire with the hold live and no retry.
  `queue_run` now takes a `claim_token` bound to the trigger entry (a
  duplicate hands it to the existing queued/next run), and `_run_queue` sets
  `state.delve_claim_run` for that run only. `_cond_delve_active` checks the
  run flag (not a time token), so inner checks pass and scheduler runs wait
  for the hold. `_queue_delve` requeues when the hold is live but no jump
  landed and no claim-owned run is pending; a busy retry carries the newer
  token forward. Tests: duplicate-dropped queue, scheduler run in the window,
  inner re-check, running-workflow next run, and the normal claim -> queue ->
  run cycle in `test_autoplay.QueueRunTest`; the full cycle in
  `test_floor_actuator`.
- **Muse M5, refused Deep Delve queue.** `reconcile` queued the jump after
  turning floor Auto off, so a refused queue left Auto off. It now queues
  first and, on refusal/failure, returns without touching Auto or publishing
  a hold; only an accepted queue publishes the claim and turns Auto off.
  Test: `test_a_refused_delve_queue_leaves_auto_alone`.
- **Muse B2-residual, owner maps.** `arbiter._CLAIM_OWNER` maps `hold` to
  `floor_auto` (was `star`) and gains `vein_spend -> star`; it now agrees with
  `tools/strategy_replay.CLAIM_LEGACY_OWNER`. Test:
  `test_claim_owner_maps_agree_with_the_replay`.

### Phase 4b review follow-up 1 (Muse and CodeRabbit)

- **Muse B1, Deep Delve deadlock.** `_queue_delve` now queues the run first and
  sets `floor_hold_until` only after `queue_run` accepts. The run it queued
  gets one pass through the `delve_active` gate (`state.delve_claim_queued`,
  a 60 s one-shot token; superseded by review follow-up 2's run-bound
  `delve_claim_run`), because the run is asynchronous and the hold is already
  in the future when the gate runs; later checks wait for the hold.
  `_sync_legacy` no longer writes the hold before the queue. Test: the full
  claim -> queue -> gate -> blocked cycle in `test_floor_actuator`.
- **Muse B2, reverse shadow.** `arbiter.legacy_owner` maps
  `holding the floor for <activity>` (star -> `star`, target -> `target`,
  delve -> `contract`, rainbow -> `grainbow`, climb -> `floor_auto`). The
  guard checks trip/pause before the claim hold. Tests: every activity's
  owner and the trip/pause precedence in `test_floor_actuator`.
- **Muse B3, stuck park.** A `star_park` with a buff but no known star floor
  now moves to the remembered parked floor instead of holding Auto off on
  whatever floor the miner is on; `move_to` reports "on floor" when already
  there. Test: `test_policy_activities`.
- **Muse B4, tap safety.** A MOVE is refused (held, Auto off) when the current
  floor is not exact (guard 1) or while `smart_craft_trip` is set. Tests: the
  guessed-floor and trip cases in `test_floor_actuator`.
- **Muse M1.** `reconcile` returns on "paused after current" before publishing
  a claim; a paused tick changes nothing. Test:
  `test_paused_does_nothing` now asserts no publication.
- **Muse M2.** `targets.publish_claim` does not overwrite a higher held claim
  (star park, delve, rainbow); the floor manager recomputes on its next run.
  Tests: `test_targets.PublishClaimGuardTest`.
- **Muse M3.** `arbiter.compare_star` uses the actuator's vocabulary
  (`floor Auto off/on`, `contract floor hold`, `Deep Delve jump requested`,
  `paused after current`), so the star reverse shadow can report differences
  again. Test: `test_arbiter.test_star_moves`.
- **Muse M4.** Trip and pause outrank the claim hold in
  `floor_auto._blocked`, before `restore_after_restart`; the reverse shadow
  sees the real reason. Test: `test_trip_and_pause_outrank_the_claim_hold`.
- **Muse m1.** The failed-MOVE retry is documented in `reconcile`: the
  target's reached mark and the legacy views update only after success, so the
  next tick retries. (m2 is subsumed by B1.)
- **CodeRabbit F2** is the same deadlock as B1 (fixed above).
- **CodeRabbit F4.** `_step_star_floor` calls `_note_hit` only for a result
  starting "moved"; an "on floor" confirmation is not a watch hit.
- **CodeRabbit F7.** A failed `beliefs.snapshot()` logs "floor claim skipped:
  beliefs unavailable" and returns without touching the floor; `pre` cannot be
  unbound. Test: `test_star_step_leaves_the_floor_when_beliefs_are_unavailable`.
- **CodeRabbit F1, F3, F5, F6 (base code).** `floors.resume_drones_for_leaving`,
  the `tap_while_lit` test and its `_wf_screen` color path, and
  `core/tapper._before_tap` logging are saturn's (`1a492fc`, `d266701`);
  no branch edit. Listed for the automator.

### Star park: hold only while the read floor is the parked floor (4a mirror)

- Live 01995ed (owner, 2026-12-12 20:21): after a test session moved the
  miner to floor 2 while the follower still remembered 46, both shortcuts
  trusted the remembered floor. `floors._off_park()` now blocks them when the
  exact `detect_floor.known_floor()` differs; a guessed or unknown floor
  changes nothing.
- Phase 4a mirrors the rule in `activities._on_park()`: `star_park` and
  `star_follow` count as parked only while the exact read floor equals
  `parked_floor`. A mismatch claims the parked/target floor again (a move); a
  guessed floor still holds. Phase 4b's actuator applies that move (or holds
  when the read floor matches). The reverse shadow now recognises the two
  follower hold strings (`following star floors`, `still the deepest star
  floor`), so a disagreement is journaled instead of silence.
- Tests: `test_policy_activities.OffParkTest` (park and follow move back,
  guessed floor holds, no known star floor does not hold, parity with
  `floors._off_park()`), `test_floor_actuator` (off-park move and on-park
  hold), `test_arbiter_cutover.StarReverseShadowTest`.
- Review follow-up 3 (Sonnet PASS note, non-blocking): with no star floor
  known but a remembered park, `star_park` and `star_follow` now both hold on
  the exact park; off it the buff returns and the follower releases to Auto.
  `PROJECT_CONTEXT.md` states the intentional difference, and
  `test_policy_activities.OffParkTest` pins both cases.

### Phase 4b: rebased on the live cutover base

- Merged `fork/saturn-autoplay` at `39fd7b2` (through PR #5's `a740e7f`) into
  PR #8. Conflicts kept both sides: the arbiter keeps live's cutover bomb
  decision plus the 4b preset Exp floor block and claim owner map; `floors.py`
  keeps live's `_off_park`/`floor_waiter` and restores the platinize
  `FLOOR_PRIORITY_MODES`, `StarPrefer`, `stone_lowest` picker and preset Exp
  minimum; the arbiter tests read the cutover `bomb` field.
- The floor actuator remains the live change. Full suite and JS counts are in
  the PR body. Verified on 2026-12-12: key modules `Ran 786 tests`, `OK
  (skipped=1)`; full suite file-by-file under the 3 GB cap, 70 files, `Ran
  1731 tests`, 0 failures; JS `74 pass`. Nothing is verified in game.

### Live merged into phase 4c: settled grid read, the live interim pair switcher, PR #3

- Merged `fork/saturn-autoplay` (`1364c36`, `d0c4e5c` and the earlier live work).
- `features/drone_suits.py` keeps both actuators as each came: this branch's table actuator (`ensure`/`unequip`, off behind `SUIT_ACTUATE`) and the live interim pair switcher (`manage_pair`/`queue_when_due`, off behind `SUIT_SWITCH`). They are gated separately here; phase 4d makes them mutually exclusive, so never enable both on this branch (noted at the code).
- The whole-grid reader and live's `_fresh_grid(screen, sleep)` arrived with the interim: a frame right after a tap can read as "Suits grid not read" or "slots full but not capped", so the read is retried every 0.3 s for up to 1.5 s and a frame that stays inconsistent is saved under `temp/suits_fail/` (live 2026-12-13 00:38).
- `features/workflows._step_exp_autofire` now has live's interim call (`manage_pair`, `queue_when_due`) beside this branch's floor-check `ensure`.
- Docs: the CHANGELOG, DEVELOPMENT_NOTES and implementation-plan conflicts resolved by keeping both sides (this branch's 4c notes, live's 2026-12-12 sessions, the phase-2 note on the live settings and live's 4d/platinize/inverted-hold status rows).
- `tests/test_strategy_store.py`: live's `test_the_live_2026_12_12_settings_survive_the_migration` came in expecting the phase 2 store and failed here, because the 4c migration claims `chain.default`, `chain.run_floor`, `drones.pause_below_floor` and `drones.suit`. It now keeps its intent (every setting 4c does not own stays as written) and pins those four as overrides, with `DEEP_RESOURCE_BOMBS`, `SUIT_SWITCH` and `EXP_MIN_FLOOR` still plain settings.
- Verified after the merge: full Python suite 1600 tests OK (1 skipped), node 74/74, `OBELISK_NO_DEVICE=1`, 3 GB cap; no game action.

- Owner 2026-12-12 ~22:15 (live a4052c1, deployed 22:08): "Change the drone setup when star chasing. Replace starburst with elixir. Keep void."
- Change: the Veinmorpher (star-chasing) pair is **Void + Elixir**; Plenty stays Chain Bomber + Midas. `config/strategies.py` `SUIT_PROTOCOLS["stars_gold"]` (label and row) and `features/drone_suits.PAIRS["veinmorph"]` (the live interim) both say so, so the shadow decision and the interim's action keep naming the same pair. Turn-around from the earlier plan: Elixir is now kept while the Veinmorpher runs (its buffs keep running through star chasing) and freed while the Plenty pair is worn, which is when the 3x Exp and the 10x Bomb Recharge buffs stop. Design `docs/DRONE_SUIT_PROTOCOL.md` (pairs, F13, 2.4 rows 4/6/7, section 4.6 retitled "Elixir is kept while the Veinmorpher runs", the 5.2 test plan, cutover, Q3/Q5/Q9 and the withdrawn put-Elixir-back note) and the same doc change is pushed to PR #9's branch. Tests: `test_policy_chain_drones.SuitTableTest` (Void + Elixir) and `test_drone_suits.PairTest` (the interim swaps to Void + Elixir; an unowned Void leaves Elixir worn).
- Verified: full Python suite 1616 tests OK (1 skipped), node 74/74, `OBELISK_NO_DEVICE=1`, 3 GB cap. `test_drone_suits.InterimPairTest` also guards the parity: the interim's `PAIRS` and the protocol's `stars_gold` rows must name the same pair per bomb, so a future change cannot drift one side. Unverified live: a mixed floor that alternates Plenty and Veinmorpher now changes two slots per switch (four taps), so watch the hold and interval in the journal.
- Review follow-up (Sonnet PASS on `e4f38d8` / `7c53f74`): four leftovers in the design still named the old Starburst pair. F3 now says Void was the suit not owned (Elixir already was, and the protocol needs Void alone), Q8 asks whether Void is owned, the collection checks A3/A4 name Void and Elixir, and 2.4 row 6 says the Veinmorpher pair frees whatever else is worn. The same text is on both branches; docs only, no test change.

### Phase 4d: the drone suit protocol (shadow by default)

- PR against `arch/p4c-chain-drones` (phase 4c, PR #6), branch
  `arch/p4d-suit-protocol`; the design is `docs/DRONE_SUIT_PROTOCOL.md`
  (PR #9), now in the branch with the collection run's answers (Q1, Q6, Q8)
  and an implementation section 8.
- Problem: the 4c suit rows name one suit at a time and the actuator read
  only the Suits grid's first row, so with Elixir worn in row 2 a swap saw a
  free slot, tapped a suit the game rejects ("Capped!") and reopened the
  Drones menu on every floor check. The live bot's interim pair switcher
  (`SUIT_SWITCH`) fixed the read; 4d makes the protocol a strategy row.
- Change: `drones.protocol` (`stars_gold`: Plenty -> Chain Bomber + Midas,
  Veinmorpher -> Void + Starburst; `off`) replaces `drones.suit`,
  `drones.plenty_suit` and `drones.chain_restore` (store version 4 maps them,
  with a warning). The decision (`features/policy/drones.suit`) returns the
  pair, its urgency (a golden clear) and the row, with guards for the
  owner's pause, an "off" protocol, a guessed floor and the rainbow activity.
  `features/drone_suits.settle()` replaces `ensure`/`unequip`: a new pair
  must hold 75 s, every attempt starts 120 s, repeated failures back off to
  30 min, a pair in place is rechecked after 30 min, one slot changes at a
  time, a failed equip puts the freed suit back once and a locked target is
  skipped with a notice. The reader is the whole grid anchored on the panel's
  top border; a grid that does not read consistently gets no tap. The golden
  clear wears the Plenty pair urgently (no hold) and there is no put-back
  row. Once `settle` is the actuator, the workflow's auto-fire step settles in
  the same step (owner: the immediate flow); the interim keeps its queued
  `floor_manager` run for as long as it is the one acting.
- Shadow, with the live interim kept: Tuning `SUIT_PROTOCOL_ACTUATE` (default
  off, live) keeps the Drones menu closed while the decision is journaled
  (`suit_table`, `suit_urgent`, `suit_because`, `suit_actuate`, `suit_status`),
  and the interim pair switcher stays the only actuator (`SUIT_SWITCH`,
  restored from `79ae57f`: `manage_pair`, `queue_when_due`, the floor-manager
  queue). The two are mutually exclusive and never act on one call, each with
  its own clock: with `SUIT_PROTOCOL_ACTUATE` on, `settle` acts and every caller
  skips the interim; `SUIT_SWAP_MIN_INTERVAL_S` (the 4c `ensure()` interval) is
  retired, and `SUIT_SWITCH` stays a live Floors setting. The golden clear now
  passes `blocked="prestige"`, `blocked` is honoured for an urgent call too,
  and an exception inside a visit is stamped as a failed attempt. The floor
  check now calls `settle` in shadow too and journals `suit_status` plus the
  comparison pair `suit_interim` with `suit_switch`, so the shadowed protocol
  decision and the live interim's pair sit in the same journal record.
- Tests: `test_drone_suits` (grid, protocol actuator, shadow), `test_policy_chain_drones`
  (one per row, guard, hold, interval, back-off, shadow), updated
  `test_autoplay`, `test_drone_pause`, `test_replay`, `test_arbiter_cutover`,
  `test_strategy_store` (v3 -> v4), `test_strategy_adapter`. Verified:
  full Python suite 1587 tests OK and node 74/74, all under
  `OBELISK_NO_DEVICE=1` on triton; no game action was taken.
- Unverified: no swap has run under this actuator yet (shadow only); the
  pair's fuel burn and the golden clear's timing under urgency are unmeasured.
- Review round 1 (Sonnet, ITERATE on #13): the live interim was deleted, which
  would have left nothing switching after a deploy with `SUIT_PROTOCOL_ACTUATE`
  off. It is restored (`manage_pair` / `queue_when_due` / `switch_enabled`,
  `SUIT_SWITCH` live again) and the two actuators are mutually exclusive with
  separate clocks; `blocked` now beats `urgent` (the golden clear passes
  `blocked="prestige"`), a visit that raises is stamped as a failed attempt,
  and the floor check journals `suit_status` plus `suit_interim` /
  `suit_switch`, so the shadowed decision sits next to the live interim's pair.
- Review round 2 (CodeRabbit): (F1) a version-3 store seeds nothing from the
  old settings, so a removed `drones.pause_below_floor` override is not
  re-seeded; (F2) `tuning.SUIT_ACTUATE` is dropped on load and save with a
  warning (not migrated: `SUIT_PROTOCOL_ACTUATE` is a different switch and
  `floors.SUIT_SWITCH` is the live one) - left unknown it failed validation and
  silently dropped every other owner override; (F3) an urgent call skips a
  pair already on record; (F4) a caller stops its pass when a failed visit
  leaves the Drones menu open; (F5) `resume_protocol()` (pause -> running)
  clears the pair on record and restarts the hold; (F6) a forced bomb blocks
  settlement; (F7) the golden clear passes the strategy's own urgency
  (`drones.chain_clear`); (F8) the workflow's suit facts carry the hunting
  state. F9 is not a defect (the deep order already excludes the Transmuter in
  Plenty mode) and F10 was a live-code finding (`bomb_policy.exp_floor_block`
  ignored `resource_min` and a target's `saving`), fixed on live in `0d58b78`
  and merged here.
- Review round 3 (Sonnet PASS on `710e84e`, two non-blocking notes) and a
  second live merge: (a) in `_step_exp_autofire` the interim now runs first and
  the protocol's shadow decision (facts, `drones.suit`, the shadow `settle`)
  comes last in its own `try`, so a surprise in the strategy costs the journal
  line (`protocol shadow error ...`) and never the live switch; test
  `test_a_raising_shadow_still_lets_the_interim_run`. (b) Cutover notes in the
  design (5.5 step 3): the first swap after flipping `SUIT_PROTOCOL_ACTUATE` on
  can be up to a fresh 75 s hold away (the hold starts with the first want the
  protocol sees, and nothing has been applied; harmless, both tables name the
  same pair), and flipping back leaves both clocks alone. (c) `fork/saturn-autoplay`
  merged again (`6899b13`, `0d58b78` plus live's earlier settings salvage): the
  CodeRabbit F10 fix arrived as live's own `exp_floor_early_ok`, and
  `config/user_overrides.py` kept both live's `_salvage` loader and this
  branch's `tuning.SUIT_ACTUATE` drop (rerere resolved the same conflict the
  same way). Verified after the merge: full Python suite 1615 tests OK (1
  skipped), node 74/74, `OBELISK_NO_DEVICE=1`, 3 GB cap; no game action.
### Drone suits: actuation off by default (SUIT_ACTUATE, commit `7f36a90`)

- Problem (suit-protocol design review, `docs/DRONE_SUIT_PROTOCOL.md` on PR
  #9): `drone_suits.equipped` only reads the first Suits grid row. Elixir sits
  in the second row, so with Elixir plus another suit worn `swap` believed a
  slot was free, tapped a suit the game rejects ("Capped!"), and the failed
  attempt did not start `SUIT_SWAP_MIN_INTERVAL_S` - the floor check reopened
  the Drones menu on every tick.
- Change: a failed swap attempt now starts the minimum interval (the memory
  of the last change is set on failure too, in `ensure` and `unequip`). Suit
  actuation is off by default through the new Tuning setting `SUIT_ACTUATE`
  (live): with it off the suit table still runs and its answer is journaled
  (`suit_table`, plus `suit_actuate`), but nothing opens the Drones menu -
  the floor check, the golden-clear Chain Bomber swap and its restore all
  skip the actuator (`swap` itself refuses as the deepest gate). Existing
  configs need no rewrite: the key is new and absent means off. The full
  protocol (whole-grid read, slot header check, protocols as strategy rows)
  stays phase 4d.
- Verified: new `tests.test_drone_suits.ActuationSwitchTest` (default off,
  no menu while off through `chain_on`/`ensure`/`unequip`/`chain_off`) and
  `test_policy_chain_drones` actuator tests (a failed `ensure` and a failed
  `unequip` hold the next attempt; `test_autoplay` proves the floor check
  journals `suit_table`/`suit_actuate` and calls the actuator only with the
  setting on; `test_drone_pause` runs the golden clear with and without
  actuation; `test_replay` replays both the menu and the no-menu path on the
  golden fixtures). Full suite 1572 tests OK on triton, node 74/74; CI is
  recorded in PR #6.
- Still unverified: no live suit change was made or intended (actuation stays
  off until phase 4d); the second-row Elixir layout comes from the owner's
  report and the design review, not from a fixture in this repo.

### Phase 4c: Chain and drone tables (owner decisions f and j)

- Problem: the Chain bomb, the drone pause mode, the drone suits and the
  mine-hold floor rule each read a different old setting or workflow flag
  inline (`CHAIN_RUN_FLOOR`, `CRAFT_BUY_UPGRADES`, `GRAINBOW_CHAIN_SUIT`,
  `MINE_HOLDS_*`), so a mode change meant touching `features/floors.py`.
- Change: `features/policy/chain.py`, `drones.py` and `mine_holds.py` are the
  pure tables; `features/floors.manage_autofire` actuates their answers and
  keeps the old path as `legacy_chain` / `legacy_drone` in `last_trace` and
  the journal. Chain runs by default (always on crit floors and while
  Grainbow hunts), suits are Chain Bomber on a golden clear, Midas while
  Plenty is in use, Veinseeker otherwise, the right "Drones Paused" toggle
  follows `drones.pause_below_floor` (all drones paused on a read floor
  below it while Grainbow is off, running from it or with Grainbow on, left
  alone on a guessed floor), and the mine-hold worker reads one
  `state.mine_holds_allowed` field. The five old keys become strategy rows in
  store version 3 (migrated as per-preset overrides; the keys stay in the
  file until phase 6 and are hidden in the form). A new Tuning setting,
  `SUIT_SWAP_MIN_INTERVAL_S` (default 120 s), is the minimum between normal
  suit changes; the golden clear and its restore are urgent. The Grainbow
  run's suit swap is now `drone_suits.ensure`/`unequip` with the remembered
  suit instead of the old `chain_on`/`chain_off`.
- Live difference (owner decision f): Chain now runs on every
  crit-requirement floor ahead of `chain.run_floor` and `chain.default`
  (`features/policy/chain.py`, row 1). The crit floors are a Game fact from
  `ore_map.floor_mods` (43-44, 49-52, 55-58, 61-64), not a setting. With the
  live settings (`CHAIN_RUN_FLOOR` 55, `DRONE_PAUSE_BELOW_FLOOR` 62) live
  paused Chain on the "Super crit+ only" floors 43-44 and 49-52, and this
  branch runs it there; 55-58 and 61-64 already ran. The seeded rows reproduce
  the floor and default answers, so this one row is the intended change, not a
  drift. Owner 2026-12-11: Chain "can be flexible ... it must run where a floor
  has a crit requirement, to reduce missed ticks"
  (`docs/ARCHITECTURE_PROPOSAL.md` section 7.3 and section 10, table
  "Behaviour", row f: "flexible, running by default, always on
  crit-requirement floors").
- In production since 2026-12-13 ~04:19 (saturn): PR #6 merged as `8e8e904`,
  so the Chain, pause-mode, toggle and mine-hold tables actuate from the
  strategy rows while the suits stay shadow (`SUIT_ACTUATE` off) with the live
  interim (`SUIT_SWITCH`) as the only suit actor.
- Verified: new `tests/test_policy_chain_drones.py` (one per row and guard,
  the actuator interval), updated `test_mine_holds`, `test_drone_suits`,
  `test_drone_pause`, `test_arbiter`, `test_arbiter_cutover`,
  `test_strategy_store` (migration and version-3 upgrade), plus the existing
  strategy, settings, floor-auto and star-catcher suites. Full-suite result
  and CI are recorded in the PR.
- Still unverified: the suit rows' income effect is not measured; rows that
  only apply in a prestige run are unverified until the owner's upgrade tasks
  are done and a prestige run happens (none was induced). Live Chain pause
  and suit changes need the coordinator's comparison of the journal's
  `chain_table`/`legacy_chain`, `drone_table`/`legacy_drone`,
  `suit_table`/`legacy_suit` and `right_table`/`legacy_right` fields.

### Phase 4c review follow-up 1 (commit `3399885`)

- Problem: the coordinator's review round 1 (Muse M1-M5, CodeRabbit F1-F8)
  found gaps at the cutover edges: a table "leave it" was indistinguishable
  from no answer and tapped the pause-mode button, a malformed table could
  raise inside the floor check, a version-2 store could have its Chain and
  suit rows overwritten by a reseed, migration seeds outside a row's range
  failed the whole commit closed, `plenty_firing` claimed Plenty on a vein
  target, the arbiter published the mine-hold permission from stale beliefs,
  the hold permission outlived a floor change, and the suit actuator neither
  freed a remembered suit when the configured replacement moved out nor
  forgot its memory after a failed swap.
- Change: the actuator treats a `None` table answer as "leave it" (a
  sentinel marks no answer), guards the table calls with a legacy fallback
  and `last_trace["table_error"]`, passes the real pause flag from
  `grainbow_mark`, and makes `suit=off` disable the golden clear too. The
  Cherry toggle is the constant `drones.FIXED_TOGGLES` (owner 2026-12-12: it
  should always be paused; not a strategy field, setting, dashboard control
  or row with alternatives); while paused no toggle is tapped and the next
  active tick re-enforces it. A version-2 store seeds only
  `drones.pause_below_floor`; out-of-range seeds are dropped with a note.
  Only the floor check publishes `state.mine_holds_allowed`, now with
  `state.mine_holds_floor`; `arbiter._finish` journals but never publishes,
  and the worker denies a hold when `state.current_floor` differs.
  `drone_suits` frees the remembered suit instead of giving up when the
  replacement moved out, and clears the memory after a failed attempt.
- Verified: one new test per fix in `test_arbiter`, `test_mine_holds`,
  `test_policy_facts`, `test_strategy_store`, `test_drone_suits` and
  `test_policy_chain_drones`; full suite 1527 tests OK, node 74/74; CI on
  3.10/3.13/3.14 is recorded in PR #6.
- Still unverified: as for the phase 4c entry above (live Chain pause, suit
  and right-toggle comparison, prestige-run rows). `features/targets.py`
  findings F9/F10 are base code from the merged `saturn-autoplay` commits and
  are routed to the automator, not changed here.
- Delta review of `59063d0` (PASS, one minor): the suit row's `facts.live`
  passed neither `away` nor `hold_mode`, so the suit facts always read
  False/"off"; both call sites now pass them (commit `d3c5c84`), with
  `test_transmute_hold.ManageAutofireCallSiteTest.test_every_facts_call_carries_the_leave_and_hold_inputs`.
  Full suite 1564 tests OK, node 74/74.

### Drone right toggle: run the drones while a workflow leaves the mine (commit `bef9991`, wired in merge `8fd4f9c`)

- Owner 2026-12-12: drones must be running whenever any workflow takes the
  game away from the mine screen (menus, shop, bag, contracts); the
  auto-fired Transmuter has its damage turned off by a game setting, so with
  the drones paused it only wastes charges.
- Change: the top row of `drones.right_toggle` is now "leaving mine ->
  running", above the setting, Grainbow, guessed-floor and pause-floor rows;
  guard 6 (paused) stays first, so the owner's "Pause after current" taps
  nothing. `facts.live` takes `away` and `Facts` carries it. The wiring is
  the automator's hook (merged from `fork/saturn-autoplay` at `8fd4f9c`):
  `core.tapper.tap` runs `floors.resume_drones_for_leaving` before a tap that
  leaves the mine, and that function now asks the table with `away=True` and
  acts only on a "running" answer (its `last_trace` records `right_leave` and
  `right_leave_because`). `floors.manage_autofire` passes `away=False`: a
  floor check is not a leave.
- Verified: two row tests in `RightToggleTest` (pause floor and guessed floor
  run; paused wins), the hook's existing tests plus a `right_leave` assertion
  in `test_drone_pause`, and the merged focused suites (313 tests OK).
- Still unverified: live behavior needs the coordinator's run; the automator's
  own `_drones_paused` memory and re-pause on return are unchanged.

### Drone right toggle: the Transmuter on auto keeps the drones running (merge `ef40fc7`)

- Owner 2026-12-12 (live rule in `saturn-autoplay` `da87107`): the Transmuter
  does no damage (a game setting), so with it in the auto-fire slot and the
  drones paused nothing would clear. The table's right-toggle row order gains
  "Transmuter on auto -> running", above the setting, Grainbow, guessed-floor
  and pause-floor rows; directly above it is the planned inverted hold's row
  ("inverted" hold mode -> paused, because hand-fired Plenty clears while the
  hold runs; design only, `docs/INVERTED_HOLD.md` section 6). Its input is
  `facts.hold_mode`, fed by `floors.transmute_hold_mode(floor)`; today that is
  only "off" or the configured kind, so the row never fires.
  `floors.drones_wanted(floor, exact, applied)` mirrors the rule for the
  reverse shadow and `manage_autofire` passes `_applied`.
- Verified: `RightToggleTest.test_the_transmuter_on_auto_runs_above_the_pause`
  (below the pause floor and on a guessed floor; another bomb still pauses)
  and `test_the_inverted_hold_would_keep_the_drones_paused` (floor 2 with the
  Transmuter: "inverted" -> paused, "off"/"long" -> running), plus the merged
  automator tests; full-suite result in the PR.
- Still unverified: live behavior; the inverted-hold exception remains design
  only.
### Phase 4a: rebased on the live cutover base

Branch `arch/p4a-activities-shadow`, PR #5. Merged `fork/saturn-autoplay` at
`39fd7b2` (through `ae7291e`, including `1364c36` and `0a29c50`). The phase 2 strategy and
phase 3a/3c bomb table remain the only actuation path; the activity claim is
computed on the same beliefs and strategy, journaled as
`claim`/`claims`/`claim_error`, and `remember()` writes only
`app_state.policy_claims`. No claim reaches a tap, workflow or floor action.
Conflicts kept both sides: the arbiter keeps the cutover bomb decision plus
the claim journal (the old `table` shadow field is gone), replay reports
table/arbiter/legacy and the claim comparison together, and the tests keep
both the row 6/latch cases and the star reverse shadow. Prestige paths are
unchanged. Full suite 1682 tests file-by-file under the 3 GB cap; JS 74 pass.
CI on `a740e7f`: 3.10, 3.13 and 3.14 passed after rerunning the known
`test_secret_key` concurrent-starts flake; a docs-only follow-up gives the
branch a clean check set.

### Phase 3c: saturn-autoplay merged, DEEP_RESOURCE_BOMBS mirrored on both sides

Branch `arch/p3c-bomb-cutover`, merge `770f33b` (of `fork/saturn-autoplay`
at `5bd9c50`) and build `f9c05e2`, PR #7. Verified: affected modules one run
each (policy_autofire 72, legacy_autofire 19, arbiter_cutover 22, policy_facts
22, policy_journal 4, strategy_replay 14, transmute_hold 50, registry 14,
settings_patch_api 18, targets 59, resource_panel 28, drone_pause 36,
veinmorph 77, arbiter 43, autoplay 152, workflow_engine 32); full suite 1575
tests OK (one run, `systemd-run -p MemoryMax=3G`), `node --test tests/*.cjs`
74 pass at `f9c05e2`. Not deployed, not verified in game.

- The merge carried nine live commits (resource panel totals, the Jungle vein
  spawn target, the contract-jump waiter, the architecture plan's section 11,
  the inverted-hold notes, the drone-pause floor, `DEEP_RESOURCE_BOMBS`). Code
  conflicts resolved on the 3c side for the bomb path (the table actuates,
  the legacy chain is the shadow), keeping both sides' doc entries; and
  `floors.floor_waiter()` restored, which the `--ours` resolution had dropped
  with the rest of `floors.py`'s incoming hunks (five `test_veinmorph` errors
  found it).
- Owner 2026-12-12 (live `5bd9c50`): `DEEP_RESOURCE_BOMBS` picks the deep
  order's resource bombs and their rank, `plenty` never fires the Transmuter,
  and below `EXP_MIN_FLOOR` the deep order carries no Exp Bomb. Mirrored in
  the table as the plan's "where new things go" says - the owner preference
  goes in the strategy's bomb order: `bomb_policy.deep_order` rewrites
  `bombs.order` (rank per stock level, Exp entries dropped below the floor)
  and `facts.value_order` applies it to a run that does not prestige, where
  live's deep pick stops. `config/strategies.py` keeps `DEEP_BOMB_ORDER` as
  the default and names the setting.
- Guard 7 follows the same choice: the substitute for a blocked Exp pick is
  Plenty alone under `plenty`, the larger stock otherwise
  (`bp.resource_fallback`), still through guard 3's stock-known check.
- The reverse shadow mirrors `5bd9c50` exactly: `Obs.deep_choice`,
  `_deep_value(obs, floor)` for the parked pick (the parked floor) and the
  deep pick (the exact floor), and `resource_fallback` in `exp_floor_block`;
  `floors.legacy_obs` passes the setting.
- Tests: `test_policy_autofire.DeepResourceBombsTest` (rank, Plenty only, no
  Exp entry below the floor, the fallback, an excess Veinmorpher, a prestige
  order untouched, an unread Plenty stock keeping the slot),
  `test_legacy_autofire.DeepResourceBombsShadowTest` (the same on hand-built
  observations, plus the parked pick) and
  `test_arbiter_cutover.DeepResourceBombsCutoverTest`, which runs one real
  `manage_autofire` check per case and asserts **table == shadow** for each of
  the three values below and above `EXP_MIN_FLOOR`, in the Exp limit's
  fallback and with an excess Veinmorpher against Plenty. Recorded in
  `docs/ARCH_PHASE3B_DIFFERENCES.md` section 12, including the two places the
  table and live read the order differently (the generic `resource` entry is
  kept as preset data; live's parked pick uses the parked floor, the table
  the current one, which cannot show with the deep preset's empty park order).
- Test hygiene: the new cutover cases read the Veinmorpher count, which
  latches `floors._vein_stars` (`active_priority` then answers "stars" for
  `contracts`), so `_Check.tearDown` now clears the latch with the other
  remembered counts. The full suite found it
  (`test_autoplay.test_floor_priority_setting_maps_to_modes` saw "always"
  where it expects "buff_only").

### Inverted hold on the redesign tables (PR #11 merged with saturn-autoplay, 2026-12-13)

- `floors.hold_fact` feeds the Chain and drone tables "inverted" only while
  the hold presses or is ready.
- Tables: the Chain table gains the inverted-hold row (paused, after crit and
  hunting), and the drone table's Transmuter row is lifted during the hold
  (its placeholder "inverted -> paused" row, "not built", is replaced).
- `floors.hold_table_wants` gives the worker the tables' answers.
- `resume_drones_for_leaving` honours `owner_pause_ok` against guard 6.
- A duplicate `transmute_hold_mode` left by the merge is removed.
- Defaults unchanged: `TRANSMUTE_HOLD_BANDS` empty, so no floor is inverted
  until the owner sets a band.

### Inverted transmute hold and per-floor hold bands (off by default)

Branch `feat/inverted-hold` (from `arch/p3c-bomb-cutover`), not deployed,
not enabled. Design: [INVERTED_HOLD.md](INVERTED_HOLD.md), build notes in its
section 11.

- New mode `TRANSMUTE_HOLD=inverted`: the Transmuter on auto-fire and a hand
  bomb (`TRANSMUTE_HOLD_HAND_BOMB` plenty / veinmorph / auto) pressed in slow
  mode every `TRANSMUTE_HOLD_HAND_EVERY_MS` (750) for
  `TRANSMUTE_HOLD_HAND_PRESS_MS` (100). Every press needs a fresh frame with
  the hand bomb selected, the slow icon (never rapid, Fire All or unread) and
  the Transmuter on auto-fire, and the drones as the floor wants them.
- `TRANSMUTE_HOLD_BANDS` ("from:mode,...", e.g. `60:long,1:inverted`) picks
  the mode per read floor through one resolver
  (`features/policy/hold_bands.py`) shared by the bomb table, the legacy
  chain, the drone and Chain rows and the worker. Empty = the legacy
  `TRANSMUTE_HOLD` from `TRANSMUTE_HOLD_MIN_FLOOR` (now deprecated): the live
  long / 60 is exactly `60:long`. `TRANSMUTE_HOLD` stays the master switch.
- On an inverted floor the drones stay paused under the Transmuter and the
  Chain bomb is paused (`floors.chain_wanted`), so the hand bomb is the only
  clear.
- Registry kind `text` (validated per key, plain text field in the settings
  form); all new keys are live.
- Review (PR #11, coordinator): presses with drones running on purpose are
  tagged `...:pressing:drones-running`; Grainbow hunting beats the inverted
  pause, the inverted pause beats the deferred no-upgrades challenge, and the
  prestige's forced bomb keeps the normal drone and Chain rules. 750 ms is a
  default, not a measured optimum for bars (INVERTED_HOLD.md section 10).
- Press on mark (coordinator 2026-12-12): `TRANSMUTE_HOLD_HAND_TIMING`
  mark (default) | interval; in mark mode the press frame must also show the
  rock set Transmuter-marked (`features/transmute_marks.py`, ported from
  feat/tick-recorder 55ca658, `MARKED_MIN` 10), else the press waits for
  `TRANSMUTE_HOLD_HAND_EVERY_MS` (default now 1200) since the last press.
  Status `inverted:plenty@mark:pressing`; the summary counts on-mark and
  fallback presses. `tools/mark_detector.py` is now a CLI over the feature
  module. Findings table in INVERTED_HOLD.md section 10.
- Review PR #11 (ITERATE at c974438): the long hold's stop predicate now
  re-reads the floor, the band and the decision's hand and slot on every
  poll, so a flip to an inverted band or a new hand lifts Fire at once (was:
  the pre-capture floor, up to 20 s). INVERTED_HOLD.md section 6 records the
  non-strict drone gate as the coordinator's decision.
- Mark detector is zone-aware: calibrated for Stone (floors 1-8) only
  (Jungle floor 66 counted every frame unmarked with marks visible).
  `transmute_marks.mark_state` answers "unknown" on other zones and unknown
  floors; the worker then uses interval timing (HAND_EVERY_MS as the gap),
  tagged `@interval(uncalibrated)`. More zones need capture sessions.
- CodeRabbit F1 / F3 (PR #11): the inverted drone and Chain pause now holds
  only while the worker presses or is ready (`pressing_recently`), so a
  blocked worker gives the normal rules back; no press until the Chain is
  confirmed paused (the inverted setup selects the Chain, records and pauses
  its toggle). Start-up has no deadlock (ready before the drone gate).
- Leaving the pressing phase (blocked for any reason) queues one urgent
  `floor_manager` run (the buff watchers' `workflows.queue_run` path), once
  per edge with a 30 s cooldown, so drones and Chain return to the normal
  rules at once.
- Restore on stop: when the hold stops, the worker itself puts drones and a
  Chain it paused back to running (verified; the Chain is selected, resumed,
  and the slot's bomb selected back), under the action lock without waiting;
  also on the owner's "Pause after current" edge (finishing its action), not
  during a rainbow. The leave-the-mine hook resumes a held Chain too; what
  is not put back stays flagged for the next auto-fire check, which the
  worker then wakes (the wake now runs only in that case).
- Restore at lock acquisition (owner: "unpause prior to another workflow
  getting the lock"): `state.ingame_action_lock` is now an `ActionLock`
  (same API as `threading.Lock`) with an acquire hook; any thread taking it
  while the hold presses or a held Chain is set first stops the hold and
  puts drones and the Chain back. `floor_manager` (the hold's own drone /
  Chain decision) is exempt and the worker stays ready while it runs; the
  workflow engine names the slug it takes the lock for (`acquiring_for`).
- floor_manager's floor moves restore first: `floors._open_panel` (the door
  to every bot floor move) runs `restore_for_hold` before tapping
  PANEL_BUTTON. A press now also needs floor Auto off on its frame.
- Merged `arch/p3c-bomb-cutover` (52de6b6, owner C2: an excess resource bomb
  wins over a below-excess Veinmorpher on a preferred star floor). CI ran the
  PR merge with that base and two inverted-hold table tests built on the old
  row-6 fixture (Plenty in excess) failed; their Veinmorpher fixtures now keep
  both resource stocks below excess, and a new test pins C2 under an inverted
  band (the excess Plenty pick becomes Transmuter + pressed hand bomb).

Verified: named Python test files only (see the PR hand-back), including the
new `tests/test_inverted_hold.py` and the inverted cases in
`tests/test_transmute_hold.py`; `node --test tests/test_dashboard_escaping.cjs`.
Unverified: everything in the game (no live run; the trial waits for the
owner's go after the Jungle vein upgrade); the Veinmorpher slot's gold frame
and count read under the press gate were not checked on a live frame.

### Phase 3c: the bomb table actuates, the legacy chain runs as a reverse shadow

Branch `arch/p3c-bomb-cutover`, commits `46f93fe` and `1206980`, the reverse
shadow and C1 rule in `112c8aa`, these notes in `a873f52`, PR #7 against
`arch/p3a-bomb-table-shadow`. Verified: full Python suite 1488 tests OK and
`node --test tests/*.cjs` 74 pass on `1206980`; 1500 tests OK and 74 JS on
`112c8aa`. Not deployed.

The coordinator rejected the first cutover (2026-12-12): the legacy chain
must not be deleted until one prestige run's journal shows the table and the
legacy chain agreeing. So it stays, computing as a pure reverse shadow
(`features/policy/legacy_autofire.py`: frozen `Obs` + `decide()`, no taps, no
logging, no state), `manage_autofire` journals its answer as
`last_trace["legacy_bomb"]` / `legacy_because` on every check, and only the
actuation is the table's. Deleting it is an open item of the plan.

- Owner decision a (holds are not star parks) and b (Exp starts at its own
  floor) go live with the whole table: `floors.manage_autofire` reads the
  panel, the slot and the floor as before, asks `arbiter.decide` (the table's
  `autofire.judge`, guards last) and switches to `decision.bomb`. One
  `[DECIDE] strategy | activity floor N | bomb (why)` line per changed
  decision.
- Deleted as switches: `ARBITER_AUTOFIRE` (setting, registry row, validation
  rule, dashboard section) and the module-level copies of the legacy helpers
  (`floors.wanted_bomb`, `star_park_bomb`, `early_swap`, `econ_override`,
  `transmute_force_here`, `_arbiter_want`). Their rules live on in
  `legacy_autofire.decide`, which nothing but the reverse shadow calls, so
  rollback of the actuation is `git revert` until the shadow is removed too.
- 3b group C1 decided by the owner 2026-12-12: during a contract hold the
  table switches to the most valuable resource bomb in excess (the legacy
  deep pick), not the applied one. It is the table's own rule, not an
  override: `autofire._contract_row` walks the strategy order and takes the
  first resource entry in excess, else the available pick (owner rule i, the
  deep order lists the Transmuter before Plenty). The reverse shadow now
  agrees with the table on the five 3b journal checks that raised the
  question. The adopted transmute hold still turns the pick into Plenty on
  auto-fire with the Transmuter held. Tests:
  `test_policy_autofire.test_row_5_contract_floor_takes_the_resource_bomb_in_excess`
  and the cutover test in `test_arbiter_cutover`.
- Owner note for phase 4a (not this PR): a Veinmorpher in excess should
  pre-empt contracts from taking the hold at all, i.e. `vein_spend` must
  claim the tick before `delve`. Recorded in
  `docs/ARCH_PHASE3B_DIFFERENCES.md` section 5 and the 4a plan section.
- `fork/saturn-autoplay` merged (`cacf207`, incl. `da87107`) and the live hold
  fix mirrored in the table: `TRANSMUTE_HOLD_MIN_FLOOR` (live 60) reaches the
  table through `config_belief()` and `autofire._hold_applies`, so the
  Plenty-for-Transmuter swap happens only on a read floor at or above the
  minimum; below it and on a guessed floor the rule that picked keeps the
  bomb, the Transmuter included, and `Decision.hand` is None. Before this the
  table swapped on every floor while the worker holds nothing below 60, so
  Plenty went on auto and the Transmuter was never fired. The reverse shadow
  mirrors it (`legacy_obs` passes `floors.transmute_hold_here(exact)` as the
  chain's `on`, as the live chain does since `da87107`). Test:
  `test_policy_autofire.test_the_swap_only_where_the_hold_worker_holds` (floor
  59 vs 60 on the same counts, a guessed floor, and minimum 0). Drones are
  the live code's business (`drones_wanted`), phase 4c mirrors them.
  Verified after the merge: full Python suite 1527 tests OK, `node --test
  tests/*.cjs` 74 pass.
- Fixed on the way, both found while porting the legacy tests:
  `features/beliefs.config_belief()` now carries `transmute_hold` and
  `transmute_hold_force` (without them the adopted `TRANSMUTE_HOLD=long`
  would have fired nothing after the cutover), and the farm row fires the
  Veinmorpher from its charge buffer on a vein target again (it had used the
  star-park eligibility, which gates on the star preference and lost owner
  rule 2026-12-07).
- Owner decision c stays: an excess Veinmorpher pre-empts a hold
  (`vein_spend`), so on DEEP_HOLD_FLOOR with the Veinmorpher in excess the
  table spends the veins instead of forcing Plenty. The legacy force put
  Plenty over any pick.
- Third fix, found by an order-dependent failure: the forced hold
  (`TRANSMUTE_HOLD_FORCE=hold_floor`) required the top activity to be `hold`,
  so a contract claim - design table #7, above #8 - made it inert, which is
  the live configuration (`contracts_delve` on, a resource bomb in excess).
  The legacy `transmute_force_here` forced on the hold floor regardless. The
  gate is now the legacy rule: the miner is parked for good on a hold floor
  (`"hold"` in the claims) and nothing but `delve` stands above it, so a vein
  spend (owner decision c), a target farm, a star floor or a prestige still
  wins. The adopted `TRANSMUTE_HOLD=long` without the force is unchanged.
- Test hygiene for the same failure: `tests/test_floor_priority_api.py`
  mirrors the policy switches through `strategy.set_field`, which fills
  `state.workflows`, and `features/policy/strategy` derives the activities
  from that map: every later test then saw `delve` + `target_farm` claims.
  The test now restores the map.
- New `Decision.hand`: the background input the decision adds beside the
  auto-fire slot, `{"bomb": ..., "style": "hold" | "press"}` or None, set by
  `autofire.hand()` and journaled with the decision (`last_trace["hand"]`,
  `decision.hand` in the record). Today's adopted hold is Plenty in the slot
  with `{"bomb": "transmuter", "style": "hold"}`; the worker
  (`features/transmute_hold.py`) now fires exactly what the decision names
  instead of re-deciding the bomb from the slot, and stops with "no
  background input in the decision" when the decision carries none. Its
  timing settings (`TRANSMUTE_HOLD*_MS`, `_MAX_S`) are unchanged, and
  `slots["plenty_auto"]` is no longer read there. The inverted hold (designed
  on `saturn-autoplay`, not built) is the case this field exists for: the
  slowed bomb on the slot, the mining bomb pressed.
- The Why? card reads `decision.bomb` and the new `decision.hand` (it had
  read a `decision.autofire` key no record carries since 3a, so the row
  showed "-").
- Tests: the legacy-only unit tests are deleted and named in the PR and in
  the development notes, their owner rules live in `test_policy_autofire` /
  `test_policy_facts`. `test_arbiter_cutover.CutoverTest` pins the cutover,
  the reverse-shadow journal fields and the contract-floor pick.
  `tests/test_legacy_autofire.py` (10 tests) pins the restored chain as a pure
  function: purity, the owner rules it encodes (guessed floor keeps what is
  applied, the contract hold, the deep picks, the forced hold), and that
  `actuated()` maps the category "early" to the stock the live code would
  have taken. `tools/arbiter_journal.py --ready` still reads the shadow
  journals and reports the reverse-shadow count.
- Not deployed: the coordinator watches one deep-run hour and one star park
  (the plan's deploy note).
### Phase 3c review follow-up 2 (CodeRabbit): trace, force switch, counts

- F1 (floors/arbiter): `last_trace["autofire"]` carried `decision.bomb`, the
  request, and `arbiter.compare` compared it with `decision.bomb` - equal by
  construction, so a switch that did not take could never be reported. The
  trace now records the slot the check ended with (`floors._settled`, set on
  every return after the decision; no decision means no field), the request
  stays in `last_decision` and the `[DECIDE]` line, and `compare` gained
  `_agrees` so `"early"` (the larger stock) still agrees with any resource
  bomb it resolved to. Tests: `test_the_table_actuates_the_bomb` (the frame
  keeps showing Plenty -> trace `plenty`, arbiter reports "autofire
  actuated=plenty decision=exp"), the C1 test, and
  `test_the_decision_is_journaled_next_to_the_legacy_answer` (a frame that
  shows Exp on the slot -> no autofire difference); the cutover harness gained
  a `then` frame.
- F2 (floors): the Plenty / Transmuter counts were refreshed only with a
  `resource_min` or a target floor, but the table can pick `"early"` without
  either, leaving the stock comparison stale and the M4 guard returning
  "counts unknown" forever. They are read whenever `resource_bombs` is on
  (`test_the_resource_counts_refresh_without_a_resource_min`).
- F4/F5/F6 (autofire): the force switch (`TRANSMUTE_HOLD_FORCE hold_floor`)
  acted as an enable and a blanket veto: with the mode off it turned the hold
  on, and off the hold floor it suspended a live hold. The legacy chain never
  did either (`_transmute_force_here` excluded prestige runs;
  `transmute_hold_pick(on=transmute_hold_here(...), force=...)` only widened
  the pick). Now `_hold_applies` gates on the mode alone, `_forced_hold`
  checks the switch, the claims and "not a prestige run", and
  `_transmute_hold` uses it only to widen the pick. Tests:
  `test_the_force_switch_does_not_enable_the_hold`,
  `test_the_force_switch_changes_nothing_off_the_hold_floor`,
  `test_the_forced_hold_never_on_a_prestige_run` (the old
  `test_force_hold_floor_only_in_a_hold` asserted the suspension and was
  rewritten).
- F7 (tests): `_Check.check` reset the decide line before every call, so
  `test_one_decide_line_per_changed_decision` never exercised the dedupe. It
  gained `reset=False` for the second call (`check()` now takes `reset`), and
  the test asserts the second check adds no `[DECIDE]` line.
- F8 (transmute_hold) and F3 (hold gating): already fixed at `d9396b8`
  (review follow-up 1, B1). `step` rechecks `_hand()` after the capture and
  refuses unless the frame shows the decision's own slot bomb on auto-fire;
  the status it sets is `waiting`, the module's existing word for every wait
  reason (`holding` / `setup` / `waiting`), not a new `blocked`.
- Verified: `6c3e1aa`, affected modules one run each (transmute_hold 47,
  arbiter_cutover 15, policy_autofire 57, arbiter 15, strategy_replay 14,
  policy_journal 4, policy_facts 22, legacy_autofire 11, drone_pause 36), full
  suite 1535 OK, `node --test tests/*.cjs` 74 pass. Not verified in the real
  game: that the arbiter now journals a failed switch is only shown with fake
  frames.
### Phase 3c review follow-up 1 (Muse): the hold worker and three table guards

- B1 (transmute_hold): the worker fell back to `HAND_HOLD` in two places
  (`step` and `_setup`), so with no live decision it held the Transmuter on
  its own, and `read()` never checked the slot: it could hold Fire while
  auto-fire ran Exp, the Veinmorpher or nothing. The fallbacks are gone (no
  hand, no fresh decision -> idle), and `step` now refuses any Fire input
  unless the fresh frame shows the decision's own slot bomb on auto-fire
  (`read()` gained `auto` and `slot`). Tests:
  `test_no_decision_means_idle_not_a_default_hold`,
  `test_the_slot_must_show_the_decisions_bomb_on_auto`; a decision that names
  a hand but no slot fails closed
  (`test_a_decision_without_a_slot_fires_nothing`).
- B2 (transmute_hold): `pulse` / `alternate` reused a verified frame for up to
  3 s (`REUSE_S`), but the bomb rotation (Fire All every 10 min) resets the
  fire mode and the selection with no tapper input, so a reused frame could
  tap Fire in Fire All (the whole stock) or on the wrong bomb. The reuse is
  gone: every Fire tap follows its own capture showing the Transmuter
  selected and the mode on slow. Tests:
  `test_pulse_and_alternate_read_a_fresh_frame_every_cycle`,
  `test_a_panel_reset_before_the_next_fire_is_caught`; the `reused` field and
  the summary text are gone.
- M3 (floors): the check cleared `last_decision` but not `last_decision_ts`,
  so the worker's 90 s freshness gate stayed open on a dead decision. Both
  are cleared now (`test_a_check_without_a_decision_leaves_no_stale_timestamp`).
- M4 (floors): the `"early"` pick chose Plenty on the tie when neither
  resource count was readable, switching the slot on nothing. Unknown counts
  now keep the slot (`resource bomb counts unknown (slot kept)`,
  `test_an_early_pick_with_unreadable_counts_keeps_the_slot`).
- m5 (autofire): row 1 returned `forced` / `before_prestige[0]` unvalidated;
  an unknown name reached the actuation and raised once per check. The row
  validates against the actuable set (every `floors.AF_BOMBS` name plus
  `early` / `off`), takes the first actuable `before_prestige` entry, else
  off (`test_row_1_an_unknown_bomb_reads_as_off`).
- m6 (floors): the "auto-fire: off" line read `last_decision`, which the check
  clears at its start. It reads the journal trace through `floors.off_reason`
  (`test_the_off_line_reads_the_journals_reason`).
- Verified: `0c77913`, affected modules one run each (transmute_hold 47, arbiter_cutover
  14, policy_autofire 55, arbiter 15, policy_journal 4, policy_facts 22,
  legacy_autofire 11, strategy_replay 14, drone_pause 36), full suite 1531
  OK, `node --test tests/*.cjs` 74 pass. Nothing in the real game: the slot
  check and the fresh-frame rule are unverified on the device. The
  star-stream marker test moved to `tests/test_star_stream.py`, where the
  module lives (`2335944`; `test_transmute_hold` 46 and `test_star_stream`
  34 OK after it).

### Phase 3c follow-up: the Veinmorpher's own row (row 6)

Branch `arch/p3c-bomb-cutover`. Coordinator follow-up 2026-12-12 after the
journal replay (docs/ARCH_PHASE3B_DIFFERENCES.md section 11): the table lost
the owner's below-excess Veinmorpher on preferred star floors.

- Owner 2026-12-06 (`bp.veinmorph`) and live `f302dcb` (`STAR_PREFER_ZONE`,
  `VEINMORPH_MIN_FLOOR`): inside the star tracking preference, up to
  `STAR_MAX_FLOOR` and from `VEINMORPH_MIN_FLOOR`, the Veinmorpher fires with
  buffered charges - also below its excess count. The table's value order
  (`veinmorph excess` first, `veinmorph available` after the resource excess
  entries) only did that for an excess stock, so a star park at 1618 charges
  with the Plenty in excess took the Plenty instead of the Veinmorpher.
- New row 6 `autofire._star_vein_row`: the Veinmorpher's own answer, through
  `_vein_eligible(f, None)` = the live picker (`floors.vein_prefer` ->
  `bp.veinmorph`) on the same `cfg["star_prefer"]`, `star_max_floor` and
  `veinmorph_min_floor`, after the contract row and before the park order and
  the value rows. It stands aside on a prestige run whose Exp can fire (owner
  2026-12-10, `bp.exp_over_vein`).
- Precedence 3c-C2, decided by the owner 2026-12-12: on a preferred star floor
  with the Veinmorpher below its excess and Plenty/Transmuter in excess, the
  resource bomb in excess wins (today's actuated behaviour). Row 6 therefore
  stands aside when the value order has an excess entry (`_excess_pick`);
  Exp below `EXP_MIN_FLOOR` stays guard 7's. Pinned by
  `test_row_6_c2_a_resource_bomb_in_excess_wins` (floor 57, 1944 charges, 2023
  Transmuter in excess -> transmuter; the same counts with nothing in excess
  -> veinmorph), and the 1900 firing hysteresis is untouched. Row 6 is live on
  3 of the journal's 1099 checks and the replay matches the actuation: floor
  57 equals it on all 71 ticks.
- Test `test_policy_autofire.test_row_6_the_veinmorpher_below_excess_on_a_preferred_star_floor`:
  1867 charges at floor 46 inside the preference and 1618 at floor 60 both
  give veinmorph with Plenty in excess; a floor outside the preference keeps
  the value order's Transmuter; above `STAR_MAX_FLOOR` and below
  `VEINMORPH_MIN_FLOOR` it does not fire.
- Journal `2026-12-12c` replayed: of the 149 checks where the legacy chain
  answers veinmorph below 1900 charges the table answered veinmorph on 73
  before the row and 126 after; the 23 residuals are the 3x buff (9, owner g),
  the contract row (8, owner i), the hold (4) and one paused check, and in all
  of them the table matches the actuated bomb. Floor 57: the table now equals
  the legacy chain on 58 of 71 ticks (36 before) and the pre-3c arbiter's
  actuation on 49 (71 before) - the owner's rule, not a regression.
- Verified: full Python suite 1550 tests OK; the affected modules one run each
  (policy_autofire 64, arbiter_cutover 17, legacy_autofire 13, arbiter 15,
  policy_facts 22, transmute_hold 47, strategy_replay 14, drone_pause 36).
  Not verified in game.

### Phase 3c: the live EXP_MIN_FLOOR carried into the table as guard 7

Branch `arch/p3c-bomb-cutover`, merge `2a197ee` of live `68ce27a` and the
rule itself in `100e1ca`.

- Owner 2026-12-12 (live `68ce27a`): no Exp Bomb below `EXP_MIN_FLOOR` (60
  live, `LIVE_KEY`, 0 = no limit). The table carries it as **guard 7** in
  `features/policy/guards.py`: after every row that can pick Exp, an Exp pick
  below the floor becomes the Veinmorpher when its row qualifies, else the
  resource bomb ("early") when resource bombs are on, else off. The
  prestige's forced bomb is exempt (row 1 is an input); it is skipped while
  paused, where nothing actuates.
- Precedence, decided: guard 7 runs after guards 1-6, so it wins over guard
  1's "guessed floor keeps applied". It only ever moves *away* from Exp, and
  the owner's rule says "a guessed floor uses the guess": `facts.floor` is
  the exact floor else the guess, so a guessed 30 with a limit of 60 replaces
  an applied Exp, while a guessed 64 keeps it.
- The reverse shadow carries the same call so `legacy_bomb` matches live:
  `bomb_policy.exp_floor_block` after the 3x buff rule, plus
  `floors.star_exp`'s new gate. **Live gap closed:** the deployed call was
  `bp.exp_floor_block(want, exact or floor, ...)` and `floor` already reads
  None off an exact floor, so live never blocked on a guessed floor while the
  table did. Live `2988c5c` ("EXP_MIN_FLOOR also blocks Exp on a guessed
  floor (pass the guess, not the cleared floor)") passes `exact or guess`;
  merged here and the shadow follows it (`Obs.guess`, filled by
  `floors.legacy_obs`), so table, shadow and live read the same floor.
- Review follow-up 3 (guard 7 bypassed guard 3): the substitute (the
  Veinmorpher, `early`, off) now goes through guard 3's stock-known check
  (`guards._unread_stock`). With the resource stocks unread, `early` keeps the
  applied bomb and the reason says "resource stocks not read"; a Veinmorpher
  pick with an unread count likewise. The actuation already failed closed; the
  journal now names the same pick it actuates instead of a bomb the slot
  does not show. Test
  `test_policy_autofire.ExpFloorTest.test_unread_resource_stocks_keep_the_slot`.
- Tests: `test_policy_autofire.ExpFloorTest` (3x buff at 37 -> not Exp;
  veinmorph then early then off; forced prestige Exp at 37 -> exp; floor 60
  and 0 -> exp; guessed 30 -> replaced, guessed 64 -> kept),
  `test_legacy_autofire` (the four shadow cases and the star floor gate),
  `test_veinmorph.ExpMinFloorTest` (from live), and the guessed-floor cases:
  `test_arbiter_cutover.ExpMinFloorGuessTest` (guessed 30 replaces an applied
  Exp, guessed 64 keeps it) and `test_legacy_autofire` (shadow guessed 30 ->
  early, guessed 64 -> exp).
- Verified: affected modules one run each (policy_autofire 62,
  legacy_autofire 13, arbiter_cutover 15, arbiter 15, policy_facts 22,
  transmute_hold 47, strategy_replay 14, drone_pause 36, registry 10,
  settings_patch_api 18, autoplay 152, veinmorph 61 via discover). Not
  verified in the real game: no live check of guard 7 below floor 60 yet.

### Phase 3b: the bomb table against the journal, three table bugs fixed

- Plan phase 3b. The phase 3a table replayed on a read-only copy of saturn's
  journal (2026-12-11 21:44 to 2026-12-12 09:09): 955 comparable exp checks,
  the table matches the actuated bomb on 954. Review in
  [ARCH_PHASE3B_DIFFERENCES.md](ARCH_PHASE3B_DIFFERENCES.md).
- Table bugs fixed: an excess Plenty/Transmuter above the destruct floor was
  blocked (`_resource_eligible` applies the destruct-floor gate to the
  "available" rows only now); guard 1 cancelled the 3x buff Exp on a guessed
  floor; the transmute hold was missing on a target-farm row.
- `tools/strategy_replay.py` fills the pre-3a journal shape (preset bomb data,
  the recorded Exp gate and climb floor, the live hold trace), skips the
  forced hold-floor trial by its trace, sorts records by time, and groups
  differences with the arbiter's answer.
- One owner question open (contract-hold bomb choice); prestige, hunting,
  non-empty park orders, the off row and guards 2/3/6 stay INCOMPLETE for lack
  of data. The star buff / yielded-target rules (2d21469, 878cf90) are after
  the journal; a row test pins the yielded-but-armed target.
- Tests: test_policy_autofire 48, test_strategy_replay 14, test_policy_facts
  21, test_policy_journal 3, test_arbiter 15, test_arbiter_cutover 13,
  test_prestige_safety 21; full suite before the PR. No behaviour change: the
  table still does not actuate.

### Live settings: targeted mining on floor 61

- Owner 2026-12-12 ~16:55: "set a mode for targetted mining for floor 61 in the bot." Owner chose **live setting only**: no code change; the deep hold floor is used and the target workflow is parked.
- Local `config/user_settings.json` floors: `DEEP_HOLD_FLOOR` 0 -> **61**, `FLOOR_PRIORITY` `delve_stars` -> **contracts** (with `contracts_delve` off, the contracts mode is `buff_only`: no star following, the hold branch runs, and a star buff still parks and returns). `TRANSMUTE_HOLD` `long` (min floor 60) is already live, so on floor 61 Plenty auto-fires while the Transmuter is held.
- `target_upgrade` Auto switched off (dashboard command), because an armed target owns the floor before `DEEP_HOLD_FLOOR` (`state.target_hold` check) and would keep farming floor 66. `temp/targets.json` `_armed` cleared so a restart does not restore the target's holds; purchase counts kept. Backups: `temp/backup_20261212_floor61/` (`user_settings.json`, `workflow_auto.json`, `targets.json`).
- Restart: `obelisk-bot restart` at 17:00:08 (owner pause none; automator messaged). Not a code change: the live checkout stays at `d784c87`.
- Verified in `bot.log`: `[SETTINGS] DEEP_HOLD_FLOOR: 0 -> 61 (dashboard)` and `FLOOR_PRIORITY` patch live; `holding floor 61 (DEEP_HOLD_FLOOR) (was on 28)` at 17:00:47; `[WF] star_floor: holding floor 61` at every `floor_manager` run (17:01:37, 17:02:09, 17:02:52, 17:03:24); `FLOOR_AUTO check: blocked (staying on a star floor (Auto-catch))`; latest decision journal: floor 61, `star_floor_active` true, `target_floor`/`target_hold` null, strategy `deep: prestige never`, `floor_mode` contracts; `target_upgrade` does not run.
- Unverified/known: an in-excess Veinmorpher (>= `BOMB_EXCESS` 2000) still flips `active_priority` to stars (owner rule of 2026-12-12), so the miner can leave the hold for a star floor until the Veinmorpher drops below `BOMB_EXCESS - BOMB_EXCESS_RANGE` (1900) and then returns; a star buff parks the same way. The hold does not prestige (`auto_prestige` off).
- Same session (17:13): `DRONE_PAUSE_BELOW_FLOOR` 55 -> **62** (owner: "Change the drones pause level to 62 for now"), applied live (`[SETTINGS] DRONE_PAUSE_BELOW_FLOOR: 55 -> 62 (dashboard)`), saved in `user_settings.json`. `drones_wanted` pauses the bomb panel's right toggle on read floors below 62, runs at 62+ (`tests.test_drone_pause` threshold cases; the file passes 36/36 in a clean checkout; the live checkout's two failures there come from its `user_settings.json` overrides, not this change). Observed on floor 7: the right toggle pauses on the next check and the leave-mine hook switches it on again while any tap leaves the mine.
- Seen while verifying: the Veinmorpher stock (cap above 2600) is refilled by the Battery/D20 bombs and the Chaos Totem's 10x Bomb Recharge buff, so it stayed above `BOMB_EXCESS` 2000 from 17:11 to past 17:24 and the miner remained on star floor 7 (mode stars) for that stretch instead of floor 61; it returns when the stock drains below 1900. Not changed (the owner's excess rule); flag if the hold should win over it.

### Architecture plan: section 11, additions since the plan was accepted

- docs/ARCHITECTURE_IMPLEMENTATION_PLAN.md gains section 11: the owner
  decisions of 2026-12-12 with where each is built (11.1), phase 4d the drone
  suit protocol (11.2, design PR #9), the `platinize` preset (11.3), the
  inverted transmute hold with `TRANSMUTE_HOLD_BANDS` and the tick recorder
  (11.4) and process notes (11.5). Phase 3c and 4b are amended (legacy kept
  as a reverse shadow until a prestige run is compared; `Decision.hand`;
  4b tap guards), phase 4c's suit actuation is off by default, section 10
  and the status table list PRs #3-#9. Docs only.

### Drone suits: a worn suit read as locked still comes off

- Problem (live 2026-12-13 02:17): the grid read the worn Midas as "locked (not owned)", and `_toggle` refused to unequip it. The retry at 02:19 worked.
- Change: the locked check applies only when equipping. A worn tile that reads locked is tapped anyway, and its frame is saved to `temp/suits_fail/`.
- Verified: `tests/test_drone_suits.py` (22 OK, new test_worn_suit_read_as_locked_still_unequips).

### Drone suits: re-read a mid-redraw grid; keep failure frames

- Problem (live 2026-12-12 21:56-22:04 and 2026-12-13 00:38-00:40): pair swaps failed with "Suits grid not read" or "slots full but not capped" on the frame read right after a tap, and the next try 2 min later worked.
- Change: `drone_suits._fresh_grid` re-reads every 0.3 s for up to 1.5 s (`SETTLE_S`) until the grid reads consistently. If it still doesn't, the frame goes to `temp/suits_fail/` (last 8 kept) for diagnosis.
- Verified: `tests/test_drone_suits.py` (21 OK, new test_grid_settles_after_a_mid_redraw_frame). Live effect unverified at commit time.

### Exp floor limit: no "off" on star floors under the 3x Experience buff

- Problem (live 2026-12-12 23:36-23:47, star floor 46): the 3x Experience buff picked the Exp Bomb, `EXP_MIN_FLOOR` (1000) blocked it, and since 0d58b78 the fallback asked the resource rule, which says "off" while parked on a star floor. Nothing fired for 11 min. The 23:43:26 bomb_chain "not in Fire All mode (icon 0.00)" failure fell inside that window.
- Change: below `EXP_MIN_FLOOR` the buff leaves the choice alone (`floors.exp_floor_blocked`), and the fallback check ignores parking (`exp_floor_early_ok(None, ...)`), because on star floors the deep pick fires resource bombs. Saving and `resource_min` still apply.
- Verified: `tests/test_arbiter_cutover.py` ExpMinFloorGuessTest (the parked buff case failed with "off" before the fix, passes after; the harness gained `star=`), plus test_veinmorph, test_arbiter, test_autoplay and test_workflow_engine OK.

### Drone suits: star chasing uses Void + Elixir

- Owner 2026-12-12 ~22:15: "Change the drone setup when star chasing. Replace starburst with elixir. Keep void." `drone_suits.PAIRS["veinmorph"]` (the Veinmorpher, the star-chasing bomb) is now Void + Elixir; Plenty stays Chain + Midas.
- Verified: `tests/test_drone_suits.py` (20 OK). Live: the next pair check swaps Starburst for Elixir after the 75 s hold.

### Exp floor limit: the resource fallback obeys saving and the charge threshold

- Problem (CodeRabbit on PR #13, confirmed on saturn-autoplay): below `EXP_MIN_FLOOR`, `bomb_policy.exp_floor_block` fell back to the resource bomb whenever resource bombs were on, ignoring a target's saving and `resource_min`, so it could fire charges the resource rule would refuse.
- Change: `floors.exp_floor_early_ok` (the resource rule `_resource_rest` says "early") feeds `early_ok`; otherwise the fallback is "off".
- Verified: `tests/test_veinmorph.py` (ExpMinFloorTest, 66 OK). Live settings (EXP_MIN_FLOOR 1000, Jungle target off) rarely reach the saving case; not yet seen live.

### Saved settings: one bad key drops only itself

- Coordinator 2026-12-12 (found by the transmute-hold session): `config/user_overrides.load_user_settings` returned {} when `normalize_user_settings` raised on any one key, so the bot started silently on defaults (`config/settings.py` swallows errors around it). That happens after a rollback past a commit that added a key (e.g. floors.DEEP_RESOURCE_BOMBS, 5bd9c50) or with a value outside a tightened range.
- Change: on a validation error the loader rebuilds the overrides one key at a time. Every key that validates next to the kept ones stays; the others go into `user_overrides.DROPPED` with the reason, a RuntimeWarning, and a `[STARTUP] WARNING: saved setting ... dropped` line in bot.log. An unreadable file still falls back to defaults. A later dashboard save writes only the kept keys.
- Tests: test_config_safety SalvageTests (an unknown field, an out-of-range value and an unknown section are dropped, the rest kept; the live user_settings.json loads with nothing dropped).

### Star follow: re-move when the read floor is not the parked star floor

- Problem (2026-12-12 20:21, and likely 20:05): after a test session moved the miner to floor 2 and resumed, the star follower still counted itself parked on star floor 46. `manage_star_floor` returned "following star floors: on a star floor", and `_move_to_deepest_sign` returned "still the deepest star floor (46)". Both compared the deepest sign with the remembered `_parked_floor`, never with the floor read (panel: 2). The miner stayed on floor 2.
- Change: `floors._off_park()` (the exact `detect_floor.known_floor()` differs from `_parked_floor`) now blocks both shortcuts, so the follower moves again. A guessed or unknown floor changes nothing.
- Test: test_veinmorph OffParkTest.

### Interim drone suit switching by the bomb in use (owner)

- Owner 2026-12-12 ~20:05: "When we are using BoP we should be using chain bomb and midas. When veinmorph we switch to void and starburst." Coordinator: build it interim on saturn-autoplay, aligned with PR #9 (head 5144693, docs/DRONE_SUIT_PROTOCOL.md) so phase 4d can replace it.
- Collection run 20:06-20:07 (owner: "Go ahead now"; taps only main menu, Drones, Fuel tab, Suits tab, close, each after a fresh frame). Suits grid: row 1 Bomb Bear, Chain, Midas, Frogger, Veinseeker; row 2 Starburst, Elixir, Void, Angler (locked), Prism (locked); row 3 Minotaur (locked). Equipped: Starburst (fuel 24:39) + Elixir (59:16). Void is owned. Fishing is unlocked (Obelisk 37).
- Bug found: the first-row-only reader took the equipped row-2 tiles for Bomb Bear + Chain (it used the first bordered row as row 1). `equipped()` now reads the whole grid from the panel's top border (BGR 98,97,127 under a black band; rows 107 px apart, row 1 at +11). That also fixes the Grainbow Chain swap.
- New: `read_grid` (equipped / padlock / "Capped!" per tile) and `grid_problem` (at most 2 equipped; slots full exactly when every owned unequipped tile shows Capped!). On a problem, no tap.
- New: `manage_pair` (live setting `SUIT_SWITCH`, default off; on live). Plenty -> Chain + Midas, Veinmorpher -> Void + Starburst, others leave the suits alone without restarting the clock. A pair must hold 75 s. One slot at a time: free one, equip one, so never two empty slots. A failed equip puts the freed suit back once. Every attempt starts 120 s; from the 3rd failure in a row it doubles up to 30 min (notice). An unowned target is skipped with a notice. A pair in place is rechecked after 30 min. Skipped during a pause, with a forced (prestige) bomb, or in prestige runs. Called by the floor manager's exp_autofire step after the auto-fire check.
- Owner same evening: "The bomb swap should queue the swap mechanism for now. In the later version this should be immediate flow." While a new pair holds, or waits out a retry, `drone_suits.queue_when_due` starts one timer that queues a floor_manager run (`workflows.queue_run`, normal priority, expires 120 s) for the moment the swap is due. Test: QueueTest. Live: first switch 20:14:22, chain+midas for plenty.
- Note: the first swap unequips Elixir, which stops its random buffs.
- Tests: test_drone_suits GridTest (real frames: suits_row2_starburst_elixir, suits_row2_midas_elixir_void_locked, old fixtures), PairTest (swap order, never two empty slots, put-back, back-off, unowned, blocked, off).

### DEEP_RESOURCE_BOMBS: Veinmorpher or Plenty only (owner: super stars and gold)

- Owner 2026-12-12 ~20:00: "Switch to star tracking, deepest. Confirm that Veinmorpher or BoP will be used. Currently we want to collect super stars and gold."
- Problem: the deep-run order (no prestige) was Veinmorpher, Transmuter, Plenty, Exp. With the Transmuter in excess it beat Plenty. Below EXP_MIN_FLOOR, an Exp stock in excess still outranked an available Plenty, and the Exp limit's fallback "early" could resolve to the Transmuter.
- Change: new live setting `DEEP_RESOURCE_BOMBS` (floors): `transmuter+plenty` (default, as before), `plenty+transmuter`, `plenty` (never the Transmuter). `bomb_policy.deep_value(choice, exp)` builds the order. Below EXP_MIN_FLOOR the Exp Bomb is left out of it, in the legacy path, the star-park path and the arbiter (beliefs config `deep_resource_bombs`, `exp_min_floor`). The Exp-limit fallback is Plenty under `plenty`.
- Live settings: FLOOR_PRIORITY contracts -> stars, STAR_PREFER_ZONE deepest, DEEP_HOLD_FLOOR 61 -> 0, DEEP_RESOURCE_BOMBS plenty, EXP_MIN_FLOOR 60 -> 1000 (no Exp Bomb while the goal is stars and gold).
- Not built: drone suit switching (Plenty -> Chain + Midas, Veinmorpher -> Void + Starburst). That is in the unmerged redesign PRs #6/#9; the live suit code knows only the grid's first row.
- Tests: test_veinmorph DeepResourceBombsTest, ExpMinFloorTest (fallback). Arbiter, cutover, registry, settings patch, transmute hold, drone pause, autoplay, econ, prestige safety, buff zone, challenges and targets suites OK.

### Resource panel log: keep rows that show only a total

- Problem: temp/resource_panel.csv got no rows from 13:27 on. The panel showed bare totals ("32034", no "+X/m"), and `csv_rows` kept only rows with both a gain and a total. Found while setting up the owner's pulse-0.6 transmute hold test.
- Change: rows with a readable total are logged with an empty gain column. `tools/resource_rates.py` reads an empty gain as None; such rows count for rise/net, not for the shown/burst columns.
- Test: test_resource_panel TotalOnlyRowsTest (logged, loaded, rise 5000/min from two reads).
- Live settings, same session (owner: "Try pulse 0.6 (total)"): TRANSMUTE_HOLD long -> pulse, TRANSMUTE_HOLD_TAP_EVERY_MS 1250 -> 600.
- Unverified: why the panel stopped showing gains at 13:27, possibly an in-game display change.

### Target: Jungle Vein Spawn Rate 2x (owner, enabled)

- Owner 2026-12-12, via the coordinator: add the Jungle vein spawn rate upgrade as a target, enabled. Platinize Statue 1 stays disabled ("wait for a couple of contract hunts").
- Read in game at 14:03 (own pause; each tap only after a fresh screenshot showed the expected screen). Construct Research row 2 is "Jungle Vein Spawn Rate 2x": gems 4496/800 (met), Rafflenium 1.49e9/2.90e9 (orange flask), Carnivorian 15.3e6/2.90e9 (pink-green). No vein cost. Row 1 is now "Unlock Volcano Zone Veins" (Jungle veins 38/585e3, two bars 8.55e9).
- New step after the Jungle unlock: costs `-,Rafflenium,Carnivorian`, label template `research_jungle_spawn_rate_tpl.png` (cut from that frame). The bars farm on floor 65 (Rafflenium/Carnivorian). The 800 gems are a Construct spend.
- Test: test_targets `test_jungle_spawn_rate_row` (met [gems yes, bars no], not lit, Buy y 850; no match on the Jungle unlock or the old research frames). `load_workflow_definitions` OK.

### Contract holds: no next contract jump while a target, star park or Veinmorpher spend waits

- Owner 2026-12-12, via the coordinator: a 45 s contract hold is short, so it is not cut. Instead, no NEW contract jump (with its hold) is made while something else waits for the floor. Phase 4b of the redesign uses the same rule.
- Before: `delve_active` blocked only once a target held its farm floor (`target_floor`) or a star park had already landed (`star_floor_active`). It still jumped while a target was armed but climbing or not yet moved, and while the star buff was on but not yet parked.
- Now `floors.floor_waiter()` names who waits: an armed target (`targets._armed` or `state.target_hold`), the star buff, or the Veinmorpher in excess. `delve_active` is False while it is set, and the log line is written once per change. `floor_hold_until` is not touched, so a running hold finishes.
- Live settings, same session: STAR_MAX_FLOOR 60 -> 66 (owner: yes). The owner set STAR_PREFER_ZONE valley+stone -> stone (file written 13:26:39).
- Tests: test_veinmorph ContractHoldPrecedenceTest. The test_workflow_engine stub gets a `floor_waiter`; with no waiter, `delve_active` still equals all[delve_on, floor_free].

### EXP_MIN_FLOOR: no Exp Bomb below floor 60 (owner)

- Owner 2026-12-12: "For now, disable exp bomb use below floor 60."
- New live setting `EXP_MIN_FLOOR` (floors, default 0 = no limit; set to 60 live through `/api/config/settings/patch`).
- `bomb_policy.exp_floor_block` runs in `floors.manage_autofire` after every rule that can pick Exp (tiers, happybot gate, star floors, Exp over Veinmorpher, arbiter, 3x Experience buff). An Exp pick below the floor becomes the Veinmorpher when it qualifies, else the resource bomb, else off. The exact floor is used, or the guess when the floor is not exact. The prestige forced bomb stays exempt.
- Fix (coordinator): 68ce27a passed `exact or floor`, but `floor` is already None on a guess, so a guessed floor never blocked. Now `exact or guess`; test_arbiter_cutover ExpMinFloorGuessTest (guess 30 replaced, 64 kept; fails on the old line).
- `floors.star_exp` returns False below the floor, so a Grainbow run puts the Transmuter back instead of Exp.
- Verified: tests (test_veinmorph ExpMinFloorTest, test_drone_pause, test_arbiter, test_arbiter_cutover, test_registry, test_settings_patch_api, test_transmute_hold). Live behaviour checked in bot.log after deploy.

### Archaeology after Minos: upgrade order and live build (docs, tools)

- Profile in `tools/arch_optimizer.py` updated to level 34 (owner
  screenshots); new `AXOLOTL` setting for the quest skin rank (fragment gain
  1.35x matches rank 2; inferred, not read).
- docs/ARCHAEOLOGY.md "After Minos": the current 27/0/6/0/1 stays. Third
  ability first, then Flat Damage +2 to 10 with a respec at each Strength
  breakpoint, ending at 20/0/14/0/0 (+39% rare in the engine).
- Verified: engine stats match the game (crit damage 2.95 vs 2.96). Full
  rare and epic searches ran; finalists at 20,000 runs. Not verified in
  game: the gains.
- Follow-up: owner confirmed the third ability (row 8 = 3) and Axolotl rank
  2. New `--card CARD=LEVEL` option in the tool; section "Gilding the Three
  Archaeology Cards": all three gilds +34% rare (+57% with Flat Damage +2 at
  10), Dirt first (one-shot at 80 damage, Str 21). Gild gem cost not read.

### Transmute hold: no verified-frame reuse before a Fire tap (tap safety)

- Coordinator finding: pulse / alternate reused a <= 3 s old "Transmuter
  selected + slow" frame (REUSE_S, 2f9ce42). The bomb rotation (Fire All
  every 10 min) and other workflows can change the fire mode or the selection
  without a tapper input the worker sees, so a reused frame could send Fire
  in Fire All mode (the whole stock) or with another bomb selected. The reuse
  is removed: every pulse / alternate cycle captures a fresh frame and checks
  selected + slow before its Fire tap (`long` never reused). Cost: about
  0.2 s of capture per cycle (cycle stays at the setting while capture fits).
- Tests: test_transmute_hold test_every_fire_tap_has_a_fresh_frame (replaces
  the reuse tests); the rest of test_transmute_hold.

### "contracts" floor mode: a Veinmorpher in excess pre-empts Deep Delve

- Owner via the coordinator: yes, in plain "contracts" too a Veinmorpher in
  excess pre-empts Deep Delve / contract holds, like delve_stars and
  veinmorph. `floors.active_priority`: "contracts" now uses the shared
  `_vein_excess` latch (BOMB_EXCESS, kept down to excess - range): "stars"
  while in excess, else "contracts" as before.
- Tests: test_veinmorph test_contracts_mode_yields_to_veinmorpher_excess
  (hysteresis; delve_active false in excess, true below); test_autoplay,
  test_strategy_adapter, test_targets, test_arbiter, test_prestige_safety,
  test_econ.

### Transmuter used again below the hold floor; drones kept with the Transmuter on auto

- Owner ~11:25: "The drone pausing on lower floors probably can't happen when
  transmuter is on auto (without fancy auto click). Is transmuter currently
  disabled? When the auto click strategy is not in play it should get
  treated as it used to, not wasted."
- Bug: the transmute hold's slot swap (`bomb_policy.transmute_hold_pick`:
  any resource pick -> Plenty on auto, the Transmuter held) ran on every
  floor, while the hold worker holds the Transmuter only from
  TRANSMUTE_HOLD_MIN_FLOOR (60 since this morning). Below 60 the Transmuter
  was never fired (stock near its cap, 2919). New `floors.transmute_hold_here
  (exact)`: the swap only on a read floor >= the minimum; below it and on a
  guessed floor the normal rule picks (larger stock), the Transmuter included.
- `floors.drones_wanted(floor, exact, applied)`: "running" while the
  Transmuter is the applied auto-fire bomb (it does no damage, game setting;
  paused drones would clear nothing). The inverted hold will need its own
  exception (hand-fired Plenty clears).
- Tests: test_transmute_hold HoldFloorGateTest; test_drone_pause
  test_transmuter_on_auto_keeps_drones; test_autoplay, test_arbiter,
  test_arbiter_cutover, test_econ, test_veinmorph, test_prestige_safety.

### Upgrade Pickaxe Buy only while lit (craft_and_buy)

- Owner ~11:20: "The manual click on buy pickaxe upgrade that happens as an
  alternative to buy all only needs to click if the button is active (and
  only until unavailable)."
- New step `tap_while_lit` (x, y, count, count_interval_s): taps a Buy button
  only while a fresh frame shows it lit (`targets.buy_lit`, bright red), at
  most `count` taps, stopping at the first dark look; logs the number of taps.
  Both pickaxe-only branches of craft_and_buy use it (was 20 blind taps at
  (752,400)). Validation and workflow editor support added.
- Tests: test_autoplay TapWhileLitTest (stops when dark, limit, real dark
  pickaxe frame, both branches use it); test_workflow_engine,
  test_config_safety, test_targets; node 59/59; definitions load.

### Drones back on before leaving the mine; item quantity check on real frames

- Owner (via the coordinator): "We must turn on drones when any workflow needs
  to move away from the mine screen. Otherwise it does nothing but waste
  transmute while away." (The Transmuter's damage is off by a game setting.)
  One hook at the common point: `core.tapper.tap` runs a leave hook before a
  tap in LEAVE_MINE_BOXES (bottom bar: pins, main menu, Store; the item bag
  button; the Event button). `floors.resume_drones_for_leaving`: only while
  the drones were paused by DRONE_PAUSE_BELOW_FLOOR (`_drones_paused`, read
  from the right toggle after each auto-fire check) and never during the
  owner's pause; on a fresh mine frame it opens the bomb panel if needed,
  switches the right toggle to running (verified), closes the panel again if
  it opened it. Back on the mine the auto-fire check pauses them again on
  floors below the setting. `floors.drones_paused()` exposes the state.
- Items (coordinator's frames tests/data/items/bag_qty_{1x,10x,100x,
  1x_after_cycle}.png): the quantity button cycles 1x -> 10x -> 100x -> 1x and
  carries no state; the Use text is "Use", "Use/10x", "Use/100x". New
  templates use_10x_tpl / use_100x_tpl (1.0 on their faces, <= 0.66
  elsewhere); 1x = plain "Use" >= 0.95 and no 10x / 100x line; at most 2
  quantity taps, re-read after each; no Use otherwise.
- Tests: test_drone_pause DronesOnBeforeLeavingTest; test_items
  UseQuantityTests on the four real frames; test_tapper, test_autoplay,
  test_freebies, test_transmute_hold, test_overlay_guard.

### Items: Use only when the big Use button reads one item (1x)

- Owner ~10:40: "Allow the flow that runs when the bomb recharge buff is
  detected and goes and consumes the chaos totem to switch from 10x or 100x
  around to 1x before firing" and "I always just look at the text on the
  great big red button".
- `items._use_one` (every item use, the Chaos Totem flow included): before
  Use, the Use button must match the plain "Use" template at 0.95 (one item;
  0.998 on the live bag). Otherwise tap the small red quantity button left of
  it (~(658,1328), only while a fresh frame shows its red face) and re-read,
  at most 3 taps; if Use never reads plain "Use", nothing is used.
  `_bag_open` also accepts the open bag when Use shows another quantity (the
  quantity button), which before would have read as "item bag did not open".
- Unverified in game: that the small button is the quantity switch and what
  the Use text looks like at 10x / 100x (no frame yet); the rule only ever
  taps Use on the plain "Use" text.
- Tests: test_items UseQuantityTests (synthetic "not 1x" frame from the live
  bag: bag counts as open; one tap back to 1x; never 1x = no Use; no tap
  without the button).

### Challenge targets and the star-buff yield (CodeRabbit F9, F10)

- Found by CodeRabbit on the phase 4c PR, relayed by the coordinator. F10:
  `yield_floor` clears `state.target_hold`, which `challenge_tick` also read
  as "this challenge is active", so a yielded challenge looked like an arm
  saved before a restart and was released below `min_charges`. F9: `tick`
  ran `challenge_tick` before the yield check, so a challenge could take its
  floor back during the star buff.
- `targets.tick` decides the yield first and passes it to `challenge_tick`.
  A challenge is active while it holds its floor or is armed in this process
  (`_armed` + saved arm); only an arm saved before a restart takes the old
  release path. During a yield an active challenge keeps its arm (prestige
  held) without taking the floor; completion (yellow dot) and Plenty 0 still
  end it; an inactive challenge does not start. `holding_prestige()` also
  covers a yielded, armed target.
- Tests: test_challenges test_star_buff_yield_keeps_an_active_challenge,
  test_yield_then_complete_while_active; test_targets, test_veinmorph,
  test_autoplay, test_prestige_safety, test_arbiter.

### Item bag: one more tap when the first one is dropped (Chaos Totem flow)

- buff_totem logged "item bag did not open" at 09:08, 10:03 and 10:19. At
  10:19 the flow closed the bomb panel at 10:19:05 and tapped the bag at
  10:19:06; no frame in the next 4 s showed the open bag. The open-bag check
  itself matches the live three-row bag (tests/data/items/
  bag_three_rows_chaos_totem.png), so the tap was dropped.
- `items._open_bag`: if the bag is not open after the wait and a fresh frame
  still shows the closed bag button, tap it once more; otherwise abort as
  before (no blind tap).
- Not done yet: the owner's request to switch the item use quantity from
  10x / 100x to 1x before the totem is used (the selector was not found on
  the bag screen; asked the owner where it is).
- Automator note: on 2026-12-12 10:27 a manual tap meant for the bag hit the
  main menu's speaker button (the menu was open). Rule since then (coordinator):
  manual taps and new flows tap only after a fresh frame confirms the expected
  screen at that spot; an unexpected open menu aborts the step.
- Tests: test_items OpenBagRetryTests (retry opens; no retry without the bag
  button; the three-row bag reads the Chaos Totem).

### No upgrade buying while a target collects its resources

- Owner ~10:20: "For some reason the bot went back to the jungle when it
  already had those resources. Then it collected to the threshold where the
  resources could be used to buy an upgrade. Now they are lacking. Disable
  auto-buy during active target seeking. (Not when they are queued but
  waiting on gems, when they are actually collecting resources.)"
- Cause (bot.log): 10:02:47 the Jungle target read Macawrock ok, Cocore ok;
  10:03 the star buff made it give up its floor (still armed); craft_and_buy
  at 10:04, 10:08 and 10:14 then ran Buy All, because its pickaxe-only branch
  used `target_farming_w2` (a held World 2 farm floor), which a yielded target
  does not have; Buy All spent the Cocore (World 2 Bomb Damage row) and the
  target went back to floor 63 (10:10:43 "Cocore=short").
- New condition `target_collecting` (armed via `targets.armed_name()`, not
  `waiting_nonbar`). craft_and_buy's Buy part now runs only under
  all[upgrades_buy_on, not target_collecting]: no Upgrades visit at all while
  a target collects (Craft All still runs: it turns ores into the bars). A
  target waiting for gems / veins releases its arm, so buying runs then.
  Workflow editor option added.
- Tests: test_targets TargetCollectingTest + the farming test; test_autoplay
  CraftBuySettingTest (new gate); test_workflow_engine, test_config_safety,
  test_veinmorph; node 59/59; load_workflow_definitions OK.

### DRONE_PAUSE_BELOW_FLOOR: drones paused on the one-shot floors; transmute hold from 60

- Owner ~09:50: "Transmute holder to 60." Local TRANSMUTE_HOLD_MIN_FLOOR 0 ->
  60 (resource panel: while holding, a bar row showed in 85% of reads on 65,
  51% on 51, 24% on 46).
- Owner: "what is the first level where a bomb doesn't one shot the ores?
  Below that level drones are to be paused unless grainbow activity is on.
  Note that drones do interfere with auto bomb." Last recorded answer: 55
  (2026-12-08 survey and owner: 54 still insta-clears, the slowdown starts at
  Valley 55, "Ultra crit+ only"); not re-measured in the current deep run.
- New setting DRONE_PAUSE_BELOW_FLOOR (floors, int, live, 0 = off; local 55):
  `floors.drones_wanted` -> the bomb panel's right "Drones Paused" toggle is
  set paused on a read floor below it while Grainbow (activity "rainbow",
  workflow grainbow_fire) is off, running from it or with Grainbow on, left
  alone on a guessed floor; applied by the auto-fire step's `fix_toggles`
  (the toggle's old rule, always running, is unchanged with 0). Toggle log
  label now "all drones (right toggle)".
- Tests: test_drone_pause DronesBelowFloorTest; test_autoplay, test_registry,
  test_settings_patch_api, test_config_safety, test_arbiter, test_veinmorph,
  test_econ, test_buff_zone, test_challenges, test_prestige_safety.

### STAR_PREFER_ZONE "valley+stone"

- Owner ~09:30: "Star buff target priority to valley -> stone." New choice
  `valley+stone` (Valley 55-60 and Stone 1-8; the deepest star floor inside
  either, so Valley first, then Stone, else the deepest). Local
  STAR_PREFER_ZONE auto -> valley+stone. It applies to every star floor pick
  (buff parks and star following) and, below its excess, to the floors where
  the Veinmorpher fires.
- Tests: test_veinmorph TwoZonePreferenceTest.test_valley_then_stone,
  test_registry, test_settings_patch_api, test_config_safety.

### A yielded target stays armed and keeps holding the prestige

- Coordinator on 2d21469: close the named trade-off; the prestige hold must
  follow "target armed and unfinished", not "target holds the floor".
- New `targets.yield_floor()`: the star buff / excess-Veinmorpher yields clear
  only the floor (target_hold, target_floor, target_veins, the farm floor)
  and keep `_armed` and the saved `_armed`, so `prestige_check` stays held
  through `_saved_target_enabled` ("[TARGET] floor given up (...); still
  armed, prestige held"). The next tick without a yield takes the floor back.
- `_saved_target_enabled` now skips a `_disabled` step, so disabling an armed
  target's step frees the prestige (as turning its workflow off did).
- Side effect: while yielded the target is still armed, so `targets.saving()`
  keeps banking Plenty / the Transmuter as during its farm (the Veinmorpher is
  not affected).
- Tests: test_veinmorph test_yielded_target_still_blocks_prestige (held while
  yielded; freed when disabled; freed when bought) and the yield tests check
  the target stays armed; test_targets, test_autoplay, test_prestige_safety,
  test_workflow_engine, test_arbiter, test_econ, test_challenges.

### A target gives up its farm floor while the star buff runs (every mode)

- Owner ~09:20: "Is target chasing taking priority over star tracking when buff
  is on?" (yes: 09:09:55 buff start, the Jungle target held floor 62 until the
  Veinmorpher's excess released it at 09:12:23) -> "Yes, apply fix as standard."
- `floors.target_yield()`: "the star buff is on" (`star_buff_active`, any floor
  mode) or "the Veinmorpher is in excess" (delve_stars). `targets.tick`
  releases its hold for either; `manage_star_floor` also releases a held target
  at once while the buff runs (the star_buff_start watcher queues the floor
  manager, which no longer waits for the next target check). The target
  re-arms on its next check after the buff.
- Note: a released target no longer holds the prestige during the buff (the
  prestige rule is "never" in the current deep run).
- Tests: test_veinmorph (star buff yields in every mode; manage_star_floor
  releases the target), test_targets, test_autoplay, test_buff_zone,
  test_arbiter, test_econ, test_challenges, test_prestige_safety,
  test_workflow_engine, test_watchers.

### Architecture plan: owner decisions on triggered workflows and the challenge preset

- Owner 2026-12-12: `floor_manager` keeps triggering from the buff watchers,
  with the response guided by the strategy; `grainbow_fire` fires when the
  Grainbow auto-pause (the drone-pause mode button) is detected; the rightmost
  drone pause button never triggers anything; the `challenge` preset is
  deferred. Recorded in docs/ARCHITECTURE_IMPLEMENTATION_PLAN.md (prestige
  safety rule 3, phase 2 item 1 and item 5). Docs only, no behaviour change:
  today's Grainbow trigger already reads only the mode button.

### STAR_PREFER_ZONE auto falls back to the deepest star floor

- Owner ~05:40: "Make auto fallback deepest". `floors.star_prefer`: with auto
  and no target short of veins, the deepest star floor (up to STAR_MAX_FLOOR)
  instead of the floor manager's prefer_floors (19-24). This also makes the
  Veinmorpher's below-excess range (`floors.vein_prefer`) empty in that case,
  as with "deepest". Local STAR_PREFER_ZONE deepest -> auto after the deploy.
- Local VEINMORPH_MIN_FLOOR 19 -> 1 (~05:45, owner: "Stone is next after this
  unlock"): the Veinmorpher may fire on every floor (still up to STAR_MAX_FLOOR).
- Tests: test_autoplay (auto without a short target -> None), test_veinmorph,
  test_drone_pause, test_targets, test_arbiter, test_econ, test_registry,
  test_settings_patch_api, test_buff_zone, test_challenges.

### delve_stars: the Veinmorpher in excess goes first, over a target's farm floor

- Owner ~05:30: "Bot appears to be using transmute even though veinmorpher is
  in excess. This isn't intended. Please allow veinmorpher use when in excess
  (by moving to a suitable floor. We had star tracking enable for this". Seen:
  Veinmorpher 2659 (excess 2000) while the re-enabled Jungle target held floor
  62 (past STAR_MAX_FLOOR 60, so no Veinmorpher) with Plenty / the Transmuter.
- `floors.active_priority` in `delve_stars`: Veinmorpher in excess (hysteresis
  as in veinmorph, `_vein_excess`) -> stars; else Deep Delve while live; else
  stars. New `floors.vein_yield()`: in delve_stars `targets.tick` releases its
  farm hold while the Veinmorpher is in excess ("[TARGET] released (...: the
  Veinmorpher is in excess -> star floors first)") and re-arms once it is not.
- Local STAR_PREFER_ZONE auto -> deepest again (~05:34, owner: "Priority for
  veins is currently the deepest ones", the Valley veins for the Jungle unlock).
  With auto the star floors went to 19-24: the target's vein shortage is only
  recorded by a full target check, and a target yielding to the Veinmorpher
  returns before that check (fresh process), so `vein_prefer()` was empty.
  Live 05:34:48: moved to star floor 59.
- Tests: test_veinmorph DelveStarsPriorityTest (excess first, hysteresis, other
  modes keep the target; the target releases its floor); test_targets,
  test_strategy_adapter, test_autoplay, test_econ, test_arbiter,
  test_prestige_safety, test_workflow_engine.

### Floor mode delve_stars; floor 65 hold ended; Jungle target back on

- Owner ~05:00, after reading Triple Contract Chance in game (12/20; level 13
  costs 2.27e9 Rafflenium Bars + 685e9 gold, levels 13-20 ~7.4e10 bars, ~35-53 h
  on floor 65): "Consider that level sufficient. Finished on that floor. Turn on
  contracts deep dive. When that isn't active set star chasing on (which
  implicitly does the next target vein collection)."
- New FLOOR_PRIORITY choice `delve_stars` (`floors.active_priority`):
  "contracts" (Deep Delve contract jumps, star floor only with the buff) while
  `delve_on()` (workflow Contracts: Deep Delve on and Plenty / the Transmuter
  in excess, hysteresis down to excess - range), else "stars" (follow star
  floors; STAR_PREFER_ZONE auto prefers the zone a waiting target is short of).
- `Unlock Jungle Zone Veins` target step enabled again (Valley veins).
- Local: DEEP_HOLD_FLOOR 65 -> 0, FLOOR_PRIORITY veinmorph -> delve_stars,
  STAR_PREFER_ZONE deepest -> auto, workflow contracts_delve on.
- Tests: test_veinmorph DelveStarsPriorityTest, test_targets (Jungle step on;
  restore test now uses the disabled Platinize step); test_strategy_adapter,
  test_registry, test_settings_patch_api, test_config_safety,
  test_prestige_safety, test_autoplay, test_workflow_engine; node 59/59.
- Not verified live yet: the first delve/stars flip.

### Phase 3a: the auto-fire bomb table runs in shadow

- Plan phase 3a (`docs/ARCHITECTURE_IMPLEMENTATION_PLAN.md` section 6). No
  behaviour change and no new setting: the table is journaled only.
- New pure modules `features/policy/facts.py` (named facts, stock levels
  `unknown`/`empty`/`available`/`excess` with hysteresis seeded from the
  firing bomb), `autofire.py` (eligibility, rows 1-6, the strategy's value
  rows, `off`) and `guards.py` (guards 1-4 and 6; guard 5 is drones, phase
  4). Presets gain internal `bombs.order`, `bombs.park` and `bombs.exp`
  (`config/strategies.bomb_data`, not stored fields, no dashboard editor
  before phase 6).
- `arbiter.decide` computes the table on the same beliefs and journals
  top-level `table` and `table_because` next to `actuated`; nothing actuates
  from it. `_journal_state` also records `TRANSMUTE_HOLD` and
  `TRANSMUTE_HOLD_FORCE`. The owner's adopted `TRANSMUTE_HOLD=long` rule is
  modelled as an input (Plenty on auto-fire, Transmuter held); the trial
  variants and FORCE are not.
- `tools/strategy_replay.py` rebuilds each `exp_autofire` record's beliefs
  and strategy, recomputes the table, and groups table/actuated differences
  with counts and first timestamps; trial records are skipped in a separate
  count. `tools/arbiter_journal.py --ready` now explains the deep-run,
  3x-buff and contract-hold reasons.
- Verified: `tests/test_policy_facts.py` (16), `tests/test_policy_autofire.py`
  (40: one per row, guard and owner decision a, b, c, g, h),
  `tests/test_policy_journal.py` (3) and `tests/test_strategy_replay.py` (8);
  the existing arbiter, strategy store and strategy adapter tests pass
  unchanged; full suite 1457 tests OK on triton with
  `OBELISK_NO_DEVICE=1`. Shadow only: no live check, no game action.
- **Review follow-up 1** (Muse PASS; CodeRabbit 2 major, 4 minor): guard 3
  no longer turns a Founders pick off (that bomb has no tracked stock); a
  malformed `bombs`/`exp` strategy value reads as empty and a non-numeric
  parked floor skips only the hold claim; `beliefs.config_belief` now carries
  `deep_hold_floor` and `climb_floor`, so the live beliefs can claim a hold
  (0 means off, the current `DEEP_HOLD_FLOOR` after the 2026-12-12 05:00
  change); the replay tool exits 2 only when no input could be opened (a
  readable empty journal succeeds) and runs as
  `python tools/strategy_replay.py` from the repo root; the `--ready`
  contract-hold explanation needs the expected legacy/arbiter pair and the
  hold facts. Tests added for each; the table follows the delve claim under
  the new `delve_stars` floor mode (it never reads the mode name).
- Merged the phase 2 base head `8aff5ec` (which merged `saturn-autoplay`
  `df09028`): `delve_stars` is offered by
  `config/strategies.FLOOR_MODE_CHOICES` and `features/policy/strategy.py`
  derives its own list from it. The table needed no new branch: it follows
  the `delve` activity that `delve_stars` resolves to (and a star floor
  otherwise), never the mode name; a test pins both resolutions.
- Merged `saturn-autoplay` `305fa2a` on top: in `delve_stars` a target
  releases its farm floor while the Veinmorpher is in excess
  (`floors.vein_yield()`). `config_belief` carries `vein_yield` and the
  activity claims skip `target_farm` on that tick, so the vein-spend row
  fires; a test pins both states. The table still never branches on the mode
  name.
- **Review follow-up 2** (coordinator, Muse delta at `8decf4b`: PASS): the
  shadow read must not move live state. `floors.vein_excess_peek()` is the
  pure read (same answer from `_last_vein`, `excess()` and the current
  `_vein_stars`, no latch move, no `[FLOORS]` transition log) and
  `vein_yield(peek=True)` uses it; `config_belief` calls the peek, while
  `active_priority` and `targets` keep the mutating path. Tested across both
  threshold directions: `floors._vein_stars` is unchanged and nothing is
  logged, the belief reports the would-be value, and the live call still
  latches. `econ.exp_gain_ready()`'s lazy `_loaded` file load is left as is
  and documented as an idempotent load, not a decision.
- Not yet: phase 3b, the coordinator's replay of a copy of saturn's journal
  and the owner's difference review; the cutover that actuates the table is
  phase 3c.

### Hardening: windows left over the game, Freebies never leaves the Store open

- Owner: "add hardening" after the 2026-12-11 23:20 stall (a Play billing
  error sheet over the Store, 35 min of "game not running").
- New `features/overlay_guard.py` (setting `OVERLAY_GUARD`, on, live): after
  60 s of "game not running" another app in front (`dumpsys window` focus,
  else a white Android sheet) gets the Back key once (never a tap inside it,
  never while the game has the focus), a game menu left open is closed with its
  known close button, anything else is reported once after 5 min with an
  incident bundle. Freebies closes what its visit left open, also after a
  failed visit. Details: RELIABILITY.md "Windows Left Over the Game".
- Verified: tests/test_overlay_guard.py (the live Play sheet frame, every
  full game frame in tests/data below 0.1 white, focus parsing, no Back while
  the game has the focus, each action path, lock, pause, report once), tests/test_freebies.py LeaveStoreTests, and the
  related test files (520 OK). Not yet seen live.

### Uncertain floor keeps the applied auto-fire bomb (no more "off")

- Owner ~00:15: "Change the autofire policy when uncertain back to continuing
  with whatever it was doing." 00:07:19: the floor reading of the 65 hold was
  lost for a moment, the parked rule said off, and the guessed-floor exit let
  "off" through as the safer action, so Plenty (with the transmute hold)
  stopped until the floor was read again.
- The guessed-floor exit (arbiter.decide and the legacy chain in
  floors.manage_autofire) now keeps the applied bomb for any change, "off"
  included. Exceptions: target farming (as before), Grainbow hunting known to
  be on (keeps its off), and resource bombs switched off by the step setting.
- Verified: new DecideTableTest case "unknown floor keeps the applied bomb"
  (parked, guessed floor: was off, now Plenty); test_arbiter,
  test_arbiter_cutover, test_veinmorph, test_econ, test_autoplay,
  test_targets, test_drone_pause, test_transmute_hold, test_challenges pass.

## 2026-12-12

### `/api/state` reports the pause and its auto-resume

- Owner: expose the pause state in the API. `/api/state` keeps
  `automation_paused` and adds `pause`: `paused`, `since_ts`, `paused_s`,
  `auto_resume_min` (`AUTO_RESUME_PAUSE_MIN`, 0 = off), `auto_resume_at_ts`
  and `auto_resume_in_s` (`features/auto_resume.status`, read only; a bot
  restart re-pauses and starts the clock again).
- Verified: tests/test_auto_resume.py (status values, auto-resume off, never
  writes, carried by `build_state_dict`), test_game_state,
  test_floor_priority_api, test_incidents_api, test_settings_patch_api,
  test_autoplay.

## 2026-12-11

### Phase 2 of the redesign: the strategy is the source

- Problem: the owner's mode was spread over ten settings (`FLOOR_PRIORITY`,
  `PRESTIGE_TARGET_LEVEL`, `PRESTIGE_MAX_LEVEL`, `PETS_PRESTIGE_LEVEL`,
  `HAPPYBOT_PRESTIGE_LEVEL`, `CRAFT_BUY_UPGRADES`, `BUY_ALL_PASSES`,
  `SELL_SURPLUS`, `CONTRACT_PLAN`, `PRESTIGE_TRANSMUTER`) and six workflow
  Auto switches, and nothing recorded a saved set of them. Phase 1 read
  them behind one record; the owner still had to flip them by hand.
- Change (plan phase 2, behaviour: none intended):
  - New `config/strategies.py` (pure data): six presets (`deep`, `farm`,
    `leveling`, `prestige`, `pets` extends `prestige`, `happybot` extends
    `pets`) with the design's values, an owner rationale per preset, the
    `FIELDS` schema (dotted keys, group, kind, limits, editable) and strict
    and lenient validation. The live 2026-12-11 configuration is `deep`.
  - The strategy store is the section `strategy` of
    `config/user_settings.json`: `{"active": "<preset>", "overrides":
    {"<preset>": {"<dotted.field>": value}}}`. Written atomically and
    merged into the existing document under a new reentrant
    `document_lock()` in `config/json_store.py`, which the settings patch
    route now also holds, so a patch and a store write cannot lose each
    other's keys. `config/validation.py` validates the section.
  - `features/policy/strategy.current()` now builds the record from the
    store (cached only by the file's mtime and size) and fails closed to a
    never-prestige record. Before the store exists it still answers from
    the phase 1 adapter, so a dev host or a test keeps today's answers; a
    level rule with no level reads as `xp`, never a prestige at 0.
  - Migration, once at start (`web.app.run_server` calls
    `strategy.ensure_store()` before the bot thread): when the section is
    missing, the old settings and `temp/workflow_auto.json` become the
    nearest preset plus one override per differing field; the old
    `PETS_PRESTIGE_LEVEL` / `HAPPYBOT_PRESTIGE_LEVEL` (and the generic
    target/latest levels) are seeded onto their presets, so switching to a
    preset later behaves like today's mode. A missing, empty or corrupt
    `user_settings.json` gives `deep` with prestige never and a
    `[STRATEGY] migration: ...` warning; a corrupt file is not replaced.
    The old keys stay in place and are no longer read (phase 6 retires them
    from the settings model and leaves them in the file for one release), so
    reverting the phase restores the old behaviour.
  - The six policy switches (`auto_prestige`, `contracts_delve`,
    `grainbow_fire`, `target_upgrade`, `contracts_buy`, `exp_gain_rush`)
    are views of strategy fields: scheduling reads the strategy (fail
    closed), `toggle_wf` routes to `strategy.toggle_policy_switch`, and
    every change mirrors the derived on/off into `temp/workflow_auto.json`
    and the runtime entries through the existing `_save_auto` (coordinator
    decision: the mirror stays, so a rollback sees the same switches).
    The Auto-Prestige switch on a prestiging preset with an overridden
    rule clears the override; off sets `never`; on a never preset it writes
    the armed marker (review follow-up 2 below) and logs
    `[STRATEGY] owner: ...`. The switch click is the owner's arming: the
    toggle passes `confirm` itself, so there is no separate confirmation
    prompt on that path (the cards ask for preset switches, resets and
    field saves that would arm).
  - The buy conditions (`upgrades_buy_on/off`, `sell_surplus_on`,
    `contract_plan_deep/fight`, `prestige_transmuter_on`), the Buy All
    pass limit, the prestige Transmuter override and the Chain belief now
    read `strategy.current()`; the arbiter journal's `settings` block
    records the strategy's floor mode and Transmuter field.
  - Dashboard: a new Home card "Strategy" (phone first) with the preset
    selector and the active preset's fields generated from `FIELDS`, each
    marked "changed" with its preset value and a reset, a "changed from
    the preset" count with Reset all, and a confirmation (and a server
    `409 needs_confirm` guard) when a switch would start a prestiging
    preset. `GET /api/strategy`, `POST /api/strategy/active|field|reset`.
    The Run settings card no longer lists the ten retired keys; they stay
    saved, validated and in `LIVE_KEYS` but are hidden from the settings
    form (`registry.Setting.retired`). `POST /api/floor_priority` writes
    the store and keeps the old key in sync. The full-replace
    `POST /api/config/settings` (used by scripts, not the form) keeps an
    existing strategy section when the posted document has none, so it
    cannot wipe the store.
  - The Strategy card separates the two Buy All meanings (automator,
    2026-12-11): the stored field is labelled "Buy All passes (0 = no
    limit)" and a read-only row "Buy All every pass (pets/happybot)" shows
    `buy.buy_all_unlimited`, the flag the pets and Happy-Bot floor modes
    derive. The `Buy` record docstring, the module note and the field hint
    say the same. Labels and documentation only, no behaviour change.
  - Review follow-up 2 (2026-12-11, after the Muse and CodeRabbit
    reviews; nothing was live-triggerable with the 2026-12-11
    configuration but every finding is fixed):
    - One choke point: every store mutation (actions, policy switches,
      migration, reset) goes through `strategy._commit(mutate, *,
      confirm, owner_action, preset)`. It re-reads the store under a module
      `RLock`, applies the change, validates, saves atomically, invalidates
      the cache and mirrors the derived switches, so two dashboard saves
      on different keys both persist instead of one overwriting the
      other, and a save that follows a concurrent preset switch cannot
      land on the wrong preset: `set_field` / `reset_field` / `reset_all`
      take the preset the card had selected and are rejected as stale when
      the active preset changed: `strategy.StalePreset` answers 409 with
      `stale: true`, changes nothing, and the card reloads itself and asks
      the owner to repeat the edit.
    - A stored rule cannot start a prestige, though the marker can (a hand
      edit is the owner's own file; see the honest wording in
      PROJECT_CONTEXT). `config/strategies.py` gained the
      internal marker field `prestige.armed_by_owner` (bool, accepted from
      a hand-edited file); a stored `prestige.rule` other than `never` is
      dropped on load with a warning (`... needs the Auto-Prestige
      switch (dropped)`), an unknown value stays `never`, and
      `validate_section()` now rejects a non-never rule on save. The
      Auto-Prestige switch stores the intent as the marker, which
      `current()` turns back into `level` (preset level) or `xp` (level
      0); the phase 2 migration writes the marker for a derived
      `auto_prestige` too, so a migrated armed config keeps its answer
      and a `reset_field("prestige.rule")` / `("prestige.
      armed_by_owner")` is refused because the switch owns them. A
      contradictory hand-edited pair (explicit `never` plus the marker)
      reads as `never`.
    - Confirmations cover every transition out of `never`: any commit
      whose preset rule goes `never` -> `level` / `xp` returns
      `{"needs_confirm": true, "preset", "rule", "at_level"}` unless
      called with `confirm=True`. That catches selecting a prestiging
      preset from a never preset, the Auto-Prestige switch, and Reset /
      Reset all on a prestiging preset whose rule had been overridden to
      `never` (the earlier reset path could start a prestige without
      asking). `/api/strategy/active` reports the target preset's
      effective rule (overrides included), not the preset's base rule.
    - `current()` no longer falls back to the legacy settings adapter
      once `ensure_store()` has run: a store that is deleted or becomes
      unreadable afterwards reads as `deep` with prestige never, so a
      broken file cannot revive an old armed configuration.
    - The full-replace `POST /api/config/settings` never writes a
      strategyless document: it carries the current section over, and if
      the current store cannot be read it answers 500 and writes nothing.
    - Dashboard: every store action goes through one `stratSend()` helper
      that posts with the selected preset, reads the server's 409 payload,
      prompts with the server's own sentence (e.g. "happybot prestiges at
      level 135; confirm the change") and repeats the request with
      `confirm: true` only after the owner clicked OK; a cancelled prompt
      sends nothing more. Field saves, resets, Reset all and preset
      switches share it, and the helpers return their promise so a test
      can await the flow (`web/static/js/dashboard-strategy.js`).
  - Review follow-up 3 (2026-12-11, CodeRabbit delta review of the
    follow-up 2 head; Muse passed):
    - The settings endpoints never write the strategy section (CR F5): a
      `strategy` section in a full-replace or patch body is dropped before
      validation, with `[STRATEGY] settings save: strategy section in the
      request ignored (use the Strategy card)` in `bot.log`, and the stored
      section is carried over under the existing rules (unreadable current
      file aborts without writing, initialized but sectionless gets
      deep/never). `/api/strategy/*` and `_commit` remain the only way to
      change the store, so no settings body can arm prestige without the
      confirmation.
    - `config/validation.py` accepts `prestige.armed_by_owner` only as a
      boolean (CR F7), matching the store. Before this, a stored arming
      marker made every `GET /api/config/settings` and every patch fail
      with "unknown strategy field": the marker was introduced in
      follow-up 2 without teaching the settings validator about it.
    - `stratSend()` captures the preset the card showed once and sends it
      with the first POST and the confirm retry (CR F8), so a refresh
      between the two cannot land the edit on another preset.
    - The card does not re-render from a `GET /api/strategy` that resolves
      after the owner started editing (CR F3): `stratBusy()` is checked
      again in the response handler, so the input and its value stay.
    - `/api/strategy/reset` validates its body (CR F4): `{"all": true}`
      resets every override, otherwise a field key is required; an empty,
      ambiguous or malformed body is a 400 and changes nothing. Before,
      `{}` (and any body without a key) reset every override.
    - A non-finite number (`Infinity`, `-Infinity`, `NaN`, which Python's
      JSON reader accepts) is a `ValueError` and a 400 instead of an
      `OverflowError` and a 500 out of `int()` (CR F6).
    - The final scheduler guard and `retry_waiting_now()` use
      `_wf_auto_enabled(slug, rt)` like `_eligible_workflows` (CR F2), so a
      policy workflow is judged by the strategy and a mirror that is a
      moment behind (or stale after a hand-edited store) cannot skip it.
      For every other workflow the predicate is the runtime flag, so their
      behaviour is unchanged; the window was the time between `_commit`
      writing the store and the mirror running, and after a stale mirror.
    - CR F1 (mode_level) was already the phase 1 behaviour: `_record()` sets
      `mode_level` only when the floor mode is pets or happybot, so a
      prestige preset with `at_level` 160 keeps `mode_level` 0 and the
      `prestige_level` watcher stays silent there. No code change; a test
      pins it against `legacy_snapshot()`.
  - Review follow-up 4 (2026-12-11, CodeRabbit full diff of the follow-up 3
    head; Muse passed):
    - Fail-closed load (CR F6/F7): a non-object `overrides` map, or a
      non-object entry for the active preset, reads as prestige `never`
      instead of the preset's own rule, and an unknown `active` falls back to
      `deep` with deep's arming marker dropped, so an unknown name cannot
      inherit an arming nobody gave. `_record()` applies the same rules, and
      the normalized section keeps `prestige.rule: never`.
    - The card and the bot agree when the store is unavailable (CR F8):
      `payload()` adds `store_unavailable`, `_store_section()` shows the
      conservative `Strategy()` record (prestige never, no activities,
      contracts off, upgrades on) that `current()` runs on, and the card
      renders a "strategy store unavailable" note. The deep preset's
      defaults are never shown in that state, because they would turn Deep
      Delve back on.
    - A failed start no longer rewrites the saved switches (CR F9):
      `sync_policy_switches(record, persist=False)` updates the runtime
      entries only, so `temp/workflow_auto.json` keeps what it had.
    - A confirmation is bound to the candidate the owner was shown (CR F4):
      the 409 carries `{preset, rule, at_level}`, the card repeats the
      request with `confirm: true` and `expect`, and `_commit` recomputes the
      candidate under its lock. A changed candidate answers 409 again and
      writes nothing; the card reloads and says so instead of retrying. The
      Auto-Prestige switch still commits with `confirm=True` alone, because
      the switch click is the arming.
    - A mirror failure no longer reports the change as failed (CR F10):
      `_commit` logs `[STRATEGY] could not mirror the policy switches: ...`
      and returns the committed payload, and `toggle_wf` answers with
      `policy_switch_state()` when the store call raised.
    - `prestige.mode_level` is its own field (CR F2): the presets carry it
      (0 for prestige/farm/leveling, 160 pets, 135 Happy-Bot), `_record()`
      reads it and zeroes it outside pets/Happy-Bot, the migration writes it
      from the old floor-mode level key, and `prestige.at_level` stays the
      effective level. A legacy `PETS_PRESTIGE_LEVEL` 0 with a target of 160
      migrates to `at_level` 160 and `mode_level` 0: the level rule fires and
      the pets watcher stays silent, as in phase 1.
    - A legacy level of 0 is a real value (CR F15): the migration writes it
      as an explicit override when it differs from the preset, instead of
      reading as absent. Unreadable values still seed nothing.
    - `normalize_user_settings()` normalizes `strategy` on its own (CR F5):
      `"strategy": null` or a broken value warns and reads as deep with
      never, and the other sections (an ADB override, for example) still
      load instead of failing the whole file.
    - Both strategy POST handlers reject a non-object JSON body with 400 (CR
      F14); before, `[]` reached `body.get(...)`.
    - Dashboard (CR F12/F13): a mutation response does not replace a control
      the owner is typing into (the accepted payload renders once editing
      ends, on `focusout`), and a generation counter discards a
      `GET /api/strategy` that began before a completed mutation.
    - Docs state how a prestige can actually start (CR F1/F3/F11): a hand-
      edited file can arm through `prestige.armed_by_owner` or by selecting a
      prestiging preset, only a raw non-never `prestige.rule` is rejected,
      the dashboard confirmation covers dashboard changes only, and the
      Auto-Prestige switch is `confirm=True` itself.
  - Review follow-up 5 (final) (2026-12-11, CodeRabbit full diff of the
    follow-up 4 head; Muse passed, the coordinator's review closes the
    follow-up):
    - A present but invalid `prestige.at_level` / `prestige.mode_level` in a
      stored preset disables that preset's prestige (`prestige.rule: never`)
      instead of dropping the key and letting the preset's own level come
      back; an absent threshold still inherits (CR F2).
    - The store cache key includes the file identity and inode change time
      as well as mtime and size (CR F3), so an in-place edit or a replacing
      write with a restored mtime is read again. The test skips where the
      filesystem records no ctime change for a rewrite inside its tick (the
      CI runner on 3.14 did not); the dashboard's own writes invalidate the
      cache explicitly, so the key is the fallback for an external edit.
    - A confirmation is checked even when the change is armed-to-armed (CR
      F8): a stale `expect` asks again. The unbound form (the Auto-Prestige
      switch, scripts) is unchanged.
    - Over HTTP a confirmation needs both `confirm: true` and the `expect`
      candidate (CR F10): a direct API client cannot arm without naming what
      it was shown. The Auto-Prestige switch still calls the store with its
      own unbound confirm.
    - A negative legacy prestige level is dropped with a
      `[STRATEGY] migration:` warning instead of failing the whole migration
      through `validate_section()`; the prestige, pets and Happy-Bot seeds
      and the derived active fields all handle it the same way (CR F13).
    - One decision reads one strategy record: the floor bomb override uses
      the same record for the Exp gate, its log line and the Transmuter
      check (`exp_gate_open(floor, record)`, `econ.summary(record)`), and
      `econ.buy_all_spent()` reads one `Buy` record for the limit and the
      unlimited flag (CR F4, F9).
    - The startup fallback is scoped to its root (CR F5): a corrupt file in
      one root no longer keeps another root from migrating.
    - The migration only writes when the store is still absent, checked under
      `_commit`'s lock, and logs `a strategy section appeared during start;
      kept it` otherwise (CR F16).
    - Policy switch toggles are refused while the store is unavailable (CR
      F12): the fallback record is not what a save would start from, so a
      toggle would write the deep defaults and change the other five
      switches. `toggle_wf` logs the refusal and reports the state that is
      still shown.
    - Tests (CR F1, F6, F7, F11): `STAR_PREFER_ZONE` pinned in the settings
      fixture, the mirror doubles accept `persist` and the migration test
      asserts the six calls, the lost-update test holds worker 1 between its
      read and its write and checks worker 2 cannot read until it commits,
      and the arming fixture stubs `saved_auto_raw`.
    - Docs (CR F14, F15): the plan and the changelog limit "a file cannot
      arm" to raw `prestige.rule` edits and say the Auto-Prestige click is
      the arming, with no separate prompt.
    - Test isolation found while verifying this round: the strategy API tests
      left the policy-switch mirror in the checkout (`temp/workflow_auto.json`
      and `state.workflows`), so `tests/test_strategy_api` followed by
      `tests/test_autoplay` read `auto_prestige: true` from the phase 1 record
      and six tests failed. The fixture now points `s.TEMP_DIR` at the test
      root and gives `state.workflows` a fresh dict.
  - Follow-up 6 (2026-12-12, the base moved to `df09028` with the owner's
    `delve_stars` floor mode): the base added the mode to
    `floors.FLOOR_PRIORITY_MODES` and to the phase 1 adapter's list, but the
    stored field still offered the old seven, so an unknown mode read as
    `contracts` and the live `FLOOR_PRIORITY delve_stars` would have become
    contracts on deploy. `config/strategies.FLOOR_MODE_CHOICES` now holds the
    one list (with the `setting` sentinel), `features/policy/strategy` derives
    its own from it, and a test compares both with
    `floors.FLOOR_PRIORITY_MODES` and the registry's retired choices, so the
    next mode cannot drift. Tests: the migration with
    `FLOOR_PRIORITY=delve_stars` and the live-shaped settings gives deep,
    never and that mode with `current() == legacy_snapshot()`; a stored
    `floor_mode: delve_stars` override round-trips through the card; the
    choice lists agree. Docs: PROJECT_CONTEXT (floor modes), DEVELOPMENT_NOTES
    (adding a mode).
  - `tools/dashboard_preview.py` points the store and `TEMP_DIR` at its
    scratch directory, so preview edits never write the checkout.
- Commit: see the branch `arch/p2-strategy-source` (schema and store,
  migration, `current()`, policy switches, dashboard, tests, docs).
- Verified: `tests/test_strategy_store.py` (new: store actions, preset
  switches, reset, validation, hand-edited files, policy switches, the
  fixture migration with a parity check against the phase 1 record, a
  corrupt file, the full settings replace keeping the store), prestige
  safety cases 10-12, `test_strategy_adapter`,
  `test_prestige_safety`, `test_registry`, `test_settings_patch_api`,
  `test_floor_priority_api`, `test_econ`, `test_workflow_engine`,
  `test_workflow_safety`, `test_triggers`, `test_config_safety`,
  `test_replay`, `test_arbiter`, plus the full suite on triton (count in
  the PR). Dashboard preview at 390x844: zero horizontal overflow, the
  changed mark, reset and preset selector render (screenshots kept outside
  the repo, `/home/ctaylor/.jcode/scratch/shots/home-390.png` and
  `strategy-changed-390.png`); the API's field save, 409 confirmation and
  reset were exercised in the preview only.
- Review follow-up 2 verified on triton with `OBELISK_NO_DEVICE=1`:
  `test_strategy_store` 24, `test_strategy_adapter` + `test_prestige_safety`
  (cases 13-16 new), `test_settings_patch_api` 36 with the store,
  `test_floor_priority_api` (new stale-409 case), the affected suites, the
  workflow suites via discover (52), `node --test tests/*.cjs` 67 pass
  (8 in `test_dashboard_strategy.cjs`), and the full suite `Ran 1321 tests`,
  `OK` at `4f984f2`. After merging fork base `36fab73` (which includes
  `2f9ce42`, `5e5218c` and `/api/state` pause reporting) the full suite is
  `Ran 1334 tests`, `OK`. Not re-checked live: nothing was run against a
  device or the live dashboard; the dashboard flow is tested through the VM
  harness, not in a browser.
- Review follow-up 3 verified on triton with `OBELISK_NO_DEVICE=1`:
  `test_strategy_store` 25, `test_strategy_api` 5 (new), `test_settings_patch_api`
  18, `test_floor_priority_api`, the strategy adapter and prestige safety
  suites, the workflow suites via discover (52), `test_autoplay` 150,
  `node --test tests/*.cjs` 69 pass (10 in `test_dashboard_strategy.cjs`), and
  the full suite `Ran 1345 tests`, `OK` at `d80badb`. Not checked live.
- CI (Windows, Python 3.10 / 3.13 / 3.14) green at `a725610` (1345 tests
  per version). Earlier green at `559e174` (where the 3.13 job failed once
  on the known `test_secret_key` concurrent-starts flake and passed on the
  rerun; `web/secret_key.py` is not touched here) and at `8eed20c` on
  `arch/p2-strategy-source` (1310 tests per version, after the Freebies
  scroll-strip base merge `a3c7fb2` and the two Buy All labels). The first run on the branch had one error on 3.10 only, the
  known `test_secret_key` concurrent starts flake (a read still denied after
  the loader's retries; `web/secret_key.py` is not touched by this change);
  the re-run of that job passed.
- Still unverified: live behaviour (nothing was run against a device), the
  real migration on saturn's `user_settings.json` /
  `temp/workflow_auto.json`, and the Workflows card's Auto button for a
  policy workflow in the running bot (unit-tested through `toggle_wf`'s
  branch only). The coordinator should check the startup
  `[STRATEGY] migration:` / `[STRATEGY] deep: prestige never` lines and
  that `temp/workflow_auto.json` kept the old switches mirrored.

### Freebies: scrolls only in the left margin (a scroll opened a real-money purchase)

- Incident 23:20: Freebies did not find the Freebie Pack row (the Store
  reopened at the paid bundles) and scrolled 6x fast + 4x slow at x=740, the
  price-button column of the 40.99 bundles. A Google Play purchase flow opened
  and failed ("Error. Something went wrong on our end."); the billing dialog
  hid the game, so every feature skipped "game not running" for 35 min.
  Found by the transmute-hold session; the automator dismissed "Got it",
  closed the Store and the Offline Gains window at 23:55 (bot paused), and
  switched Freebies off at runtime. Owner to check the Google Play order
  history (no charge expected: the flow errored).
- Fix: every Freebies scroll (to the top and the slow search) uses the left
  margin strip x 5-25 (`freebies.SCROLL_STRIP_X`, not a setting). Tested live
  23:58 with the bot paused: a swipe at x=15 scrolls the Store (paid bundles
  -> Freebie Pack row) and touches no button.
- Verified: new test_freebies case (every scroll area inside x 0-30);
  test_freebies, test_action_results, test_gem_statistics, test_ui_nav,
  test_tapper, test_config_safety pass.
- Open: the failed cycle left the Store open ("close button NOT found"); a
  foreign window (billing) is still only seen as "game not running".

### Transmute hold experiment (`TRANSMUTE_HOLD`)

- Owner: fire the Transmuter in slow fire mode while Bomb of Plenty runs on
  auto-fire; try a long hold, timed taps, and Fire tap + mine hold cycles.
- New `features/transmute_hold.py` worker (off by default; live setting with
  five tuning keys), `core.tapper.hold_until` and waiter counting on the input
  gate. See DEVELOPMENT_NOTES.md "Transmute hold".
- With the setting on, the bomb policy puts Plenty on auto-fire wherever it
  would pick either resource bomb and both are stocked (owner), so the hold
  has Plenty to run beside; Grainbow hunting and guessed floors excepted.
- Verified: tests/test_transmute_hold.py (gates, variants, setup safety, policy pick,
  frame reads on two live frames, hold_until lift on stop / max / queued
  input); tests/test_tapper.py. Not yet run against the live game.

### Resource panel reader and income log

- Problem: no way to compare resource strategies (transmute hold variants,
  plain auto-fire) by what they actually collect; the top-right
  collected-resources panel was not read.
- Change: `features/resource_panel.py` reads the panel (`read_panel(img)`:
  boxes by their fill colour, glyph templates `images/digits/panel/`, icon
  library `images/resource_panel/` with 33 labelled ores, bars, veins and
  zodiac stars, kind inferred from the row order otherwise; fading rows are
  not read). Watcher `resource_panel` on the star stream frames (registered
  with the Stars worker's watchers; read only, no lock, no taps) appends the
  rows to `temp/resource_panel.csv` (rotated at 5 MB, 3 kept) with floor,
  auto-fire slot bomb and `features.transmute_hold.status()` (or `n/a`), and
  learns unknown icons into `temp/resource_panel_icons/`. Registry section
  "Resource panel": `RESOURCE_PANEL_LOG` on/off (default on) and
  `RESOURCE_PANEL_INTERVAL_S` (1 s), both live. `tools/resource_rates.py`
  reports rise/net/shown rates and bursts per icon, by strategy, floor,
  auto-fire bomb or time window, and `--ready ICON=AMOUNT` estimates when a
  stock gets there. Panel semantics ("+X" for the first ~5 s of a row, then
  "/m" as an average since the row appeared) in AUTOPLAY.md, "Resource
  panel".
- Verified: `tests/test_resource_panel.py` (27 tests: six real panel bands,
  parsers, watcher CSV/rate limit/switch/rotation/icon learning/strategy
  fallback, registry, schema + live patch, the tool); the registry, settings
  patch, star catcher, star stream, watchers, buff zone and config safety
  tests pass. Offline on 1,912 saved and 1,677 live frames (accuracy in
  AUTOPLAY.md); the dashboard preview shows the section with both fields
  live. Not verified: the watcher inside the running bot (no restart was
  done), icon kinds for floors not in the samples.

### Phase 1 of the redesign: the strategy adapter

- Problem: "which mode are we in?" was answered by scattered helpers
  (`prestige_runs`, `pets_mode`, `happybot_mode`, `deep_run`,
  `chain_kept_running`, `floor_priority`, `mode_prestige_level`) and by
  direct `state.workflows` reads, so the same mode question had several
  sources and the arbiter decided from the raw toggle beliefs.
- Change (plan phase 1, behaviour: none):
  - New `features/policy/strategy.py`: frozen `Strategy` / `Prestige` /
    `Bombs` / `Exp` / `Chain` / `Buy` records and `current()`, which builds
    the record from `config.settings` and `state.workflows` on every call
    (no cache; live keys apply). It fails closed to a never-prestige record
    on any error; missing toggles read as off (`enabled is True`), matching
    phase 0's "missing means never". Fields: `name`, `prestige.rule`,
    `at_level`, `latest_level`, `source`, `mode_level`, `floor_mode`,
    `activities` (`target_farm`, `rainbow`, `delve`), `bombs.exp.rule`,
    `floor_estimate_ok`, `first`, `chain.always_running`, and the `buy`
    fields (`upgrades`, `buy_all_unlimited`, `craft_buy_before_prestige`,
    `buy_all_passes`, `contracts`, `sell_surplus`, `before_prestige`).
  - `prestige.mode_level` is the one field added beyond the plan table: it
    is the floor mode's own level (`mode_prestige_level`), which the
    `prestige_level` watcher needs, so a real `PRESTIGE_TARGET_LEVEL` in the
    prestige preset does not make the watcher fire earlier.
  - The old helpers in `features/floors.py` are now one-line delegates to
    the strategy. They stay because existing tests import and patch them and
    this phase may not edit tests; production reads live in the adapter.
    `deep_run()` stays in `floors.py` as planned and reads
    `prestige.rule == "never"` plus the run's World 1 flag.
  - Call sites now read the field that matches their meaning: `econ`
    (`buy_all_unlimited`), `workflows` (`prestige.at_level` /
    `latest_level` / `source`, `buy.craft_buy_before_prestige`,
    `bombs.exp.rule`), `detect_level` (`mode_level`), `targets`
    (`target_farm` activity), `floors` (prestige rule, `exp.first`,
    `exp.rule`, `chain.always_running`, activities), `web/config_api`
    (`floor_mode`). The two `prestige_runs()` calls in `star_park_bomb`
    remain because `test_econ`/`test_autoplay` patch that delegate; they
    still resolve through the strategy.
  - `features/beliefs.snapshot()` adds a `strategy` belief (the record as a
    dict) and `arbiter.decide` reads it instead of the `wf.*` beliefs and
    the cfg chain flag; the `wf.*` beliefs stay for the dashboard. Journal
    records carry a top-level `strategy` field. `bot.log` gets
    `[STRATEGY] <name>: prestige <rule> (<source>)` at start and whenever
    the derived record changes.
  - `features/prestige_gate.prestige_allowed()` now allows a prestige only
    while `strategy.current().prestige.rule` is `level` or `xp`; any
    exception is a refusal, so the phase 0 fail-closed cases still hold.
  - Review follow-up (2026-12-11): a prestige level setting that is present
    but cannot be parsed (`PRESTIGE_TARGET_LEVEL`, `PRESTIGE_MAX_LEVEL`,
    `HAPPYBOT_PRESTIGE_LEVEL`, `PETS_PRESTIGE_LEVEL`) gives the rule
    `never` with source `invalid <KEY>` instead of silently using 0, while
    the rest of the record keeps today's values. A valid 0 still means
    `xp` and a positive value `level`. `auto_prestige.enabled` must be
    exactly `True`: `{"enabled": 1}` reads as off (new parity test).
    `CONTRACT_PLAN` is read exactly as the old code read it (no
    lowercasing). The gate and the arbiter accept only the rules `level`
    and `xp`, so an unexpected rule string never prestiges.
  - Tests: `tests/test_strategy_adapter.py` (parity grid over
    FLOOR_PRIORITY x auto_prestige x contracts_delve x grainbow_fire x
    target_upgrade x CRAFT_BUY_UPGRADES against private copies of the old
    helpers, record shape, journal field, plus the review cases) and
    prestige safety cases 8-9 with
    `tests/data/strategy/live_2026-12-11.json`.
- Commit: `ebb4018` (adapter, call sites and tests), then the documentation
  and tidy commits on the branch.
- Verified: named files pass with `OBELISK_NO_DEVICE=1` on triton; after
  merging fork base `28f578c` (which includes `6154fc9`, the screen-cache
  guard fix) the full suite is `Ran 1280 tests`, `OK`. GitHub Actions
  `tests` passed on 3.10, 3.13 and 3.14 at `c838d3a` (later commits are
  docs-only).
- Still unverified: live behaviour. Nothing was run against a device; the
  coordinator checks the `[STRATEGY]` line reads `deep: prestige never` and
  the journal's `strategy` field after the deploy, then compares the
  journal for one day.

### Phase 0 of the redesign: prestige safety, journal inputs, setting logs

- Problem: with `auto_prestige` off, the `prestige_level` watcher, a
  `queue_run` trigger or the dashboard "Run now" could still run the
  `prestige` workflow (inv. 5.7); the decisions journal lacked the inputs the
  stage 3 replay needs; live setting changes reached only the dashboard
  (inv. 5.16).
- Change (plan phase 0, behaviour: bug fix only):
  - `core/adb_helper.adb()` raises `RuntimeError("OBELISK_NO_DEVICE is set")`
    when `OBELISK_NO_DEVICE=1`, before a subprocess starts;
    `tools/run_tests.sh` exports the variable.
  - New `features/prestige_gate.prestige_allowed()` (fail closed): allowed
    only while the `auto_prestige` runtime entry exists and its `enabled` is
    exactly `True`. Checked at the start of `_run_workflow` and
    `_step_call_workflow` for the `prestige` slug (manual "Run now" included),
    before either prestige tap in `_step_click_template`, in
    `queue_run("auto_prestige")` and in
    `detect_level.prestige_level_detect`. A refusal logs
    `[PRESTIGE] refused: <why>` (or
    `[WORKFLOWS] 'auto_prestige' trigger by <source> refused: <why>` for the
    trigger) and nothing is tapped.
  - A missing `auto_prestige` entry now reads as off (never prestiges) in
    `floors.deep_run()` and `features/beliefs.workflow_beliefs`, as it
    already did in `floors.prestige_runs()`. The live bot always has the
    entry (`temp/workflow_auto.json`), so its behaviour does not change.
  - `arbiter._finish` journals `actuated`, `forced`, `exp_gain_level`,
    `exp_gate_open`, `world2`, `deepest_floor`, `parked_floor`,
    `parked_is_climb_floor` and `settings` (`PRESTIGE_TRANSMUTER`,
    `FLOOR_PRIORITY`, `STAR_CHASE_FROM_FLOOR`), read from memory the code
    already keeps; `tools/arbiter_journal.py` prints them and its `--ready`
    check counts the records that carry them.
  - The settings patch API logs
    `[SETTINGS] <key>: <old> -> <new> (dashboard)` and the workflow Auto
    toggle logs `[WORKFLOWS] '<slug>' Auto <on|off> (dashboard)` in
    `bot.log`.
- Review follow-up (`4a6332c`): a `call_workflow` or `trigger_workflow`
  step aimed at `prestige` (`auto_prestige` for the trigger) is refused by
  the gate too, with tests that fail if the gate is removed, and a missing
  `wf.auto_prestige` belief reads as off in the arbiter.
- Commits: `d19289b`, `80ae1cb`, `3e5af0c`, `094c764`, `61b3a3a`, `705cb69`,
  plus the gate follow-ups `f8f64ce`, `1b835de`, `4a6332c`.
- Verified: `tests/test_prestige_safety.py` cases 1 to 7 plus a fail-closed
  gate case; `test_workflow_engine`, `test_workflow_safety`, `test_triggers`,
  `test_watchers`, `test_arbiter`, `test_arbiter_cutover`, `test_autoplay`,
  `test_settings_patch_api`, `test_prestige_hold` and `test_verified_taps`
  pass with `OBELISK_NO_DEVICE=1` on triton. Two existing tests were updated
  because they encoded the old default/behaviour:
  `test_autoplay.test_prestige_level_watcher_hits_at_the_mode_level` now
  enables `auto_prestige` (a hit is gated), and `test_arbiter_cutover.STALE`
  now names its prestige run explicitly (a missing entry is a deep run).
  Neither test was weakened.
- Still unverified: live behaviour. No device was touched; the coordinator
  watches `[PRESTIGE]`, the `prestige` workflow and the new journal fields
  after the deploy.

### Bomb-Rotation: Infinity back in (above BOMB_EXCESS)

- Owner ~21:30: "Add infinity bomb back to the bomb fire all rotation."
  `bomb_rotation_fire`: Infinity's Fire All now runs when its count is above
  BOMB_EXCESS (`bomb_count_gt` value "excess", as Chain since 12-06), no
  longer only with BOMB_EXCESS_CLEAR on. Fire All spends every charge.
- Verified: definitions load; test_config_safety, test_workflow_engine,
  test_registry, test_autoplay, test_drone_pause pass. Live: next rotation run.

### Local settings: DEEP_HOLD_FLOOR 65, MINE_HOLDS off (21:05)

- DEEP_HOLD_FLOOR 0 -> 65 (owner: triple contract upgrade resources); live at
  21:05:16 "holding floor 65 (DEEP_HOLD_FLOOR) (was on 72)", Transmuter on.
- MINE_HOLDS on -> off. Owner finding: bombs / drones take ~1.25x as long as
  clicks to clear a floor, and clicks land first, so they take the bomb
  effects away. The Grainbow run's centre holds stay (after its bombs). Turn
  back on for happy-bot farming, to rush the early floors.

### DEEP_HOLD_FLOOR: hold floor 65 in the deep run; Jungle target off

- Owner ~21:00: "we have delved to the end of W2. Now we need to target getting
  the resources for the 20 levels of triple contract upgrade. That means floor
  65. Except with veinmorpher bombs which need to target something within
  range (currently they are running on veinmorpher on 65)." Answers: floor 65
  before the Jungle target; a plain floor hold (the owner buys the levels).
- New setting DEEP_HOLD_FLOOR (Floors, live, 0 = off; local 65): in runs
  without prestige `manage_star_floor` holds that floor (`_hold_floor`, floor
  Auto and Deep Delve stay off: the hold is a floor hold). A star buff park and
  the "veinmorph" star follow (Veinmorpher in excess, Stone star floors) leave
  it and come back. `star_park_bomb` leaves the hold floor alone, so the
  Veinmorpher does not fire there (the deep order already excludes it past
  STAR_MAX_FLOOR); the resource bombs in excess fire.
- Jungle target step `_disabled` (turn back on after the contract levels).
  `targets.restore_after_restart` no longer restores an armed target whose step
  is disabled or done (it would have held floor 62 after the restart).
- Verified: new StarFloorModeTest and TargetPageTest cases; test_autoplay,
  test_targets, test_registry, test_settings_patch_api, test_veinmorph,
  test_econ, test_arbiter, test_arbiter_cutover, test_config_safety,
  test_workflow_engine pass.

### Mine holds: one hold instead of two

- Owner ~20:30: "Pickup radius appears to be sufficient to clear all with a
  single hold." `mine_holds.HOLDS` = ((430, 810),): one hold between the
  old two (420,590 / 440,1025), its disc (centred ~140 px above the finger)
  on the middle of the visible rock lattice. Halves the input per round, so
  other features wait less for a free moment. The Grainbow run's centre
  holds (`floors.GRAINBOW_HOLDS`) use the same single point.
- Verified: test_mine_holds pass (two-point cases keep their own HOLDS).
  Live: not measured by the bot (the owner's observation); watch that the
  top row and the row under the bomb panel still clear.

### Targets: Unlock Jungle Zone Veins (armed) and Platinize Statue 1 (disabled)

- Owner ~19:40: "We now have platinizing of statues available, so add that to
  targets. Also add the Jungle veins unlock." Pages captured 19:45 with the
  bot paused (fixtures tests/data/targets/research_jungle_veins_unmet.png,
  statues_platinize_1_unmet.png).
- Jungle: Research row 1, same layout as the earlier unlocks; new label
  template research_jungle_veins_tpl; Valley veins 79275/385e3, Macawrock +
  Cocore 2.85e9 each (icons; names by the unlock pattern, INFERRED). Owner:
  "Jungle first" - it arms now (bars on 61-63, then the Valley veins on 60),
  ahead of the Stone star chasing.
- Platinize: new page `construct_platinize` (the Statues tab once every gild
  is done): six cost boxes anchored on the gem icon, order veins, Tin,
  Copper, Mithril, Adamant, gems; Buy "Platinize Statue" (708,665). The step
  "Platinize Statue 1 (Stone)" is `_disabled` (owner: "Add it disabled":
  armed, it would hold Stone floors for hours; bars 6-18e12). Validation
  and the dashboard workflow editor accept the page.
- Verified: new TargetPageTest cases (both rows read, all costs short, Buy
  position), test_targets, test_config_safety, test_workflow_engine,
  test_registry, test_autoplay, node 59 pass. Live: see the [TARGET] log.

### Star chasing on Stone (zones Stone, Magma, Jungle, Volcano)

- Owner ~19:40: "Set star chasing (veinmorph using) target to stone" (Stone
  veins: Platinize 1 needs 100k). `ore_map.VEIN_ZONES` gains stone 1-8,
  magma 9-18 (wiki Floors, matches the 12-03 zone-art sweep), jungle 61-66,
  volcano 67-72; STAR_PREFER_ZONE accepts them. Side effect: a target short
  of Stone / Magma veins now farms that zone's last floor (was: no farm).
- Local setting: STAR_PREFER_ZONE deepest -> stone (live). Star follow parks
  (floor priority "veinmorph" while the Veinmorpher is in excess) pick from
  floor 1, so the Stone star floor is used; star buff parks still start at
  MIN_SIGN_FLOOR 19 and fall back to the deepest.
- Verified: test_targets, test_registry, test_settings_patch_api,
  test_veinmorph, test_autoplay pass.

### Architecture implementation plan (docs only)

- Owner: accept `docs/ARCHITECTURE_PROPOSAL.md` and plan its build for
  DeepSeek in jcode, in clear phases, with particular care that no testing
  causes an accidental prestige.
- New `docs/ARCHITECTURE_IMPLEMENTATION_PLAN.md`: rules for every phase
  (dev hosts only, never saturn, no ADB, one PR per phase, the coordinator
  merges and deploys), the prestige-safety design (an interlock checked at
  the start of the `prestige` workflow and before both prestige taps,
  `OBELISK_NO_DEVICE` making `adb()` raise in tests, "missing means never"
  for every strategy derivation, shadow before control, 13 safety tests),
  and phases 0-6 mapped to the proposal's stages 0-6 with tasks, tests,
  done-when and deploy checks. Proposal status line set to accepted; its
  "not built" list corrected (c and e were built in `3c148e6`). AGENTS.md
  links the plan.
- Found while planning (not fixed, phase 0): with `FLOOR_PRIORITY` pets or
  happybot and Auto-Prestige **off**, the `prestige_level` watcher still
  queues `auto_prestige` and can prestige (inv. 5.7; `queue_run` does not
  check `enabled`). The live setting (veinmorph) is not affected. Also
  `floors.prestige_runs()` reads a missing `auto_prestige` entry as off
  while `deep_run()` and `beliefs.py` read it as on.
- Verified: every symbol and call site named in the plan checked with `rg`
  at `e00d543`; live settings read-only on saturn (auto_prestige off,
  FLOOR_PRIORITY veinmorph). Open: the owner question in the plan's
  section 10 (refuse "Run now" on Prestige while Auto-Prestige is off).

### Local setting: BUY_ALL_PASSES 2 -> 0 (19:35)

- Owner: Craft + Buy should use plain Buy All in this deep run, not the
  prestige-run pass limit (2 passes, then pickaxe and Exp Gain only).
  `config/user_settings.json` floors.BUY_ALL_PASSES 0 (no limit), applied
  live through the patch API; backup in ~/scratch/obs. Set it back (2) for
  prestige runs.

### Contract hold keeps the resource bomb over the Veinmorpher; lootbug bank not blocked by gem targets

- Owner decisions ~19:20 on the architecture review (revision 3, section 10):
  - (c) "Yes. (Veinseeker excess should pre-empt the next contract hold
    itself, not play inside it.)" `bp.contract_hold` no longer keeps a
    Veinmorpher choice during a Deep Delve hold, and keeps a named Plenty /
    Transmuter choice; during the hold the deep-run order (`deep_pick`, arbiter
    and legacy path) ranks only the resource bombs. The pre-emption itself is
    floor priority "veinmorph" (owner: that is the "vein spend" step): star
    floors while the Veinmorpher is in excess, which also stops Deep Delve.
    Plain "contracts" mode has no such step; not changed.
  - (e) "definitely": `lootbug._detect` loots the bank also while a gem-cost
    target is armed (`target_saves_gems` no longer blocks it).
- Not built yet (owner-confirmed): a (resource bombs while holding the climb
  floor in prestige runs, Veinmorpher first), b (Exp only from its start
  floor after the Exp Gain gate), d (contracts_buy floor jump only while
  delving), the Chain default, the Midas / Veinseeker suit rows.
- Verified: ContractHoldTest updated (Veinmorpher in a hold -> resource bomb;
  no hold -> Veinmorpher), LootbugMenuTest updated; test_veinmorph, test_econ,
  test_arbiter, test_arbiter_cutover, test_autoplay, test_targets,
  test_challenges, test_mine_holds, test_buff_zone, test_watch_display pass.

### Architecture proposal, revision 3: shape accepted, all questions answered (docs only)

- Owner ~19:20: "Shape fine." Both reading assumptions confirmed ("veins" =
  the Veinseeker suit; "BoP in use" = Plenty on auto-fire or a Plenty
  pulse). Vein spending in the prestige presets "sounds right as long as
  that premise holds" (the hold floor has veins).
- Owner answers to the behaviour questions: (a) resource bombs on while
  holding the climb floor, "vein preferred"; (b) Exp only from its start
  floor; (c) the resource bomb keeps a contract floor, and an excess
  "should pre-empt the next contract hold itself, not play inside it" (the
  owner wrote "Veinseeker excess"; read as the Veinmorpher bomb); (d) the
  `contracts_buy` floor jump only through delving; (e) the lootbug bank is
  "definitely" not skipped while a gem-cost target is armed.
- Doc: section 10 is now one table of decisions with nothing open;
  `vein_spend` is on in every preset and claims only when the Veinmorpher
  cannot be spent where the miner is; `delve` makes no claim while the
  Veinmorpher is in excess; the contract-floor bomb row has no Veinmorpher
  entry. AGENTS.md says the shape is accepted.
- The document's section 10 lists what the running bot does: (g) and (h)
  are built (`24e4ac2`); a, b, c, d, e, the Chain rule, `vein_spend` and the
  suit rows are not.
- Verified: read-through only (docs).

### Deep runs: star floors burn excess first; the 3x XP buff spares a Veinmorpher in excess

- Owner decisions on the architecture review (~19:10, questions g and h,
  docs/ARCHITECTURE_PROPOSAL.md revision 2):
  - (h) "Confirm": on a deep-run star floor (`auto_prestige` off) the deep
    order holds. `floors.star_park_bomb` now runs `bp.deep_pick` there: the
    most valuable stock in excess (Veinmorpher, Transmuter, Plenty, Exp),
    else the most valuable available one (the Veinmorpher first). Before:
    the Veinmorpher whenever it had charges, so a Transmuter / Plenty in
    excess went unspent for the whole park. Prestige runs keep the 12-09
    rule. The owner's pairing ("Veinmorpher in excess does need to be able to
    move to a relevant floor and spend") holds where the miner is on a floor
    up to STAR_MAX_FLOOR (deep_pick fires it first there, and "veinmorph"
    floor priority follows the star floors while it is in excess); past it
    the planned `vein_spend` activity is not built.
  - (g) "Confirm lift": `bp.exp_buff_fire` outside prestige runs no longer
    replaces a Veinmorpher in excess (`vein_count`, BOMB_EXCESS with the
    usual hysteresis). It still lifts Exp over the Transmuter and Plenty, in
    excess or not. Arbiter and legacy path both pass the count.
- Verified: new cases in test_veinmorph (ExpBuffTest) and test_econ
  (deep-run star floor); test_veinmorph, test_econ, test_arbiter,
  test_arbiter_cutover, test_autoplay, test_targets, test_watch_display,
  test_buff_zone pass. Live: not yet seen.

### Architecture proposal, revision 2 (docs only)

- [ARCHITECTURE_PROPOSAL.md](ARCHITECTURE_PROPOSAL.md) revised after a
  review with the automator session and the owner's answers.
- Owner decisions (~19:10), recorded in its section 10:
  - 3x Experience buff in a run that never prestiges: Exp takes the slot,
    except over a Veinmorpher in excess.
  - Star floors in deep runs: bombs in excess first (the deep order), not
    the Veinmorpher whenever it has charges. In return "Veinmorpher in
    excess does need to be able to move to a relevant floor and spend".
  - Chain "can be flexible": little downside to leaving it on, since
    auto-fire always fires before Chain (the owner's report from the game's
    Discord, not verified in game); it was paused only to avoid wasting
    auto-fire bomb effects; it must run on crit-requirement floors.
  - Drones need rows with conditions, for example Midas only while the Bomb
    of Plenty is in use, otherwise Veinseeker.
- Doc changes: decision sections for Chain, drones and suits, and mine
  holds; a `vein_spend` activity; the star-floor row falls through to the
  value rows and `off` is an explicit entry; a fourth stock level
  `unknown`; `BOMB_EXCESS_RANGE` split into a start threshold and a band;
  the strategy owns the policy workflow switches; stage 0 and stage 3
  rewritten around what the journal must hold; code references at
  `f11ca57`.
- Not built: the two bomb answers also describe a change to the running bot
  (`bomb_policy.exp_buff_fire`, `floors.star_park_bomb`); no runtime code
  was changed here.
- Verified: read against the code at `f11ca57`; the live observation in its
  section 2 comes from saturn `temp/decisions.jsonl` 18:54-19:00 and the
  automator's `bot.log` check. No tests run (docs only).

### Star follow park ends when the floor priority stops following (inventory 5.6)

- Problem: with `FLOOR_PRIORITY` "veinmorph", the follow park (star mode
  "always" while the Veinmorpher is in excess) stayed after the Veinmorpher
  fell below the excess band and the mode flipped to contracts ("buff_only").
  `release_buff_park` leaves a final follow (`_parked_final`) alone, so the
  star step logged "buff ended" every 30 s and the miner sat on floor 59 from
  18:52 (flip at 18:54:59) while the Transmuter (~2500) and Plenty (~2250)
  stocks rose above the waste threshold. The Veinmorpher had the slot through
  `star_park_bomb`. Same stall as 17:07-17:21.
- Change: `manage_star_floor` in a non-following mode turns a leftover final
  follow into a plain buff park: kept while the star buff runs, left at once
  (floor Auto guard woken) without it.
- Verified: two new `StarFloorModeTest` cases; test_autoplay (150),
  test_veinmorph, test_targets, test_watch_display, test_arbiter,
  test_arbiter_cutover pass. Live: deployed while parked on 59; see the next
  log check.

### Architecture proposal (docs only)

- Owner: design a high-level architecture for the configuration and the
  operation of the bot, with the right abstractions and names, as a base for
  more features and goals; existing structure is not to be anchored on.
- New [ARCHITECTURE_PROPOSAL.md](ARCHITECTURE_PROPOSAL.md), built on
  [DECISION_INVENTORY.md](DECISION_INVENTORY.md): an explicit Strategy
  (prestige rule, activities, bomb order, buy plan; presets with per-preset
  overrides), one Activity at a time that owns the miner, one ordered table
  per decision with the guards last, stock levels in place of raw counts,
  settings in five tiers (Game, Account, Strategy, Tuning, System), a
  seven-stage migration and six behaviour questions for the owner.
- Nothing is built and no behaviour changes. AGENTS.md links the document.
- Verified: the code references were read at `82f9d31` (the two inventory
  bugs 5.6 and 5.7 are still present there). No tests run (docs only).

### 3x Experience buff: Exp Bomb on auto-fire; prestige holds for buffs and the XP bar

- Owner ~18:10: "Do both. Holding back a prestige can also apply to the star
  chasing buffs." Later: "Also hold back a prestige if the exp bar is more
  than half way to the next level."
- Detection: `floors.exp_buff(gray)` (template `exp_3x_buff_tpl.png`,
  threshold 0.75, ROI (0, 500, 200, 1000)); `floors.note_buffs` keeps
  `state.exp_buff_seen_ts`, `state.star_buff_seen_ts` and
  `state.buff_frame_ts`; a buff seen within 10 s counts as on. Fed by the new
  fast watcher `exp_buff` (features/buff_zone.py; it also queues the floor
  manager on the rising edge, logs start / end with its length, metric
  `buffzone_exp_seconds`) and by `manage_autofire`'s own frame.
- Auto-fire: `bomb_policy.exp_buff_fire` (setting `EXP_BUFF_AUTOFIRE`, Floors,
  live, default on): while the buff is on, the Exp Bomb whenever it has
  charges (buffered: from BOMB_EXCESS_RANGE, down to 0), over the tiers, the
  deep-run value order, the Veinmorpher rules, the Exp Gain hold, the
  star-park bomb and the contract hold. Exceptions: a target farming its
  floor, Grainbow hunting (also "unknown"), and outside prestige runs a floor
  at or past BOMB_DESTRUCT_FLOOR (or an unread floor) unless Exp is in
  excess. Judgement: in prestige runs XP is the run's goal and `wanted`
  already lets Exp fire past the destruct floor (exp_first), so it fires there
  too; deep runs rank Exp last and fire destructive bombs only with nothing in
  excess (owner rule), so those keep their choice. Applied in `arbiter.decide`
  (belief `exp_buff`, a "because" line) after the guessed-floor rule, and as
  the last override in `manage_autofire` (only `force`, the prestige's
  Transmuter, comes after).
- Prestige hold: `features/prestige_hold.py`, asked by `prestige_check` once
  due. Holds while the 3x Experience buff or a star buff (`floors.star_buff`:
  telescope 2x, 3x Super Star) shows, or while the XP bar is past
  `PRESTIGE_HOLD_XP_FRACTION` (Floors, live, 0.5, 0 = off) of the level
  (latest HUD XP reading <= 150 s old; HUD XP is cumulative, so the fraction
  is `(xp - need/1.2) / (need - need/1.2)`: "2.55e15/2.90e15" is ~28 %, not
  88 %). Buffs from the latest star stream frame if < 10 s old, else one
  fresh screenshot (a failed capture = unknown, no old image). Capped at
  `PRESTIGE_HOLD_MAX_MIN` (Floors, live, 8, 0 = no holds) minutes per run in
  total, then it prestiges anyway; the clock restarts with each run
  (`run_tracker.run_start_ts`, `mark_prestige`, `reset_features`). Never held
  at PRESTIGE_MAX_LEVEL. Logs `[PRESTIGE] prestige held: ...` once per hold,
  `hold over after N min`, `hold cap reached`.
- Also: tests/test_watch_display.py stub floors gains `happybot_mode` (failed
  since the happybot commit).
- Verified: new tests/test_prestige_hold.py (XP rule above / below / unknown /
  stale, cap, per-run reset, frame source, step wiring), test_buff_zone
  (detector on both fixtures and six non-buff frames, watcher edge and
  wiring), test_veinmorph ExpBuffTest (pure rule and arbiter cases);
  test_arbiter, test_arbiter_cutover, test_autoplay, test_econ, test_registry,
  test_settings_patch_api, test_config_safety, test_star_stream,
  test_watchers, test_watch_display, test_targets, test_bomb_chain,
  test_star_catcher, test_detect_floor, test_workflow_*. test_floor_auto has 7
  errors unrelated to this change (its stub `time` module lacks `time()`).
- Unverified: nothing seen live yet (not deployed by this commit); detection
  under a dimming menu; the hold's effect on PP/hour.

### Decision inventory (docs only)

- Owner: the system works "mostly by emergence"; before the redesign, write
  up the intent and implementation of what exists. New
  [DECISION_INVENTORY.md](DECISION_INVENTORY.md): every decision point with
  its code, inputs and rule order (the auto-fire chain row by row, the
  arbiter and the legacy overrides after it), every mode-like switch and
  where code branches on it, the workflows and the toggle sets the owner
  uses as "conceptual modes" (inferred), the owner intents with their status,
  smells and candidate seams. Linked from AGENTS.md.
- Findings that need decisions (no behaviour changed):
  - `FLOOR_PRIORITY` veinmorph does not leave the star floor when it flips
    to contracts: `release_buff_park` returns early while `_parked_final` is
    set (log 17:07-17:21: floor Auto blocked on star floor 46 for ~14 min,
    cleared by a restart);
  - the `prestige_level` watcher queues `auto_prestige`, and triggered runs
    ignore the Auto toggle, so pets / happybot can prestige with
    auto_prestige off (code reading; not seen live);
  - the arbiter journal records legacy's pre-override choice, not the bomb
    actuated after the post-arbiter overrides;
  - `contracts_buy`'s floor jump is not gated by `FLOOR_PRIORITY`.
- Verified: references checked against the code at 9d1c936; live evidence
  from saturn `bot.log` and `temp/decisions.jsonl` (read-only).

### Snow floors: no more super-star taps on ice flowers (SUPER_RIM sat 140)

- Owner ~18:15: look into star catching on snow levels (moving white flakes,
  pastel yellow). Findings from the 18:04-18:12 climb (floors 57-59) and 80
  saved `temp/catch_debug/superstar_*` sets (12-10 and 12-11):
  - Gold stars are unaffected: the star sprite is a palette colour (body sat
    118 on every floor, snow included); white flakes (low sat) are not in the
    gold mask, and the yellow lightning-bolt decor is static. The bot tapped
    15 gold stars in the 85 s park on floor 57 (18:09-18:10).
  - Super stars were the problem: the snow ground, HSV (108, 66-88, 220-235),
    lies inside the SUPER_STAR body mask (~60 % of the field), falling flakes
    and rock swaps leave moving ground fragments, and respawning ice flowers
    (Icebloom rocks) have violet petal tips that passed the rim test. 56 of
    the 80 sets were such false hits (every snow-floor set; ~30 taps on rocks
    in 7 min), 17 were real super stars on other floors.
- Change: `catcher.SUPER_RIM` sat 120 -> 140. The real rim colour in the hue
  band is (120, 155, 216); the flower violets are (122, 125, 235) and
  (123, 125, 194). Result on the 80 sets: 17/17 real kept, 0/56 false hits.
  Gold star detection (`catcher.STAR`) is unchanged.
- Tests: tests/test_super_star.py with new fixtures `tests/data/catcher/`
  `snow_flower_f57_*`, `snow_flower_f58_*` (fire with the old rim spec, not
  with the new one; no gold target either) and full-colour real super stars
  `superstar_space_*`, `superstar_beach_*`. Passed: test_super_star,
  test_star_stream, test_star_dataset, test_star_holdout, test_star_catcher,
  test_drone_pause, test_mine_holds, test_arbiter_cutover.
- Not verified live yet; no real super star over snow ground has been seen,
  so recall there is untested. A false track could also absorb a real target
  within TRACK_MATCH_PX (`star_stream._track` matches any kind); with the
  false hits gone this no longer matters in practice.

### Elixir 3x Experience buff template (cut from a live frame)

- Owner ~18:07: "grab shot, get exp gain template". The left buff column
  showed the Elixir "XP 3x" buff (1:22 left, third row, floor 58).
- Added `images/workflows/hud/exp_3x_buff_tpl.png` (29x29, im[656:685, 14:43])
  and fixtures `tests/data/hud/exp_3x_buff_floor58.png` (screenshot) and
  `exp_3x_buff_row2.png` (star stream frame 11:06, second row).
- Checked against saved frames: 1.00 on screenshots, >= 0.81 on stream frames
  with the buff (18 minutes with hits today: 11:06-18:08), <= 0.57 on 1,516
  others. tests/test_buff_zone.py Exp3xTemplateTests. Not used by the bot yet.

### Chain bomb from floor 55 down (CHAIN_RUN_FLOOR)

- Owner ~17:55: "Find where chain bomb is set to pause. Make it activate from
  floor 55 down." Chain ran from BOMB_DESTRUCT_FLOOR (60) and was paused above
  it, except while Grainbow hunts: `floors.manage_autofire` (actuates, via
  `drone_pause.fix_toggles`) and `arbiter.decide` (journal only).
- Change: new setting CHAIN_RUN_FLOOR (Floors, live, 0 = BOMB_DESTRUCT_FLOOR
  as before; local 55). `floors.chain_floor()`; the arbiter reads it from the
  config belief. Mega / Infinity still start at BOMB_DESTRUCT_FLOOR.
- Verified: test_arbiter (Chain 55 / 54 / default cases), test_arbiter_cutover,
  test_autoplay, test_drone_pause, test_registry, test_settings_patch_api,
  test_config_safety, test_veinmorph, node 59.

### Deep runs: excess / available / empty categories (replaces the near-cap tier)

- Owner ~17:30: "Waste >>>>" meant waste the ones on the right (Exp before
  Plenty before Transmuter before Veinmorpher), not avoid waste above all;
  the near-cap tier "just moved the same decision one step up, with a smaller
  buffer". BOMB_EXCESS becomes the avoid-waste threshold (local 1500 ->
  2000) and the categories are excess / available / empty.
- Change: `bomb_policy.deep_category` (excess from BOMB_EXCESS, once firing
  down to BOMB_EXCESS - BOMB_EXCESS_RANGE; available from
  BOMB_EXCESS_RANGE, once firing down to 0; else empty) and `deep_pick`: the
  most valuable stock in excess; none in excess: from BOMB_DESTRUCT_FLOOR the
  old rules (Mega / Infinity, mine-holds resource bomb), above it the most
  valuable available stock. Veinmorpher up to STAR_MAX_FLOOR, when merely
  available also from VEINMORPH_MIN_FLOOR. BOMB_WASTE_AT removed again
  (registry golden back to its previous state).
- Verified: test_veinmorph (DeepPickTest rewritten), test_arbiter,
  test_arbiter_cutover, test_autoplay, test_registry, test_settings_patch_api,
  test_econ, test_targets, test_challenges, test_drone_pause, test_mine_holds.

### Deep runs: bomb value order, waste first, destructive bombs last

- Owner ~17:15: "For the purpose of this kind of run vein > transmuter >
  plenty > exp are in descending order of value. Waste >>>>. We also don't
  want to switch to the destructive bombs until all 4 are out of excess."
  Seen 17:11: Plenty 2649 and Transmuter 2621 at the cap (every bomb's highest
  count today was ~2647-2649, so the cap looks like ~2650) while the
  Veinmorpher fired.
- Change: `bomb_policy.deep_pick`, applied while auto_prestige is off (not
  farming, not Grainbow hunting, exact floor), in the arbiter and on the
  legacy path when the arbiter is off. (1) A stock at BOMB_WASTE_AT (new
  setting, Bombs, live, default 2550; down to it minus BOMB_EXCESS_RANGE once
  firing) fires first: the fullest; the applied one stays unless another is
  more than half a range fuller. (2) Else the most valuable in excess:
  Veinmorpher (floors up to STAR_MAX_FLOOR; also where its star preference
  wants it), Transmuter, Plenty, Exp. (3) None in excess: the old rules
  (Mega / Infinity from BOMB_DESTRUCT_FLOOR).
- Mine holds (the background holds) were already on from
  MINE_HOLDS_MIN_FLOOR 55 and do not depend on the bomb choice: no change.
- Verified: test_veinmorph DeepPickTest (+ updated ContractHoldTest),
  test_arbiter (deep-run cases updated: Plenty instead of "early", Exp in
  excess before Mega on floor 60), test_arbiter_cutover, test_autoplay,
  test_econ, test_targets, test_challenges, test_drone_pause, test_registry
  (golden regenerated: only BOMB_WASTE_AT added), test_settings_patch_api,
  test_config_safety, test_mine_holds, node 59.

### Veinmorpher ahead of Exp outside prestige runs

- Owner ~17:05: "Make the exp > vein check specific for the relevant
  prestiging modes. I never want to see veinmorpher bombs wasted. In the case
  of those modes that was facilitated by firing them earlier. Here they need
  priority." Seen: `veinmorph` priority parked on star floor 47 for the
  Veinmorpher's excess (1782) while `exp_after_gain` kept Exp on auto-fire,
  so the excess never fell. The Exp Gain rush workflow (owner disabled it)
  only buys Exp Gain and was not the cause.
- Change: `exp_after_gain` (floors) and `exp_over_vein` (arbiter and legacy)
  apply only while auto_prestige is on. With it off, the Veinmorpher keeps
  the slot wherever it qualifies. `contract_hold` (entry below) no longer
  replaces a Veinmorpher choice; it still puts the resource bomb ahead of Exp.
- Verified: test_veinmorph (ContractHoldTest, VeinPriorityOutsidePrestigeTest),
  test_arbiter, test_arbiter_cutover, test_autoplay, test_econ, test_targets,
  test_challenges, test_drone_pause.

### Deep Delve: the resource bomb keeps the slot on the contract floor

- Problem (owner ~16:50, journal `temp/decisions.jsonl` 16:41-16:49): with
  `FLOOR_PRIORITY` contracts, Deep Delve jumped to contract floors 37 and 31
  every 30-45 s (Plenty 2647, Transmuter ~2300-2380, both past BOMB_EXCESS
  1500), but auto-fire stayed on the Exp Bomb. The policy said "early"; the
  Veinmorpher rule (1646 charges, in excess) replaced it, and
  `exp_after_gain` (Exp Gain 35/24) replaced the Veinmorpher with Exp. Exp
  fell 2623 -> 2113 while Plenty never moved, so Deep Delve could not end.
- Change: `bomb_policy.contract_hold`: during a contract floor hold with Deep
  Delve live, the resource bomb ('early') keeps the slot over the
  Veinmorpher and the Exp Bomb, in the arbiter (journal reason "contract
  floor hold with Deep Delve") and after the legacy overrides in
  `floors.manage_autofire`. Destructive bombs, target farming and star parks
  are unchanged.
- Verified: tests/test_veinmorph.py ContractHoldTest (rule cases and the
  16:42:27 journal scenario), test_arbiter, test_arbiter_cutover,
  test_autoplay, test_econ, test_targets, test_challenges, test_drone_pause.
  Not yet seen live.


### Contract plan setting: deep-farm and fight orders for contracts_buy

- Problem: `contracts_buy` only knew the prestige-run order (Exp Gain,
  Prestige Point Gain and Base Game Speed up first), so a long deep-farm run
  spent its points on prestige rows. Owner 2026-12-11: "Start with
  deep-farm. Grainbow rows should apply for farming irrespective of
  grainbow."
- Change: setting `CONTRACT_PLAN` (Floors, live, Home card "Contract plan"):
  `prestige` (default, the old passes unchanged, now the else branch),
  `deep` (docs/CONTRACTS.md Build 2, D1-D10 as five strict passes, Rainbow
  Floor Multi 3 and 5 and Golden Floor 4 always, then Base Game Speed and
  Rainbow Floor Multi up), `fight` (Respec 2 E3-E6 without the Prestige
  Point Gain and Exp Gain steps, then the deep passes). Conditions
  `contract_plan_deep` / `contract_plan_fight`; each later pass runs only
  when the one before finished. New template
  `contracts/rainbow_floor_multi_tpl.png`, cut from
  `tests/data/contracts/contracts_game_speed_unaffordable.png`. Exact orders
  in CONTRACTS.md "Bot implementation". Respecs stay manual.
- Tests: test_econ `ContractPlanTest` (prestige order unchanged, deep and
  fight orders and gates, condition, pass chaining, setting validation),
  test_autoplay `BuyRowsTest.test_rainbow_floor_multi_label_and_level`.
  Passed: test_econ, test_registry, test_settings_patch_api,
  test_config_safety, test_workflow_engine, test_autoplay, test_stuck_guard,
  test_floor_priority_api, `node --test tests/*.cjs`. test_verified_taps has
  3 failures on the `prestige` workflow that the base commit has too.
- Unverified: no run in game. A bot that runs from
  `config/user_workflows.json` keeps its own `contracts_buy` until that is
  updated to the built-in one.

### 3x Super Star buff template cut (detection live)

- Owner screenshot request ~15:45 showed the 3x Super Star buff (blue stars,
  "3x", 0:49) in the buff column. Cut `images/workflows/hud/super_star_buff_tpl.png`
  (29x29, x 14-43, y 614-643) from it. Scores: 1.00 on six saved stream
  frames with the buff, 0.91 on two more (dark floors), <= 0.58 on 480
  frames without it; distinct from the telescope 2x and the Auto-catch star.
  `star_buff()` now counts either buff, so the super star buff starts a park
  like the telescope (code from 8c99074).
- Fixtures `tests/data/hud/super_star_buff_floor9.png`,
  `super_star_with_telescope_and_autocatch.png`; test_buff_zone
  `SuperStarTemplateTests`. test_buff_zone, test_autoplay, test_star_catcher,
  test_watchers, test_star_stream pass.

### Happybot: Exp during a star-buff park (run review 15:01)

- Run 15:01: 37 level-ups at 100+ in 17.5 min = 2.11 per minute; level 130
  at 7 min, then a 6.7 min star-buff park on floor 29 (below the Exp floor
  30) with the Veinmorpher on: levels crawled to 137 (40 star taps, 28
  parked; Exp stock +197). Owner (14:30): park time is an accepted cost and
  the bomb used during the park matters.
- In happybot, while buff-parked (`buff_parked()`), the Exp gate takes the
  run's deepest floor (`econ.deepest_floor()`), like a guessed floor: Exp
  fires on the park floor once the climb passed the tier floor. test_autoplay
  exp gate test extended; test_autoplay, test_arbiter, test_veinmorph pass.
- Seen, not changed: at 15:10:07 the floor manager closed a Floor Select
  "left open" and the miner was on floor 29 at 15:10:10 without a logged
  move; the floor Auto guard switched Auto back on (15:10:20), the miner
  climbed to 38, and the floor manager parked on 29 at 15:10:55 (~45 s
  lost). Cause unknown (a close tap landing on a floor button, or a game
  star-floor feature).

### Run 14:03 review; HAPPYBOT_EXP_EXCESS_FLOOR 18 (local); star park below floor 19

- Run 14:03: 43 level-ups at 100+ in 11.7 min = 3.69 per minute (level 143,
  floor 40). Exp from floor 23 at 4 min, on in 64% of the checks, stock
  2030 -> 2110 and 1.9 min at the cap: charges wasted. Local setting
  `HAPPYBOT_EXP_EXCESS_FLOOR` 22 -> 18 at 14:20 (live patch; backup in
  ~/scratch/obs/).
- Owner 14:18: "not star tracking despite buff present". The buff started at
  ~14:15:50 on floor ~11; the climb parks only from `MIN_SIGN_FLOOR` 19 (a
  constant), and the deploy restart at 14:17:49 cleared the floor memory.
  The park on floor 19 followed at 14:19:07. Same at 14:04 (buff on floors
  ~10-17, ended before 19).

### Pause ends by itself after 15 min (owner)

- Run 12:46: the bot was paused 12:47-12:53, 12:53-13:54 and 13:55-14:02;
  the prestige level (137) came at ~6 min, the prestige at 146 after 77.4 min
  (0.59 level-ups per minute). Owner: "Make an auto unpause that acts if a
  pause has lasted for 15m. (That length of pause was an error.)"
- New setting `AUTO_RESUME_PAUSE_MIN` (floors section, live, default 15,
  0 = off). `features/auto_resume.py`: bot_app's pause command records
  `state.automation_paused_since`; the main loop resumes a pause that has
  lasted the limit (same path as the dashboard's Resume; log
  "[PAUSE] paused for N min (AUTO_RESUME_PAUSE_MIN) -> resuming
  automatically"). A pause re-applied by `obelisk-bot restart` starts a new
  15 min.
- tests/test_auto_resume.py; test_registry, test_settings_patch_api,
  test_config_safety, test_drone_pause, node tests pass.

### Happybot parks for the star buff again; the park ends at once (owner)

- Owner: "Accept the star chasing time as a penalty to levels ... We need
  stars and especially super stars from star chasing to upgrade to the next
  star that has pickaxe damage. During buffs is the right time to spend on
  it. ... New logic should be immediately leaving the floor when buff is
  done." Reverts a60c46e (happybot no star-buff park); Dwarf levels stay
  with the pets mode.
- Leaving was slow: the park only cleared a flag, and the floor Auto guard
  switched Auto back on at its next 30 s check (11:22 run: 29 s and 11 s
  after the buff end; the queued floor manager also waited 13 s behind
  buff_totem). Now the star_buff_end watcher's hit (stream frames, 4 misses
  over 1.5 s) calls `floors.release_buff_park()` itself: clears the park and
  calls `floor_auto.wake()`; the guard checks at once on a fresh frame and
  retries every 1 s for 60 s while the lock is busy or a menu hides the
  toggle. The floor manager's own buff-end paths use the same helper.
- `tools/run_review.py` adds star chasing per run: buffs, minutes parked and
  floors, star taps (all / while parked), super-star candidates, buff end to
  floor Auto on, the bombs on auto-fire while parked. Run evaluation counts
  the park as an accepted cost (11:22: 8 min parked, 39 of 42 taps parked;
  runs without a park: 2-10 taps).
- Tests: test_autoplay `test_happybot_parks_and_leaves_as_the_buff_ends`,
  `test_floor_auto_wake_retries_with_fresh_frames`; test_autoplay,
  test_buff_zone, test_star_catcher, test_watchers pass.

### Happybot: no star-buff park (run review 11:22)

- Run 11:22: 16.7 min, 36 level-ups at 100+ = 2.16 per minute (deepest
  floor 34). Two star-buff parks held the miner on shallower sign floors:
  floor 19 from 23 at level 100 (11:27:25-11:30:07) and 28 from 29 (11:32).
  Every happybot run with a park was slow (09:35: 2.14, park on 26 for up to
  331 s; 11:22: 2.16); runs without one made 2.9-3.9.
- In happybot mode `manage_star_floor` no longer parks for the star buff (an
  existing park is released, floor Auto resumes the climb); the other modes
  keep the park (telescope and 3x Super Star). test_autoplay
  `test_happybot_never_parks_for_the_star_buff`; test_autoplay,
  test_buff_zone, test_star_catcher, test_veinmorph pass.
- Floor reader live after 02ef5b6 (11:43): banners read on floors 24, 25,
  26, 27, 28 in a row; panel check agreed (26).
- Run 11:39 (two deploy restarts, 11:43 and 11:46): 37 level-ups at 100+
  in 12.3 min = 3.00 per minute, deepest floor 42; 17 banner reads for the
  climb 23-42 (one look-based "unknown" at 38-40). Exp on at 11:46:51 on
  floor 32 (floor 30 read at 11:45:59; the restart in between delayed it).
  Exp 1388 -> 1194 (fired ~284, gained ~90). Settings unchanged.

### Floor reader: banners read on star stream frames; real floor age (owner)

- Owner: "Send opus to look into the floor reader stall and look for
  enhancement options." Findings (Opus, read-only): the floor-change banner
  shows about 1 s, but the tracker only read cached slot files, and the star
  stream's `star_stream_scr` was not among them (`star_scr` unused since
  12-10 13:34). On a climb the worker's own capture every ~15 s caught 9
  banners for 38 floor changes (11:16-11:20); 20% of `exp_autofire` checks
  (12-10 17:42 to 12-11 11:36) ran on a guessed floor, longest 320 s. A look
  that confirmed the ore pair refreshed the floor timestamp, and the arbiter
  stamped the floor with `now`, so the read always showed "0s old".
- `detect_floor.offer_frame(img, ts, on_mine)`: star stream `step()` hands
  every frame (~0.43 s) to the tracker; banner reads go through the same
  checks as cached frames (`_consider_banner`: fade check, deep-jump
  second-frame rule, which two frames in a row now satisfy). Looks use an
  offered frame up to 10 s old (2 s for samples) instead of capturing.
- A confirming look keeps the timestamp of the last exact read; the arbiter's
  floor belief carries `state.current_floor_ts`. Its age shows in the
  decision text only (no gate reads it).
- Fixtures `tests/data/floors/stream_banner_floor_{34,35,36}.png` (stream
  frames 2026-12-05 17:37:05) and `stream_banner_fading_32.png`; tests in
  test_detect_floor (stream climb, stale floor, fading banner, disabled,
  frame reuse, confirm keeps the age) and test_star_stream (each frame
  offered, an error does not stop the stream). test_detect_floor,
  test_star_stream, test_autoplay, test_arbiter, test_floor_auto,
  test_veinmorph, test_drone_pause, test_star_catcher, test_watchers,
  test_buff_zone, test_settings_patch_api pass.
- Not done (Opus options 3-4): a climb-rate check to accept a deep banner at
  once, and an "at least floor F" bound for the Exp gate. Live check over the
  next runs: accepted banners per floor change (was ~25%), guessed
  `exp_autofire` checks (was 20%).

### Whale skin bought; auto-fire switch diagnostics

- Owner: "Allow exp bomb switch based on guessed floors". In happybot, once
  the Exp gate is open (the run's deepest floor on a guess) and Exp has its
  buffer, the Exp Bomb replaces any non-destructive choice (off, Plenty,
  Transmuter, Veinmorpher), also where a guessed floor would keep the applied
  bomb (not while Grainbow hunts). The floor reader stall (11:16-11:20) is
  with an Opus investigation.

- Run 11:10 (2.93 per minute): Exp fired only ~76 charges, from floor 39.
  The arbiter's floor read stayed at 29 (11:16:41-11:17:43) and then became a
  guess while the climb passed 30-38 (metrics `floor` 33-37), and a guessed
  floor keeps the applied bomb (the Veinmorpher). In happybot mode the Exp
  gate now uses the run's deepest floor (`econ.deepest_floor()`) when the
  floor is not read exactly (Exp is not destructive); test_autoplay updated.

- Diagnosed 11:06-11:09 (run 10:59): every switch to Exp showed Stop 1.0 but
  the Exp slot template only 0.68 (Veinmorpher 0.66; threshold 0.7): the
  template's left edge holds the background it was cut on, and the floor was
  yellow. Added the icon-interior variant `autofire_slot_exp_icon_tpl.png`
  (1.00 on the live frame, <= 0.65 on the other slot templates; `slot_bomb`
  takes the best variant); fixture `tests/data/bombs/autofire_slot_exp_yellow_floor.png`.
  Runs 10:47 and 10:59: 3.36 and 3.27 level-ups per minute.

- Owner ("Whale skin soon"): bought Meltdown Moby (Whale skin, 1600 gems;
  lootbug gem cost -2) at 11:00, gems 1977 -> 377 (bot paused for the menu
  visit).
- Run 10:47: 138 in 11.3 min, 3.36 level-ups per minute; the Veinmorpher ->
  Exp switch on floor 30 logged "switch not confirmed" four times
  (10:54-10:56) before the slot read showed Exp, so the slot may have held Exp
  from 10:54. A failed confirmation now logs the Stop score and every slot
  template's score and saves `temp/autofire_unconfirmed_<bomb>.png`.
- Run 10:27 was paused by the owner 10:36-10:47: the game's own auto-fire
  kept firing Exp (1530 -> 786) on floor 31 meanwhile.

### Passive prestige check: level read on star stream frames (owner)

- Owner: "Prestige check can be faster (since it is passive)". The level was
  read every 60 s (DETECT_LEVEL_INTERVAL_S) and auto_prestige ran every 60 s,
  so a target level took up to ~2 min to act on (10:24 level 140 on the HUD,
  prestige 10:26:32).
- Change: watcher `prestige_level` (`features/detect_level.py`, registered
  with the star catcher's watchers; fast, at most every 5 s) reads the HUD
  level from the shared stream frame (`parse_level`, no capture), feeds
  `run_tracker.note_level` (median of 3) and, in a floor mode with its own
  prestige level (`floors.mode_prestige_level()`: happybot, pets) once the
  best level reaches it after 600 s, queues `auto_prestige` (urgent).
- Verified: parse_level on 9 saved stream frames (JPEG) read plausible
  levels; test_autoplay (new watcher test), test_star_catcher,
  test_buff_zone, test_watchers.

### Happybot runs 1-2; prestige level 140 (local); run_review reads the rotated log

- Runs 3-5 (09:47, 10:00, 10:12): 3.28, 3.87, 2.67 level-ups per minute;
  deepest floors 43, 40, 43; Exp from floor 23-29, the stock steady around
  1450-1640 (fired ~ gained below excess); slot checks since 10:00: Exp 6,
  Veinmorpher 5, Transmuter 1. Levels 130/135 -> 140 came at ~1-2.5 per
  minute (floors 38-43), below every run's average, and the prestige check
  reads the level ~1 min late, so `HAPPYBOT_PRESTIGE_LEVEL` 140 -> 137
  (local, live, 10:30).

- Run 09:17 (paused 10 min by a menu visit): 2.14 level-ups at 100+ per
  minute. Run 09:35 (clean): 138 in 12.2 min, **3.10 per minute**, deepest
  floor 34, Exp Bomb from minute 5 (floor 26, in excess), Exp 1996 -> 1877.
  Pets runs before: 0.9-1.4. Last levels 125 -> 138 took ~3 min (~4 per
  minute, above the run average), so `HAPPYBOT_PRESTIGE_LEVEL` 135 -> 140
  (local setting, live; local `FLOOR_PRIORITY` pets -> happybot since the
  09:18 restart). A star buff park (09:40-09:43, floor 26) held the
  climb for 3 min.
- `tools/run_review.py` also reads `bot.log.1` (the log rotates at 5 MB; the
  09:47 review found no previous start).
- The gold-star row seen in the buff column captures (2026-12-10 22:52 on)
  is the Auto-catch buff (`autocatch_buff_tpl.png` 0.74 at that row), not the
  3x Super Star; the super star template is still pending.

### Happybot: the Veinmorpher on every vein floor; prestige watcher (owner)

- Owner: "ensure exp bombs and vein bombs are both being maximally utilised
  for happy-bot". The single auto-fire slot: the Exp Bomb from its happybot
  tier floor (unchanged), the Veinmorpher whenever the Exp Bomb does not fire
  on any vein floor from `VEINMORPH_MIN_FLOOR` up to `STAR_MAX_FLOOR` (was:
  only in excess or inside the star preference). `floors.vein_prefer()` feeds
  legacy and the arbiter (beliefs cfg `star_prefer`); other modes unchanged.
- External prestige watcher (saturn, outside the repo): launchd job
  `com.ctaylor.obelisk-prestige-watch` runs
  `~/.local/infra/obelisk-watch/prestige_watch.sh`, which tails bot.log and,
  90 s after each `[RUN] new run`, queues a message with
  `tools/run_review.py --last 2` to the automator agent (Paseo 95dc3089).
  Stop: `launchctl bootout gui/$(id -u)/com.ctaylor.obelisk-prestige-watch`.
- Verified: test_autoplay (new Veinmorpher test), test_arbiter,
  test_veinmorph; a test message reached the agent from a minimal environment.

### Star buff: the 3x Super Star buff counts like the telescope buff (code ready, template pending)

- Owner: the buff column also shows a "3x Super Star" buff; star chasing and
  star-floor parking must run while either star buff is present and stop only
  when both are gone.
- Change: `floors.star_buff()` is now `telescope_buff() or super_star_buff()`,
  so the start watcher, the fast end watcher, the buff park and the floor
  manager all follow either icon. `super_star_buff()` needs
  `images/workflows/hud/super_star_buff_tpl.png`; without it the super star counts
  as absent (logged once). `buff_zone.capture_detect` keeps capturing buff
  column frames while that template is missing.
- Verified: tests/test_buff_zone.py (either icon on, both absent off with the
  debounce, fast end, missing-template guard, telescope fixtures unchanged),
  tests/test_autoplay.py and tests/test_star_catcher.py pass. Unverified: no
  frame with the super star icon was available, so there is no template yet
  and nothing was matched against a real super star icon.

### Tool: Archaeology optimizer wrapper (tools only)

- Owner: make the stat-split optimization easy to repeat from a fresh
  context. Moved the scratch scripts into `tools/arch_optimizer.py`
  (`check`, `search`, `compare`; account profile at the top; multiprocessing)
  and added "How to Re-run the Optimization" to docs/ARCHAEOLOGY.md (screens
  to read, adb path, checks).
- Verified: `check` reproduces damage 57 / fragment gain x1.40; `compare`
  reproduces 0.0547 and 0.0480 rare/min; a reduced `search` ran. Not run: a
  full-size search with the new tool. Corrected the epic rate in the doc
  (about 0.45-0.75 a day, not 1).

### Floor mode "happybot": short runs with the Exp Bomb on World 1 (owner)

- Owner: "Make an alternate mode with this goal" (Happy-Bot level-ups from
  surplus Exp); no stop on floor 42 ("any incidental W2 progression that
  happens to be efficient gets faster exp and a few dwarf xp").
- Change: `FLOOR_PRIORITY` choice `happybot`: progression floors, pets-mode
  buys (`pets_mode()` is true), prestige at the new live setting
  `HAPPYBOT_PRESTIGE_LEVEL` (135); the Exp Bomb fires from floor
  `HAPPYBOT_EXP_FLOOR` (30), from `HAPPYBOT_EXP_EXCESS_FLOOR` (22) while its
  stock is in excess, instead of waiting for Exp Gain (`floors.exp_gate_open`
  replaces the Exp Gain gate in `econ_override` and `exp_after_gain` in this
  mode; the auto-fire step uses `floors.happybot_tiers()`). New read-only
  `tools/run_review.py` (per run: level-ups at 100+ per minute, level times,
  Exp fired / gained / time at the cap, first Exp floor). Baseline from it,
  pets runs 2026-12-11 05:31-08:06: 1.24, 1.36, 1.09 per minute; 0-19 min of
  each run at the Exp cap (2573).
- Verified: test_autoplay (happybot prestige level, the Exp gate by floor and
  stock, the mode map), test_econ, test_registry, test_config_safety,
  test_settings_patch_api, test_arbiter, test_floor_priority_api,
  test_veinmorph, test_workflow_engine, the dashboard JS tests. Unverified
  live: the real run length and the Exp Bomb's XP on floors 22-35.

### Analysis: Archaeology build at level 33 (docs only)

- Owner: two level-ups and an Exp buff; where should the points go. Read the
  Archaeology screens (bot paused briefly, then resumed) and re-ran the full
  optimizer grid; results in docs/ARCHAEOLOGY.md "Re-run 2026-12-11".
- Result: Str 27 / Agi 0 / Per 6 / Luck 0 one-shots dirt (91 damage vs 90 HP)
  for 0.0547 rare/min, +14% over the current build; the safe alternative is
  the spare point into Perception (+7%).
- Verified: engine damage and fragment gain against the game screens.
  Unverified: the one-shot breakpoint in game (Str 26 is 28% worse).

### Analysis: surplus Exp for Happy-Bot level-ups (no behavior change)

- Owner: Exp Bomb at its cap in pets runs; spend surplus on short runs for
  Happy-Bot. Added the offline model `tools/happybot_model.py` and the
  findings in DEVELOPMENT_NOTES "Happy-Bot level-ups and surplus Exp":
  short World 1 runs (prestige ~130-140, Exp Bomb from level 100-120, hold
  floor 42) model at ~2.3-3.2 level-ups at 100+ per minute against ~1.2 now.
- Verified: the model's no-bomb curve against the measured runs (level 130 at
  ~18 min); the Exp cap 2573 and run timings from saturn `temp/metrics.csv`.
  Unverified: the Exp Bomb multiplier on floors below 35; nothing was built.

## 2026-12-10

### Buff zone: first Chaos Totem used live; multiplication confirmed

- 2026-12-11 00:26:25 Bomb Recharge buff seen; 00:26:29 one Chaos Totem used
  (held 130 -> 129, active), bag read correct after 85c9413. Bomb charges per
  20 s about x2.2 against the 10x buff alone, so the buffs multiply (details in
  DEVELOPMENT_NOTES "Chaos Totem multiplies").

### Item bag: 3-digit counts misread (Chaos Totem 130 read as 0)

- Problem (owner 2026-12-10 23:20): the first live Bomb Recharge reaction read
  "Chaos Totem 0" and used nothing; the bag holds 130. Bag frame 23:50
  (read-only open with the bot paused): Bread 741 -> 41, Charge Magnet 814 -> 14,
  Drone Juice 321 -> 21, Juicy Plums 170 -> 0, Primal Meat 298 -> 8. Causes: no
  "9" digit template; the count font is proportional (a narrow "1" moves the
  next digit off the 12 px grid; those cells scored 0.54-0.66); and an unknown
  digit returned the digits right of it as the whole count.
- Change (`features/items.py` `read_count`): +-3 px search per digit; new
  digit variants cut from the frame (`9`, `3_live1/2`, `7_live1/2`,
  `8_live1`); a cell scoring < 0.45 is item art and ends the number, a cell at
  0.45-0.7 is an unknown digit and makes the count unreadable (None) instead of
  a partial number. `_run_uses`: an unreadable count with reserve 0 still uses
  one (the slot proves at least one is held; the use is confirmed by the timer
  or the slot going); with a reserve it is still skipped.
- Verified: the new fixture `tests/data/items/bag_three_digit_counts.png` reads
  all 11 counts right; the four older bag fixtures read exactly as before
  (art cells <= 0.35, digits >= 0.79). Tests: `tests.test_items` (3 new),
  `test_buff_zone`, `test_workflow_engine`, `test_autoplay`.
- Not covered: the bag's new top row (Lollipop etc., y ~1035) is not read;
  `_SLOT_ROWS` still holds the two rows the item keys live in.

### Buff zone detector built (watchers on the star stream, Chaos Totem reaction, fast star buff edges)

- Live 2026-12-10 22:35 (b9a36f3). Star buff start parked on a star floor 7 s
  and 31 s after the buff appeared (22:43, 22:56); the end was caught at once
  (23:05, 537 s buff). 23:10: Bomb Recharge template cut from a read-only
  screencap (`images/workflows/hud/bomb_recharge_buff_tpl.png`, Elixir 10x row,
  0:57 left); scores on 579 frames: the buff 0.85 (dimmed under a menu) to
  0.999, everything else <= 0.38; threshold 0.75. Fixtures
  `tests/data/hud/bomb_recharge_buff_{active,absent}.png`. The Chaos Totem
  reaction is active from this commit. The capture watcher stops in act mode
  now that the template exists.

- Owner decisions 2026-12-10 (docs/BUFF_ZONE_DETECTOR.md, last section): use
  exactly one Chaos Totem on any Bomb Recharge buff (Elixir 10x, lootbug),
  with ITEMS_ENABLED off and past the item throttle; start and finish star
  tracking faster; confirm the telescope+zodiac floor with the zodiac box.
- Change (local commits, not pushed): `features/buff_zone.py` (debounced
  edge tracker, `star_buff_start`, `buff_bomb_recharge` and a capture
  watcher), watcher flag `fast` plus `tick(fast_only=True)` called by
  `star_stream.step` on every live mine frame between the regular ticks,
  `floors.star_buff_end_detect` now fast (4 misses spanning 1.5 s; the old
  4 s / 3 misses pace with mode off), `use_items` step flags
  `ignore_items_enabled` and `ignore_throttle` (validation, editor),
  helper workflow `buff_totem` (one totem first, then bomb counts at t0 and
  20 s later, `[BUFFZONE]` logs, metrics `bombs_buffzone_before.*` and
  `bombs_buffzone_after.*`), setting `BUFF_ZONE_MODE` off / observe / act
  (default act, live, WebUI section "Buff zone").
- The "7 / All" red-bomb row is the lootbug bank counter: the existing
  `Lootbug/lootbug_bank_all.png` matches it at 0.93 (`mine_bombs_1029.png`),
  so `features/lootbug.py` already detects it; nothing added.
- The Bomb Recharge icon template does not exist yet (no 10x buff appeared in
  a 13 min read-only poll), so the totem reaction is inert until
  `images/workflows/hud/bomb_recharge_buff_tpl.png` is cut. Observe capture
  saves the left column and full frame to `temp/buffzone/` when the buff rows
  change (rate limited, capped) while the template is missing.
- Verified: `tests/test_buff_zone.py` (25), test_star_catcher, test_watchers,
  test_star_stream, test_settings_patch_api, test_registry, test_items,
  test_autoplay (updated buff end test), test_workflow_engine,
  test_workflow_safety, test_config_safety, node test_dashboard_editors;
  `load_workflow_definitions()` loads 24. Not verified in the real game: any
  live edge, the totem use, the recharge multiplication, the capture.
- Deploy: fast-forward saturn and restart the bot (a new workflow and watcher
  need it); `BUFF_ZONE_MODE` is live afterwards.

### Real-money store evaluation; push coordination narrowed (docs only)

- Owner: look up which in-app purchases are the best value (minimal budget,
  permanent features preferred over gems and relics) and evaluate them.
  Read the wiki Store and Founder pages and the App Store IAP list; a web
  search found no community purchase guide. Account state from the
  2026-12-05 Store frame (Founder, VIP Tier 4, all perks). Result in
  DEVELOPMENT_NOTES "Real-money store evaluation": Vein Extractor first
  (about 1.9x veins, inferred), then Bomber Extraordinaire or Pet Trainer;
  skip gem packs and the Mythic Gift Pack.
- Owner: messaging the automator before a push now applies only to pushes
  that change the bot (restart and activity coordination); docs, tools and
  tests pushes need no message. Recorded in AGENTS.md.
- Verified: content and link review only. Unverified: the value pack codes,
  packs bought after 2026-12-05, the vein estimate.

### Drone suits: Elixir equipped with Midas (game state, owner)

- Owner ~21:45: "Equip elixir." The Suits tab at ~21:50 already showed Midas +
  Elixir (Veinseeker off; the owner had swapped). Elixir gives a random buff
  every 145.83 s while equipped; it is not fuelled (fuel = 50 coal + 5 gems and
  only lengthens buffs, +72% at grade 2). The golden clear's Midas -> Chain swap
  is unchanged. Analysis: fuelling Frogger or Elixir loses gems now (Frogger
  ~5 gems/h back for ~150/h of fuel, break-even near grade 35 of cap 10; gem
  chains ~52 gems/h, 94 chains 01:00-21:35). Not yet measured: XP and vein
  rates with Elixir vs Veinseeker.

### ws-scrcpy (saturn:8000) stream stuck at low resolution

- Owner: the saturn:8000 view kept a terrible resolution even after setting
  900x1600, on both device entries (`emulator-5554` and `127.0.0.1:5555` are
  the same emulator, both on one ws-scrcpy server on the device).
- Cause (upstream ws-scrcpy): one shared stream per device; "Fit to screen"
  (default for device-list links) re-encoded it at the viewer's window size at
  start and on every resize, and a smaller joining viewer shrank it for all.
  Measured: the live stream was 288x528.
- Change: `tools/ws-scrcpy/local-settings.patch` now also makes "Fit to
  screen" display-only and stops joining viewers from shrinking the stream.
  Rebuilt and restarted ws-scrcpy.
- Verified with headless Chrome: a 1400x1000 viewer and a 390x780 fit-to-
  screen viewer both receive 896x1600 (900 rounded to 16), and the phone view
  is scaled to fit. Unverified: the owner's own browsers (saved settings in
  localStorage win; re-save 900x1600 once if a view is still small).

### Obelisk progression plan to Obelisk 37 (research, docs only)

- Owner: research the upcoming obelisk unlocks and plan progression to
  Obelisk 37, including priority gem purchases.
- docs/OBELISK_PLAN.md: current obelisk level 33 (from the 2026-12-08 stats
  export, assumed unchanged), fights 34-37 with armour/HP and rewards, staged
  plan, ranked gem purchases (most are owner PROPOSALS beyond today's
  Construct/gilds policy), proposed bot changes (obelisk fight at run end,
  fight-run mode, obelisk level in /api/state). Nothing bought or built.
- Unverified: current obelisk level, Tier 2 items gated at 37 (affects the
  Golden Hamburger), fights needed to beat Obelisk 34.

### Contracts: resource build for a long World 2 run (design, docs only)

- Owner: design an efficient contract build for a World 2 run that collects
  statue resources. Veins and statue resources first, cheap damage included,
  prestige points and expensive damage left for the end-of-run respec.
- New [CONTRACTS.md](CONTRACTS.md) has the cost of every level (wiki cost
  tables x the account's 0.632 cost reduction, checked against the Contracts
  frames), the value of each row for this account (2026-12-06/08 stats
  exports), a staged purchase order with cumulative points, and the respec
  order.
- Finding: the current `contracts_buy` pass 1 maxes Exp Gain, Prestige Point
  Gain and Base Game Speed (11,750 points alone) and buys Ore Sell Price to 7
  before the vein rows. A long run earns about 8,000 points, so on a resource
  run Vein Income and Golden Vein would stay at about level 1. Bot change
  proposed in the doc, not made.
- Extended (owner, same day): plan to contract 800, assuming the skill "Who's
  Asking For All These Bars?" (+2 points per contract, 8% triple points, a
  second refund). About 16.9 points per contract, about 13,300 by contract 800.
  The plan has three builds with a respec between each: climb (crafting,
  veins, Ore Sell 7, Game Speed), deep farm from floors 55+ (veins, crafting,
  cheap damage, Pickaxe Damage Per Contract, Game Speed to 9) and end
  (Prestige Point Gain, all damage rows).
- Verified: cost formula against `tests/data/contracts/*.png` and
  `tests/data/pins/contracts_page_pins_craft_upgrades_drones.png` (within 1
  point). Unverified: the per-level values (how the game's multipliers stack),
  and the points budget on World 2 floors.


### Floor mode "pets": short runs for Happy-Bot and the Dwarf quest (owner)

- Update (owner, same evening): Buy All counts every level bought toward the
  Dwarf quest. First arrival on the World 2 ore floors (median of 11 runs,
  minutes after the prestige / level): 43 Lapis+Quartz 18 / 130, 45
  Glacialite 22 / 132, 47 Twinklestone 28 / 135, 49 Sandcasium+Clamite 32 /
  137, 51 Thunderstone 38 / 148, 53 Crabrock 43 / 157, 55 Hailstone+Frostbite
  50 / 160, 57 Icebloom 58 / 162, 59 Pinguinus 64 / 164. A prestige at 150
  (~40 min) ended on floor 51, so `PETS_PRESTIGE_LEVEL` default 150 -> 160
  (~49 min; adds Crabrock and reaches 55 for the pre-prestige Buy All); set
  locally too.

- Owner 17:20: "a new variant strategy ... to optimise levelling dwarf quest
  and happy-bot pet by building upgrades and levels in W2 and L100+ ... a
  faster cycle. And perhaps an additional purchase of upgrades prior to
  prestige. Otherwise it uses the progression mode."
- Game facts (wiki Pets, read 2026-12-10, unverified in game): any level-up at
  level 100+ may level Happy-Bot (its quest wants level-ups at 225+, out of
  reach); the Dwarf quest counts "Buy a World 2+ Base Upgrade" (350 quest XP
  for rank 1; the account was at 337 on 2026-12-08).
- Measured (temp/metrics.csv, 12 runs 2026-12-09/10): level 100 at ~5-6 min,
  120 at ~10, 130 at ~18, 140 at ~34, 150 at ~38, 160 at ~48, 180 at ~176;
  floor 48 at ~30 min. Level-ups at 100+ per minute (1.5 min prestige
  overhead): 1.7 at a prestige at 120, 1.5 at 130, 1.3 at 150, 1.2 at 160-162.
  A run ending before ~35 min never reaches World 2 rows (the Dwarf quest), so
  the default is 150.
- Change: `FLOOR_PRIORITY` choice `pets` (floors exactly as `progression`,
  `floors.active_priority()` resolves it). In that mode the prestige check uses
  the new setting `PETS_PRESTIGE_LEVEL` (default 150, live, on the Run
  settings card; 0 = the usual target) with no `PRESTIGE_MAX_LEVEL` Exp
  buffer; `econ.buy_all_spent()` ignores `BUY_ALL_PASSES` (the Exp Gain gate
  stays); the `prestige` workflow runs Craft All + Buy All before its Sell All
  (condition `pets_mode`, every tap optional, gold logged as
  `gold_spent_prestige_buy`).
- Verified: tests test_autoplay (pets prestige level, mode map), test_econ (no
  Buy All limit, prestige step order and the condition), test_registry,
  test_config_safety, test_settings_patch_api, test_workflow_engine,
  test_floor_priority_api, test_veinmorph, test_arbiter, the dashboard JS
  tests; `load_workflow_definitions()` accepts the prestige workflow.
  Unverified live: the pre-prestige Craft + Buy taps (same templates as Craft
  + Buy) and the real cycle length. The local setting is still `progression`.

### Exp Bomb over the Veinmorpher after Exp Gain; star target "deepest" (owner)

- Owner 16:45: Veinmorpher income outruns its use ("more income than we can
  spend"); "Suspend switching to veinmorpher after exp threshold reached
  unless exp bomb is depleted"; "Set star chasing target to simply the
  highest". Measured: the last run spent 49 of 208 min (24%) parked on star
  floors, 35 of its 121 min on the floor-60 hold (29%), each park on the
  Veinmorpher with Exp off; Exp supply ~17.6/min passive (panel countdown to
  full) plus ~5.6/min bursts.
- Change: `bomb_policy.exp_after_gain` (applied last, after the arbiter and
  `econ_override`): once Exp Gain reached EXP_GAIN_TARGET and the Exp Bomb has
  charges (start buffer 100, then down to 0), a Veinmorpher choice becomes the
  Exp Bomb, on the hold floor and on star parks (the star-park "Veinmorpher,
  never Exp" rule is skipped then). Target farming keeps its own bomb.
- New `STAR_PREFER_ZONE` choice `deepest`: no zone or target preference, the
  deepest star floor up to STAR_MAX_FLOOR. Local setting "space" -> "deepest"
  (backup `temp/user_settings.bak-20261210-deepest`).
- Verified: `tests.test_veinmorph` (new `ExpAfterGainTest`), `test_arbiter`,
  `test_arbiter_cutover`, `test_autoplay`, `test_econ`, `test_registry`,
  `test_config_safety`, `test_bomb_chain`.

### Dashboard redesign: phone first, docked pause, live run settings (owner)

- Problem (owner ~15:40): "Redesign the bot UI. Maximise usability. It should
  be responsive and simple to manage from a phone." Pause/unpause is the most
  common action, the Why? section is seldom read, and changing targets, modes
  or priorities needed a restart. Found on the way: the pause command was a
  toggle (a double tap undid itself); the Incident viewer card was never
  closed in the template, so the Recognition inspector and the Notices inbox
  sat inside it and were hidden while it was collapsed; tooltips (`title`)
  carried the scan details but cannot be opened on a touch screen; the Why?
  belief table could make the page 2100 px wide; settings saves wrote every
  field of the form, so a stale form reverted values changed elsewhere.
- Change, layout: a top bar with the run state (Running, Pausing…, Paused,
  Game not running, Offline), level and floor, and five views (Home,
  Workflows, Log, Settings, More), one at a time on a phone; from 1100 px
  Home, Workflows and Log are side by side. The pause button is docked at the
  bottom of every view on phones (top bar on wide screens), sends
  `automation_pause` / `automation_resume` (new, idempotent; the toggle
  command stays for scripts), shows a pending state until the bot confirms
  and "Offline" while disconnected. Status tiles and control buttons merged
  into a Features list (state, countdown, switch per row). Why?, Morning
  report, Incident viewer and Recognition inspector moved to More, collapsed;
  Restart and Save incident moved there too. Tapping a tile or row shows its
  tooltip as a toast. Controls are at least 40 px high, form fields 16 px on
  phones (no focus zoom on iOS), safe-area insets are respected, and asset
  URLs carry a version so an update never runs cached scripts.
- Change, settings without a restart: `config/registry.py` `LIVE_KEYS` (all
  `floors`, `bombs` and `arbiter` settings; each is read with `getattr(s, KEY)`
  at use) and `QUICK` (the Home card "Run settings": floor mode, star zone,
  prestige target and max level, Exp Gain target, deepest star floor, Buy All
  passes, bomb excess count, buy upgrades, sell surplus, mine holds). New
  routes: `POST /api/config/settings/patch` (saves only the posted keys,
  validates the merged file first, applies live keys to the settings module,
  reports live and restart keys), `GET /api/config/live`,
  `GET /api/config/pending`. The Settings form posts only changed fields,
  marks live fields, shows hints as text, has a search box and lists what is
  saved but still needs a restart. `STAR_STREAM_MODE` and every hand-written
  section still need a restart. `/api/floor_priority` and the whole-document
  `POST /api/config/settings` are unchanged for scripts.
- Tools: `tools/dashboard_preview.py` (the web app with a replayed state, no
  bot, no ADB) and `tools/dashboard_shots.mjs` (phone-emulated screenshots).
- Verified: `node --test tests/*.cjs` (59 pass; new
  `tests/test_dashboard_shell.cjs`), `tools/run_tests.sh` full suite (1082
  pass; new `tests/test_settings_patch_api.py`). In the preview with the live
  state snapshot, at 320, 390, 820 (portrait), 844x390 (landscape), 1280 and
  1440 px: no view wider than the screen; pause -> pausing -> paused -> resume
  with one command per double tap; two stepper taps saved once
  (`PRESTIGE_TARGET_LEVEL` 162 -> 164 in the preview's copy of the settings,
  module value changed, only that key written); a form save of one live and
  one restart key reported both correctly and `/api/config/pending` listed
  the restart key. `pending_restart()` against the real local settings: empty.
- Commit `a14c735`, agreed with the automator before the push. Deployed
  16:20 (`obelisk-bot restart`, bot only). Live check, read-only: not paused,
  the seven Stars-worker watchers and the eight workflow Auto switches as
  before the restart, `/api/config/live` showing the values in use,
  `/api/config/pending` empty, the page 390 px wide in phone emulation with
  the run state "Running".
- CI (Windows, Python 3.10 / 3.13 / 3.14) green on `a14c735` on
  `saturn-autoplay`. The first run on the feature branch had one error on
  3.10 only, `test_secret_key` concurrent starts (a read still denied after
  the loader's seven retries; `web/secret_key.py` is not touched by this
  change); the re-run of that job passed.
- Unverified: a real phone browser (only Chrome's phone emulation was used);
  iOS Safari home-screen mode; pause, switches and Run settings were tried in
  the preview only, not clicked on the live dashboard; the README screenshot
  still shows the old layout.

### Star buff end seen by a watcher, not only the 30 s floor manager (owner)

- Problem (owner ~14:45): the star floor was left slowly after the star
  generation buff ended. Only the floor manager's star_floor step (every
  30 s) checked the buff, and it needs two misses: log 2026-12-10 first miss
  -> "star buff ended" took 35 s, 76 s and 33 s, plus up to 30 s before the
  first miss.
- Change: new watcher `star_buff_end` on the Stars worker's frames (every
  `floors.BUFF_WATCH_EVERY_S` 4 s, mine HUD only, template match only, no
  taps). It looks only while parked for the buff (`floors.buff_parked()`:
  prestige-run buff park or the buff_only/immediate modes, not the final
  follow/hold). Its misses share `floors._buff_misses`; after
  `BUFF_WATCH_MISSES` (3, >= 8 s, longer than a notice banner) it queues
  `floor_manager` (urgent, expires 60 s, cooldown 30 s), whose star_floor step
  then leaves at once. The floor manager's own two-miss rule is unchanged.
- Verified: `tests.test_autoplay` (new
  `test_buff_end_watcher_leaves_on_the_triggered_run`), `test_star_catcher`
  (stub updated, watcher order), `test_watchers`, `test_star_stream`,
  `test_challenges`, `test_watch_display`, `test_econ`.
- Unverified live: the first buff end after the deploy.

### Freebies: Store swipes start below the new "Loot Tables" button (owner)

- Problem (owner ~14:30): after v2.2.62 the freebie visit opened and closed
  a stats window before claiming. The Store now has a "Loot Tables" button
  (x 690-830, y 108-158, screenshot 2026-12-10); the scroll-to-top swipes of
  `FREEBIES_CLAIM_ROI` (645, 107, 835, 1472) started at (740, 127), on the
  button, whenever the Freebie Pack row was not visible at once (14:25:35).
- Change: default `FREEBIES_CLAIM_ROI` top 107 -> **175** (swipes start at
  y 195, inside the list). No local override exists.
- Verified: `tests.test_freebies` (new
  `test_scroll_to_top_swipes_start_below_the_loot_tables_button`),
  `tests.test_action_results`; Store frame read live (bot paused, Store
  opened and closed, mine confirmed, resumed).
- Unverified: the next visit that needs a scroll (most open with the row
  already in view).

### Last World 2 Buy All pass waits for the hold floor (owner)

- Problem: owner 13:55 "I think we skip the later ones". Both BUY_ALL_PASSES
  (2) passes ran as soon as the climb reached World 2 (10:34 / 10:40 on floors
  49 / 51, 13:40 / 13:45 on 51 / 53); afterwards Craft + Buy only buys the
  pickaxe and Exp Gain, so the rows of the ores from floors 54-60 were never
  bought (their bars exist: Craft All crafts each new ore once before the
  surplus sale).
- Change: `econ.buy_all_spent()` holds the last pass until the deepest floor
  reaches the climb / hold floor (`floors.climb_floor()`, STAR_CHASE_FROM_FLOOR
  60): pass 1 with the Exp Gain rush on floor 49, pass 2 on floor 60.
- Live: the current run's counter was set back to 1 in temp/econ_state.json
  so its last pass runs on floor 60 now.
- Verified: `tests.test_econ` (new `test_last_buy_all_pass_waits_for_the_hold_floor`),
  `test_autoplay`.

### Star hunting / Veinmorpher target: Space zone (owner, local config)

- Owner ~13:30: "Switch star hunting / vein priority target to space zone."
  Local `user_settings.json` "floors" (backup `.bak-20261210-space`):
  `STAR_PREFER_ZONE` virtual+cloud -> **space** (floors 25-30). No code
  change. `VEINMORPH_MIN_FLOOR` 19 and `STAR_MAX_FLOOR` 60 unchanged.
- Verified: bot restarted 13:34:05; log 13:34:36 `prefer 25-30:
  STAR_PREFER_ZONE space`.

### Hold floor 60 again; mine holds from floor 55 (owner)

- Owner 12:40: floors past 60 are visibly slow now that the bomb damage
  (Mega / Infinity) is off, so 60 is the maximum again; the click mining must
  run on the floors above 54.
- Local settings (saturn `config/user_settings.json`, floors; backup
  `temp/user_settings.bak-20261210-hold60`): `STAR_CHASE_FROM_FLOOR` 1000 -> 60
  (prestige runs hold floor 60 again), new `MINE_HOLDS_MIN_FLOOR` 55.
- Change: setting `MINE_HOLDS_MIN_FLOOR` (floors, default 0 = old rule: past
  the Grainbow range and from the destruct floor, which meant 61+ here). When
  set, mine holds run from that floor on; the Grainbow range blocks only while
  Grainbow hunts.
- Verified: `tests.test_mine_holds` (new `test_min_floor_holds_from_55`),
  `test_registry`, `test_config_safety`; live check in the commit's follow-up
  log lines (`[MINE_HOLDS] holding the mine field` on floors 55-60).

### Mine holds aimed at the rocks (owner)

- Problem: owner 12:00: the manual mine holds looked misaligned. Measured
  with drones, Chain and auto-fire paused: a hold works a disc 140 px above
  the finger (radius ~380 px), so (450, 480) / (450, 820) worked y ~340 and
  ~680: the top disc lit the HUD and the third rock row (y ~900-1150, partly
  under the bomb panel) was mostly missed.
- Change: `mine_holds.HOLDS` and `floors.GRAINBOW_HOLDS` -> (420, 590) and
  (440, 1025): each disc covers 9 of the 15 lattice rocks within 360 px, all
  15 covered (details: DEVELOPMENT_NOTES "Hold geometry").
- Verified live on floor 63 (Exp-marked rocks show HP labels when hit):
  labels on the marked rocks in each new disc (A2, A5 from the upper hold;
  B5, C2 from the lower). `tests.test_mine_holds`, `test_drone_pause`.
- Unverified: rocks under the bomb panel cannot be seen; other floor layouts
  than the 3 x 5 lattice and the 2-row floor 64 frame.
- Side effect of the experiment: the game sat on floors 30/60/63 with floor
  Auto off for ~20 min (bot paused); the bot's floor Auto guard restores it.

### Prestige runs: the Exp Bomb keeps firing past floor 60 (owner)

- Problem: with no hold floor the climb passed BOMB_DESTRUCT_FLOOR (60),
  where the destruct rule (Plenty with mine holds on, else Mega / Infinity)
  replaced the Exp Bomb (11:55-12:14 Plenty on floors 61-63). Owner: "Exp
  bomb should start spending once exp buff had been purchased."
- Change: `bomb_policy.wanted(exp_first=...)`, passed in prestige runs by both
  the legacy path and the arbiter: while the Exp Bomb's own rule wants it, the
  destruct floor does not apply (Deep Delve, contracts and the Exp Gain hold
  unchanged).
- Verified: `test_arbiter` (new cases), `test_arbiter_cutover`,
  `test_autoplay`, `test_econ`, `test_bomb_chain`, `test_veinmorph`; live
  12:14:45 `auto-fire: Exp Bomb (floor 63, Exp charges 1866)`.

### Local settings: floor 60 trial, then no hold floor; prestige cap 185 (owner)

| Time | Setting (saturn `config/user_settings.json`, floors) | Change | Backup |
|---|---|---|---|
| 11:10 | `STAR_CHASE_FROM_FLOOR` | 54 -> 60 (hold floor 60 to measure its XP) | `temp/user_settings.bak-20261210-floor60` |
| 11:54 | `PRESTIGE_MAX_LEVEL` | 170 -> 185 | `temp/user_settings.bak-20261210-max185` |
| 11:54 | `STAR_CHASE_FROM_FLOOR` | 60 -> 1000 (never reached: no hold floor, floor Auto keeps climbing) | same |

- Floor 60 measured 11:23-11:31 (levels 163-167, Exp Gain 31, Exp Bomb on):
  ~1.18e14 XP/min for the first 4 minutes, the same as floor 54 at levels
  160-164 (1.2e14). That is ~4.1e7 ore kills/min against ~8.1e7 on 54, and
  each ore is worth ~2.08x the XP (3.07e6 vs 1.48e6). The next 3 minutes rose
  to 2.4-4.3e14 XP/min for no reason the log shows (super stars were caught just
  before). Star-buff parks (floors 22 and 51) cut the sample short.
- With no hold floor, a star-buff park drops to the star floor and floor Auto
  climbs back from there when the buff ends (existing behaviour during climbs).
  `STAR_MAX_FLOOR` 60 still limits which star floors are parked on.
- The prestige check's 30-minute stall safety net and the "Exp Bomb out"
  rule (< 60 charges) still apply past level 162, so a run may end before 185.
- Exp Gain unchanged: the `exp_gain_rush` workflow buys every affordable
  level as soon as floor 49 (Sandcasium) is seen (last run: floor 49 at
  10:32:40, 31 levels bought at 10:34).
- Verified live: `prestige_check: not due ... level 170, buffer to 185 while
  the Exp Bomb lasts (1298 charges)`; `star_floor: climbing (prestige run)`.

## 2026-12-09

### Deepest floor read passively; no Floor Select "max depth" check (owner)

- Problem: the floor manager opened Floor Select every 1-2 min (until World 1
  was cleared or the progression climb floor was reached) only to read the
  deepest floor. Owner 21:50: deactivate this active check for now.
- Change: new setting `FLOOR_PANEL_READ` (floors, default off). Off, the
  auto-fire check no longer opens the panel; `floors.sync_max_floor` takes the
  deepest floor from `econ.deepest_floor()` (the deepest exact floor of the run:
  floor banners, floor taps, other steps' Floor Select reads; saved with the
  run, so a restart keeps it). World 1 cleared, the climb floor, star parking
  and the economy gates keep working from it. On restores the old panel read.
- Verified: `tests.test_econ` (new `PassiveMaxFloorTest`), `test_autoplay`,
  `test_arbiter`, `test_arbiter_cutover`, `test_targets`, `test_veinmorph`.
  `test_watch_display.test_check_steps_report_hits` fails on clean HEAD too
  (not this change).
- Unverified: a floor passed between two exact readings (banner missed and the
  floor left again) is not counted; floor Auto climbs one floor at a time, so
  the next banner catches up.

### Exp Gain rush: Craft + Buy every 2 min from floor 49 to the target; unreadable level box (owner)

- Owner 21:45: "Increasing the frequency of the check to buy exp upgrade
  seems practical now that it drives run speed." New workflow
  `exp_gain_rush` (120 s): while `econ.exp_gain_rush()` (Exp Gain below
  EXP_GAIN_TARGET and the run reached floor 49, the first Sandcasium floor)
  it calls `craft_and_buy` (sell, Craft All for the bars, pickaxe + Exp
  Gain). `craft_and_buy` keeps its own 300 s interval.
- fd093fd: 21:38 the Exp Gain level box read nothing after 18 buy taps (the
  level never reached econ, so the gate stayed shut). Fallbacks: a looser
  glyph score (0.6, the cap must still read), then the previous level + 1
  after a lit Buy tap; an unreadable box at the start of a visit counts as a
  miss (gate opens after 3). The frame goes to `temp/exp_gain_unread.png`
  for a new digit template.
- Verified: test_econ (rush condition, workflow wiring), test_autoplay,
  test_config_safety, test_workflow_engine, test_workflow_safety,
  test_verified_taps; definitions load. Live unverified at commit time.

### Prestige buffer: from level 162, prestige when the Exp Bomb is out; 170 max (owner)

- Owner 21:40: almost all XP comes at the end with Exp Gain and the Exp Bomb;
  prestige at a buffer level once out of Exp bombs, capped at a level
  distinctly past the diminishing returns so a stockpile is split over
  runs; the current target is the lower bound.
- New setting `PRESTIGE_MAX_LEVEL` (Floors, 0 = off). `prestige_check` with
  `PRESTIGE_TARGET_LEVEL`: from the target up to the max, due only when the
  latest `bombs.exp` (<= 5 min old) is under 60 (`PRESTIGE_EXP_OUT`); at the
  max, due regardless. New `tools/prestige_hold.py` (model, numbers in
  DEVELOPMENT_NOTES "Prestige buffer").
- Verified: tests/test_autoplay.py (buffer cases), test_econ,
  test_config_safety, test_workflow_engine. Live behaviour unverified at
  commit time.
- Local `config/user_settings.json` floors: `PRESTIGE_MAX_LEVEL` 170
  (`PRESTIGE_TARGET_LEVEL` stays 162).

### Buy All limited to 2 World 2 passes; gold read around each purchase (owner)

- Owner 21:15: "Set the buy all to 2 passes. Include before and after gold
  check in the logs so we see how much is spent." New setting
  `BUY_ALL_PASSES` (Floors, 0 = no limit; saturn 2): after that many Buy
  All passes on World 2 floors in a run (World 1 passes do not count;
  per-run state in `features/econ.py`, kept over restarts), `craft_and_buy`
  buys only the pickaxe and Exp Gain (the Exp Gain branch, condition
  `any` of `exp_gain_pending`, `buy_all_spent`).
- `read_metrics` kind gold: label `after_X` records `gold_spent_X` against
  the last `before_X` (the sale keeps `gold_from_sell`). Buy All logs
  `[METRIC] gold_spent_buy_all` and `[ECON] Buy All pass done (... World 2
  Buy All passes n/2)`; the pickaxe + Exp Gain branch logs
  `gold_spent_exp_gain`. 1.5 s wait before each after-read (HUD lag).
- Verified: tests/test_econ.py (limit, World 1 passes ignored, reset, spend
  metric), test_workflow_engine, test_workflow_safety, test_config_safety,
  test_verified_taps, test_challenges, workflow definitions load. Live
  passes unverified at commit time.
- Local `config/user_settings.json` floors: `BUY_ALL_PASSES` 2.

### Prestige: 7 swipes to the drone exchange panel; gold after the exchange read later (owner)

- Owner 21:05: the prestige's scroll to the top of the Drones Upgrades tab
  stopped short of the Exchange button (lower suit rows), so they aborted
  it (21:02:12), exchanged by hand and triggered another. Swipes 4 -> 7.
- The gold read 1 s after the Exchange tap showed the old balance (5.18e12;
  the next attempt started with 7.88e9): a 1.5 s wait before
  `gold_after_exchange`.
- First run at the new settings: level 162 after 73.6 min, base PP/h
  2.07e6 (149-150 runs today 0.46-1.29e6); Exp Gain 1 -> 24 at 20:41, then
  level 145 -> 158 in 8 min.

### Star floor parking: the Veinmorpher, never the Exp Bomb (owner)

- Owner ~21:00: "when the star chaser switches floors it should immediately
  switch off exp bomb and turn on vein bomb. Saving exp for when it gets
  back to deep". Seen 20:48:19: the move to star floor 34 left the Exp
  Bomb firing (`exp_autofire: unchanged`: the floor right after a move is
  guessed, and a guessed floor keeps what is applied).
- `floors.star_park_bomb` (after every other rule): parked on a star floor
  other than the climb / hold floor (`_parked_floor` != `climb_floor()`;
  the deep hold also sets `star_floor_active`), the Veinmorpher while it
  has charges, else off instead of Exp. Back on the hold floor the normal
  rules (Exp) apply.
- Verified: test_econ (star parking cases incl. the deep hold), test_autoplay,
  test_arbiter(+_cutover), test_veinmorph, test_star_stream,
  test_star_catcher, test_targets, test_verified_taps pass.

### Plenty while the Exp Bomb is held; Exp Gain label fix; Ore Sell Price 7; auto-fire every 30 s (owner)

- Owner 20:35: "Yes, make that policy. Don't pre-empt veinmorpher ... Set
  300 as the 'not empty' threshold. Bump up the contract for ore sell price
  to 7 levels. Increase the check frequency for bomb auto to per 30s".
- `floors.econ_override`: on World 2 floors while the Exp Bomb is held
  (Exp Gain below EXP_GAIN_TARGET) Plenty goes on auto-fire whenever it has
  `PLENTY_HELD_MIN` (300) charges, instead of off / the Transmuter (Plenty
  multiplies the ore that is sold; bars are not the limit); never over the
  Veinmorpher, not with resource bombs off. `contracts_buy`:
  `ore_sell_price_tpl@7`. `floor_manager` interval 60 -> 30 s.
- Bug (live 20:31): `[ECON] Exp Gain row not found` after the 20:24 tap
  bought level 1: the label template included "+0% > +15%". Two label
  variants now ("Experience Gain" only, cut from level 0 and level 1
  frames; 0.81 across, <= 0.57 on other rows), threshold 0.75. The row
  had 102e6 Sandcasium bars and 840e9 gold at level 1.
- Live 20:30:37, first surplus sale: Lapis, Quartz, Glacialite,
  Twinklestone, Clamite unlocked, Sell All, gold 262e9 -> 780e9 (+518e9).
- Live 20:41: Exp Gain 1 -> 24 in 23 taps (`[ECON] Exp Gain level 24`);
  the stuck guard (observe mode) flagged the 23 taps on one button as a
  click loop, so each tap is now named by the level it buys. Owner 20:45
  "Wasn't enough taps!": the row then showed 24/97, next level 11.1e9 gold
  with 5.26e12 held and 97e6 Sandcasium bars; the step now buys every
  affordable level (Buy lit, at most 100 taps); EXP_GAIN_TARGET stays the
  gate for the Exp Bomb and Buy All.
- Verified: test_econ (22, incl. the level-1 frame), test_autoplay,
  test_arbiter(+_cutover), test_veinmorph, test_targets,
  test_verified_taps, test_workflow_engine; workflows load.

### Plenty straight after the Transmuter runs low; econ state survives restarts (owner)

- Owner 20:15: auto-fire went off at 20:07 on floor 43 although Plenty had
  2311 charges ("it could switch directly to plenty instead of off"). The
  off rule counts the resource bomb on auto-fire (Transmuter 1294, below
  BOMB_EXCESS 1500), the on rule the larger stock, so one check passed with
  nothing firing; the Exp Bomb that used to take the slot is held by the
  Exp Gain gate. `floors.early_swap` (after the arbiter): the applied
  Plenty / Transmuter below its start count and the other at it -> the
  other at once (not while parked, saving for a target or farming).
- Three restarts in 15 minutes (deploys) cleared `features/econ.py`'s
  per-run state (20:12: Exp Gain 0/24 -> unread, previous sell pass 44 ->
  0). It is now kept in `temp/econ_state.json` with the run's start time
  (`run_tracker.run_start_ts`) and restored when the bot restarts within
  the same run; the floor panel's deepest floor is folded into it.
- Verified: test_econ (swap cases, restart within / after a run),
  test_autoplay, test_arbiter(+_cutover), test_veinmorph, test_targets,
  test_verified_taps, test_detect_floor, test_mine_holds pass.

### Contracts: a row bought to its max is not searched for (owner report, fixes 5cd6db3)

- Owner: "Seems to get stuck after exp [gain] and scrolls up?" 20:09: Exp
  Gain was bought up (7 taps) and, maxed, vanished from the list (hidden
  maxed rows). 5cd6db3's rule "a row seen before is never hidden" then
  dragged back down 15 times looking for it; the run ended "15 scrolls
  before exp_gain_tpl" and the rows below were not bought.
- `buy_rows`: a tap on a row clears it from the seen set (a row gone after
  our own tap was bought to its max), and a row gets at most two drags
  back down.
- Verified: new `test_row_that_vanishes_after_its_last_purchase_is_maxed`,
  `test_autoplay` (incl. the 5cd6db3 scroll-past test), `test_econ`,
  `test_verified_taps`. Live: next `contracts_buy` run.

### Floor Select left open: closed by the auto-fire check (owner report)

- Owner ~19:58: "Something appears to have left it on the floor select
  page." Frame 19:56 (`tests/data/floors/floor_select_left_open_19_56.png`):
  Floor Select over the open bomb panel at level 116 while floor Auto
  climbed; from 19:56:07 every floor manager run logged `skip (mine HUD not
  visible)` and nothing closed it (closed by hand 19:58). No logged tap
  opened it; the floor manager's deepest-floor read (`_read_max_floor`)
  closes the panel with one unverified tap, and the climb drops taps.
- `floors.close_floor_select`: when the auto-fire check finds the mine HUD
  hidden and the Floor Select title shown, tap its X (one retry) and log
  `[FLOORS] Floor Select was left open -> closed`; `_read_max_floor`
  checks its own close the same way.
- Verified: `FloorSelectLeftOpenTest` (test_econ.py) on the live frames;
  test_autoplay, test_detect_floor, test_veinmorph, test_arbiter_cutover,
  test_targets, test_verified_taps pass.

### Gold economy: Exp Gain first, sell surplus, no contract floor jumps, Transmuter before prestige (owner)

- Owner ~19:15: "Set target 162 ... Set exp to only fire after exp gain is
  bought. Override previous behaviour. 24 is suitable. Buy just pick and exp
  buff upgrades in W2. Until 24 is bought. Then the cheap levels of the
  others can be bought. Implement the sell surplus system. Via a new setting
  in the contracts workflow, set the floor following part as disabled. To
  offset this, immediately before prestige set transmute bomb on"; then
  "also set the contract for plus sell price to be purchased. To 5 levels."
- Code: `features/econ.py` (per-run state); settings `EXP_GAIN_TARGET`,
  `SELL_SURPLUS`, `CONTRACT_FLOOR_FOLLOW`, `PRESTIGE_TRANSMUTER` (Floors
  section, registry); steps `exp_gain` and `sell_surplus`; conditions
  `exp_gain_pending`, `sell_surplus_on`, `contract_follow_on`,
  `prestige_transmuter_on`; `floors.econ_override` (Exp Bomb gate, World 1
  Transmuter) after the arbiter; `exp_autofire` `bomb` (forced bomb);
  `buy_rows` `@N` entries (Ore Sell Price `@5`, was `@unlock`); the run's
  deepest floor also from exact floor readings (the floor panel stops after
  World 1). New templates: Sell page Lock All / Unlock All / Quick Jump
  World 2 / ten `row_<ore>_tpl` labels, Upgrades `exp_gain_label_tpl`;
  glyph `images/digits/hud/9_box.png` (the level box "97" read as "07").
  Workflows: `craft_and_buy` (sell first, Exp Gain branch), `contracts_buy`,
  `prestige` (Transmuter first, Unlock All before Sell All). Details:
  AUTOPLAY "Gold economy".
- Verified: `tests/test_econ.py` (16: econ state, gate, Transmuter rule,
  deepest floor, the lock regression, frames for the level box, contract
  level, row labels locked/unlocked/after the quick jump, the whole
  `sell_surplus` step against live frames with mocked taps, workflow
  wiring); `test_autoplay`, `test_verified_taps`, `test_workflow_engine`,
  `test_registry`, `test_config_safety`, `test_challenges`, `test_arbiter`,
  `test_arbiter_cutover`, dashboard editor/condition tests pass; workflows
  load with warnings as errors. Lock All / Unlock All / quick jump / row
  lock tap tried by hand in game (bot paused, owner's Sandcasium lock
  restored). Not yet seen in a bot run.

### Event: v2.2.62 moved the ore field 70 px down (owner report)

- Owner: "the event resource workflow appears to have periods of
  inactivity after the game update." Visits since the update (18:23) took
  a median 25 s instead of 7 s and every one ended "2 still occupied (2
  after 6 holds)". Cause: v2.2.62 moved the "Seasonal (Christmas)" bar
  above the field, and the field outline moved from y 303-1187 to 373-1257.
  The fixed slot grid (rows from y 357) now sat 70 px above the ores: holds
  landed at the top edge of each ore, and the empty top row (it reads the
  bar's edge) got 6 escalating holds per slot (~17 s per visit).
- `features/event_collect.py`: `_sync_layout()` reads the field outline
  of each frame (y 373 v2.2.62, else y 303) and shifts the slot rows, lane
  sample, field border, field rect, outline and no-tap boxes; old saved
  frames keep the old layout. Risky slots (over mine HUD controls when the
  page closes) are now fixed screen rows from y ~1062 (v2.2.62: 1067, 1147,
  1227).
- Verified: `EventLayoutV2262Test` on two live v2.2.62 frames (every slot
  found is a visible ore: 3 of 3 and 7 of 7) and an old frame (unchanged),
  `test_autoplay`, `test_replay`, `test_detect_floor`, `test_star_catcher`,
  `test_drone_pause`. Live: the next visits after the restart.

### Gold economy data: HUD gold per minute, gold sold at prestige

- Problem: the owner wants a gold strategy (gold -> drone points and World 2
  upgrades, above all Exp Gain) and a new prestige target, but the bot
  recorded no gold at all.
- Change: `core.digit_reader.read_gold` reads the HUD gold balance (the XP
  text reader on (540,6,670,38); new glyph `images/digits/xp/e_gold.png`,
  because the gold "e" scored exactly 0.80 against the XP "e"). The level
  scan records `gold` with every XP reading (about once a minute,
  `temp/metrics.csv`). `read_metrics` gains kind `gold` (label `after_sell`
  also records `gold_from_sell`, against a `before_sell` value at most
  120 s old; `metrics.latest(..., max_age_s=)`), and the `prestige` workflow
  reads gold before and after Sell All and after the drone point exchange
  (`gold_before_sell`, `gold_after_sell`, `gold_from_sell`,
  `gold_after_exchange`). Validation and the workflow editor accept the kind.
- Verified: new tests read 3.74e9, 4.40e9, 1.33e9 and 170e6 from four saved
  frames and check the before/after difference and the stale guard
  (`AutofireAndXpTest`); `test_autoplay`, `test_registry`,
  `test_config_safety`, `test_challenges` and `test_dashboard_editors.cjs`
  pass; the workflow set loads with warnings as errors. Not yet seen live.
- Research behind it (Exp Gain, drone point price, World 2 row costs): see
  DEVELOPMENT_NOTES "Gold economy and Exp Gain".

### Contracts: Super Star Spawn no longer skipped as "hidden", so Base Game Speed unlocks (owner report)

- Owner: "Contracts workflow appears to not be finding base game speed."
  Live page 18:58: Base Game Speed shows "Need 1 of Previous Upgrade"; the
  row above, Super Star Spawn Rate, was 0/7 (125 contract points, 4594
  held). The log (17:45, 18:44, 18:54) had `super_star_spawn_tpl not shown
  (maxed, hidden)` then `base_game_speed locked`: the row was seen too low
  for its unlock check, one 350 px drag (it moves the list up to a screen)
  carried it under the header, and with Base Game Speed visible the
  `hidden_maxed` rule took it for a maxed row.
- `buy_rows`: an entry seen in an earlier frame is never counted as hidden;
  if it scrolled out of view the step drags back down (half distance), and
  an entry seen too low gets a half-length scroll up.
- Verified: new `test_row_scrolled_under_the_header_is_not_taken_for_hidden`
  on the live frame (`tests/data/contracts/contracts_super_star_gate.png`,
  shifted to reproduce the scroll), `test_autoplay`. Live: next
  `contracts_buy` run.

### Game updated to v2.2.62 (owner)

- Play Store showed an update; installed 18:23 (versionCode 2002062). The
  game came back on the mine at level 141 ("Progress saved by Play Games").
- Patch notes (official site; the wiki stops at 2.2.61): see the wiki table
  in DEVELOPMENT_NOTES. Relevant to the bot: the event Fight page now has
  a snowball button with an `Auto` toggle (green, on, at about (818,1114);
  frame `tests/data/event/event_fight_v2_2_62.png`) and the "Seasonal
  (Christmas)" snowflake stats row under the player/enemy bars. Fire/Use
  buttons need a press before a hold: the bot never holds them.
- Verified: after the update every workflow completed (event visits
  18:24/18:26, floor manager, contracts, auto prestige); the Event page
  opened by hand matched the notes. Prestige and the Sell/Drones pages on
  2.2.62 not yet seen.

### Veinmorpher from floor 19; star preference Virtual + Cloud (owner)

- Owner ~18:05: "Switch the min for veinseeker to 19 (virtual) and add
  virtual as a priority range." Local `user_settings.json` (backup
  `.bak-20261209-virtual-cloud`): `VEINMORPH_MIN_FLOOR` 31 -> **19**,
  `STAR_PREFER_ZONE` cloud -> **virtual+cloud**.
- Code: the star preference may now hold several ranges
  (`bomb_policy.prefer_ranges` / `in_prefer` / `prefer_text`);
  `STAR_PREFER_ZONE` gains the choice `virtual+cloud` (19-24 and 31-36).
  The star floor pick takes the deepest sign floor inside either zone (so
  Cloud before Virtual when both have one), and the Veinmorpher's
  below-excess firing applies inside either zone.
- Seen live after the 18:03 restart: event visits tap no snowflakes
  (18:04:16, 0 taps); Veinmorpher on auto-fire in excess on floor 50
  (1501 charges, 18:04:24).
- Verified: `test_veinmorph` (new `TwoZonePreferenceTest`), `test_arbiter`,
  `test_arbiter_cutover`, `test_autoplay`, `test_challenges`.

### Veinmorpher below floor 31 in excess; no snowflake taps (owner)

- Owner ~17:55: "Allow vein to fire < 31 when in excess. (But not above 60.
  Inefficient vs useless.)" `bomb_policy.veinmorph`: `VEINMORPH_MIN_FLOOR`
  (31) now limits only the below-excess (star preference) firing; in excess
  (`BOMB_EXCESS` 1500, down to 1400) the Veinmorpher fires on any floor up
  to `STAR_MAX_FLOOR` (60). Registry hint updated.
- Owner: "disable the section of the event clicking that clicks on
  snowflakes (100% autocollect now purchased)." New `event_collect` step
  option `snowflakes` (default true, validation, workflow editor field "Tap
  Snowflakes"); the built-in `event_collect` workflow sets it false, so a
  visit taps only the ores (no flake taps, no last look for flakes).
- Verified: `test_veinmorph` (excess below 31, hysteresis, preference still
  31+, never above 60; arbiter), `test_arbiter`, `test_arbiter_cutover`,
  `test_autoplay` (new `test_snowflakes_off_taps_no_flake`),
  `test_verified_taps`, `node --test tests/test_dashboard_editors.cjs`,
  workflow validation.

### Veinmorpher first when both it and Exp are in excess; Demonite challenge done (owner)

- Owner 17:45: "Ensure bomb policy makes full use of veinmorpher and exp
  bombs (priority vein if both in excess)." `bomb_policy.exp_over_vein`:
  Exp takes the auto-fire slot from the Veinmorpher only while the
  Veinmorpher is not in excess (`BOMB_EXCESS` 1500, down to 1400 once it
  fires); with both in excess the Veinmorpher fires (was: the fuller by
  `BOMB_EXCESS_RANGE`). Arbiter and legacy rule share it.
- Demonite challenge (Extreme Challenge 2, 666e6 Demonite Ore): the target
  saw the yellow dot at 17:34:49, released the floor and recorded the
  purchase; `challenge_claim` collected it at 17:34:59. The target entry
  stays in the workflow as done (temp/targets.json), so it never re-arms.
- Verified: `test_veinmorph` (rule cases updated), `test_arbiter`,
  `test_arbiter_cutover`, `test_autoplay`, `test_challenges`.

### Veinseeker suit; the golden clear swaps Midas instead of Frogger (owner)

- The owner bought the Veinseeker Suit (1.00e6 drone points; +14% vein
  spawn rate, fuel effect +50% Golden Vein Multi), the 5th tile of the
  Suits grid (x 786). The bot swapped it in for Frogger at 17:24 (Midas +
  Veinseeker equipped). Owner: Midas stays because its gold pays for the
  auto upgrades without a conditional sell step.
- `features/drone_suits.py`: `veinseeker` added to `SUITS`; setting
  `GRAINBOW_CHAIN_SUIT` gains the choice `veinseeker`.
- Local `user_settings.json` (backup `.bak-20261209-midas-swap`):
  `GRAINBOW_CHAIN_SUIT` frogger -> **midas**, `GRAINBOW_CHAIN_SUIT_RESTORE`
  off -> **on** (Midas goes back after each golden clear).
- First live run of the new prestige steps (17:20): Sell All arm and
  confirm, Drones pin, Upgrades tab, Max 0.79, Exchange 0.98, prestige
  confirmed 17:21:08, `floor_auto: switched on` 17:21:19; no tap retries.
- Verified: `test_drone_suits` on the two new live frames (Veinseeker
  owned, Midas + Veinseeker equipped) and a Midas/Chain swap test with
  restore on; `test_drone_pause`. A live golden clear with the Midas swap
  is still to be seen.

### Prestige: Sell All and drone points first, floor Auto last (owner)

- Problem: switching floor Auto on as the first prestige step (2026-12-08)
  started a floor climb that dropped the menu taps (16:04: tries 1 and 2
  lost). Owner: move it to the end, and sell all ore and buy drone points
  before the prestige.
- `prestige` now: main menu (6 tries x 3 s, verified by the Sell tile) ->
  Sell -> Sell All (arm, confirm; new template
  `menu/this_prestige/sell/sell_all_label_tpl`, tap 170 px right of the
  label) -> Drones pin -> Upgrades tab -> scroll up -> Max -> Exchange ->
  main menu (6 tries) -> Prestige as before -> close -> `floor_auto`.
  Every step between the Sell tile and the second menu open is optional.
- Seen in game 17:09: Sell All offered 19.1e9 gold with 3.7e9 in hand;
  Max/Exchange showed 4.40e9 gold -> +6143 drone points (1.35e6 held, all
  drone upgrades maxed).
- Verified: template scores on live frames (new `tests/data/prestige_prep`,
  `PrestigePrepTemplateTest`), workflow validation, tests
  `test_autoplay`, `test_verified_taps`, `test_challenges`. The first live
  prestige with the new steps is still to be watched.

### Screen viewers: bitrate measured, scrcpy client on neptune (owner)

- No bot code or settings changed; the bot was not restarted.
- Measured `obelisk-bot screen` (full 900x1600, 10 fps) for 60 s each at
  2 and 8 Mbit/s while the bot played. 2 -> 8 Mbit/s: emulator
  `media.swcodec` 19.9% -> 27.3% (of 400%), emulator busy 192% -> 206%,
  host qemu 188.5% -> 196.7%, scrcpy client 2.5% -> 6.2%; the game (~60%)
  and bot capture time (median 0.20 s, p90 0.22 s) unchanged. Two owner
  screenshots compared: at 2 Mbit/s, small and moving text (ore rate rows,
  bomb counts, red timer, `Auto`) smeared or vanished just after a scene
  change; 8 Mbit/s stayed legible. One frame each; image quality otherwise
  not measured.
- Correction: the 2026-12-06 note below ("the infra script now asks for
  800 px at 15 fps") is outdated; from 2026-12-07 `obelisk-bot screen` was
  full size at 10 fps and 2 Mbit/s (8 Mbit/s since today, below).
- New (infra repo, commits `b84504b`, `1e3d825`, `ef634f7`, `ae778fe`):
  `obelisk-screen` on neptune views and controls the emulator through an ssh
  tunnel to saturn's adb server at 8 Mbit/s; on saturn it uses the local adb
  server. `ae778fe` binds the tunnel to 127.0.0.1: the first version listened
  on all interfaces (neptune's ssh config has GatewayPorts yes for saturn),
  so saturn's adb server was reachable from the LAN through neptune while a
  window was open. See AUTOPLAY.md "Remote viewing". Verified: streams from
  neptune and on saturn; lsof shows the forwards on 127.0.0.1 only; saturn's
  adb server (up since 2026-11-13) and the bot stayed connected. The owner
  reports the neptune view looks better.
- 8 Mbit/s everywhere (owner, after seeing the neptune view): infra `3dfacc4`
  sets `obelisk-bot screen` to `--video-bit-rate=8M`;
  `tools/ws-scrcpy/local-settings.patch` sets every ws-scrcpy player's
  default bitrate to 8388608 (was 2097152). Saturn's ws-scrcpy checkout
  matches the patch (`git apply -R --check`), `dist` rebuilt (all player
  defaults 8388608 in the bundle), service restarted, 200 on
  127.0.0.1:8000; old dist in `/tmp/ws-scrcpy-dist.bak-20261209`.
  `obelisk-bot screen` verified streaming at 8M; ws-scrcpy not yet watched
  in a browser (saved browser settings still override the defaults).

### Exp Bomb ahead of the Transmuter; BOMB_EXCESS 1500

- Owner 2026-12-09 ~13:15: bombs were boosted overall, so Exp, Plenty, Veinmorpher and Transmuter are
  all in surplus; "raise exp bomb priority over transmuter" (the Transmuter adds little ore: only its
  secondary chance of a Plenty proc applies) and "update excess to 1500, tracking growth" (so the
  excess mechanisms do not take over bulk handling).
- `bomb_policy.early_or_exp` (used by `wanted`, so arbiter and legacy): where "early" would put the
  Transmuter on auto-fire (the fuller early stock, or already applied), the Exp Bomb goes instead while
  it has charges (from BOMB_EXCESS_RANGE, once on down to 0). Plenty, contract holds, target farming and
  Grainbow hunting keep their rules. Arbiter cases "Transmuter fuller: Exp instead" etc.
- Local `config/user_settings.json` "bombs": `BOMB_EXCESS` 1050 (default) -> **1500** (backup
  `user_settings.json.bak-20261209-excess1500`). Affects every excess rule (Exp anywhere, Veinmorpher,
  rotation Basic/Chain clears, delve, Exp-over-Veinmorpher).

### Exp Bomb ahead of the Veinmorpher when Exp is in excess

- Watcher 13:00: `bombs.exp` sat at ~2200 (the cap) from 11:56 for over an hour while the Veinmorpher
  held the one auto-fire slot on the Cloud star floors (star preference; `STAR_EXP_MIN_FLOOR` 0 keeps
  Exp off while parked). The Veinmorpher was in excess too (1533 at 12:13): both stocks grow faster than
  one slot spends them, and Exp is the XP bomb (the run from 11:13 was still at level 146 at 12:56).
- `bomb_policy.exp_over_vein`: Exp in excess takes the slot from the Veinmorpher unless the Veinmorpher
  is in excess too and fuller; switching needs a lead of BOMB_EXCESS_RANGE. Used by the arbiter (live
  auto-fire, `ARBITER_AUTOFIRE` on) and the legacy rule. Tests in tests.test_veinmorph.
- The long run is also the Demonite challenge target (prestige held while farming floor 18, ~3-5 min
  per Plenty cycle) - intended.

### Upgrade buying back on (local config)

- Owner 2026-12-09 12:40: turn upgrade buying back on. Local `CRAFT_BUY_UPGRADES` false -> **true**
  (backup `user_settings.json.bak-20261209-upgrades-on`), restarted 12:40. With it the Chain bomb is
  back to its normal pause rules (`floors.chain_kept_running` is false again).

### Demonite challenge: farm only while Plenty has charges

- Owner 2026-12-09 ~09:40: "Switch to staying on this floor only when there are plenty charges."
- `targets.challenge_tick`: arms (floor 18, prestige held, Plenty auto-fire) at `min_charges` Plenty
  (300 on the step) and releases floor and prestige when Plenty reads 0; while waiting the normal cycle
  runs (climb, stars, prestige) and `saving()` banks the charges. A saved `_challenge_started` mark lets
  the yellow dot complete it after a pause or restart; a hold saved before a restart is dropped while
  Plenty is below the start. Tests in tests.test_challenges (15).

### Challenge target: farm Demonite until Extreme Challenge 2 completes

- Owner 2026-12-09: "Stay mining demonite until the challenge completes" (Extreme Challenge 2, "Mine
  666e6 Demonite Ore", 238e3 at 09:10), "a targeted upgrade that happens to be on another page".
- `target_upgrade` page **"challenge"** (`targets.challenge_tick`): no bomb bank and no row; arms at
  once, holds prestige, farms the best floor of `costs` (Demonite: 18, 50%) through the floor panel, and
  sets `state.target_ore` so the farm bomb is **Plenty** (ores; the Transmuter only while Plenty is
  empty; `bomb_policy.farm_bomb(ore=True)`, mirrored in the arbiter). Done (saved like a purchase,
  hold released) when the yellow dot shows on the menu button after arming; the challenge_ready
  watcher then collects the reward. New first step of `target_upgrade`: "Challenge: 666e6 Demonite
  Ore". Validation and the editor accept the page; `row_template` is optional.
- Verified: tests.test_challenges (13), test_targets, test_arbiter, autoplay and the workflow suites.
- Live: armed after the 09:11 restart, floor 18 from 09:12:15, `prestige_check: held - targeted upgrade
  Challenge: 666e6 Demonite Ore`. Progress 238e3 (09:10) -> 25.9e6 (09:32), ~1.3e6/min, ~8 h left.
  Plenty runs dry (69 left at 09:31): auto-fire alternates Plenty (when charged) / Transmuter (Plenty 0)
  every minute. Whether Transmuter hits count as mined ore is unknown.

### Challenge claim: passive watcher + helper workflow

- Owner 2026-12-09: the yellow dot on the menu button (and the Challenges tile) means the challenge is
  ready; set up a mechanism that marks it complete, checking passively on the mine frames.
- New `features/challenges.py` (watcher `challenge_ready`, registered with the Stars worker's
  watchers; yellow-pixel count in the dot box) triggering the new helper workflow `challenge_claim`
  (menu -> Challenges -> Complete Challenge, optional, up to two taps -> close). New templates
  `menu/permanent/challenges_label_tpl`, `menu/permanent/challenges/complete_challenge_tpl`,
  `hud/menu_dot_tpl` (reference only); frames in `tests/data/challenges/`.
- Verified: tests.test_challenges (8) plus verified_taps, workflow_safety, config_safety, autoplay,
  watchers, star_catcher, workflow_engine. `test_watch_display.test_check_steps_report_hits` fails on
  the unchanged commit too (pre-existing, KeyError 'last_hit').
- Live 08:33 (restart 08:32:41): watcher hit -> trigger -> Challenges tile (label 0.997) -> Complete
  Challenge tapped once (score 0.855) -> button gone on the second check (0.171) -> menu closed; the dot
  is gone. One tap is enough. Threshold lowered 0.85 -> 0.7 (the button animates; others <= 0.17).

### Chain stays unpaused while upgrade buying is off; Veinmorpher target back to Cloud

- Owner 2026-12-09: keep the Chain bomb unpaused for the no-upgrades challenge; any check that pauses it
  tests the same flag. `floors.chain_kept_running()` (= not `CRAFT_BUY_UPGRADES`): `manage_autofire`
  wants Chain "running" on every floor, guessed floors included; the shadow arbiter mirrors it through
  belief `cfg.chain_kept_running`. The legacy `manage_autofire` is the only Chain pauser
  (`drone_pause.fix_toggles` is called only from there). Tests:
  `test_chain_stays_running_while_upgrade_buying_is_off`, arbiter cases "upgrades off: ..." (196 OK).
- Owner 2026-12-09: the Deepsea vein challenge is done; local `STAR_PREFER_ZONE` deepsea -> **cloud**,
  `VEINMORPH_MIN_FLOOR` 43 -> **31**. Backup `user_settings.json.bak-20261209-cloud-again`.
- Live 07:14 (restart 06:59): Chain toggle reads running on star floor 36; star floor 36 with
  `prefer 31-36: STAR_PREFER_ZONE cloud`.

### Upgrade buying off for the "reach floor 46 without upgrades" challenge (local config)

- Owner 2026-12-09: turn off the buying of upgrades again to complete the next challenge (reach 46
  without upgrades). Local `CRAFT_BUY_UPGRADES` true -> **false** (craft_and_buy only crafts);
  `level_up_early_game` (the other Upgrades buyer) never runs. Backup
  `user_settings.json.bak-20261209-noupgrades`; edited and restarted 06:48 (the run from the 06:33
  prestige had bought upgrades at 06:44). Verified: craft_and_buy 06:53 and 06:58 skip the buy branch.
- The current run already bought upgrades, so the challenge can only count from the next prestige
  (assumed, like the floor-1 challenges). Turn the setting back on when the challenge is done.

### Veinmorpher target: Deepsea (local config)

- Owner 2026-12-09: move the vein bomb (Veinmorpher) target to the Deepsea veins.
- Local `config/user_settings.json` "floors": `STAR_PREFER_ZONE` cloud -> **deepsea** (star floors 43-48
  first), `VEINMORPH_MIN_FLOOR` 31 -> **43** (no Veinmorpher auto-fire above Deepsea). Backup
  `user_settings.json.bak-20261209-deepsea`. Edited 04:12, live after the restart at 04:47 (verified: `prefer 43-48`).
- Unverified live: the first parking on a Deepsea star floor (`prefer 43-48: STAR_PREFER_ZONE deepsea`).

### Prestige: more tries for the main-menu tap

- Watcher 02:00: the prestige failed its first attempt on 3 runs in a row (00:08, 00:47, 01:38; also
  2026-12-08 17:06/17:08): "click_template 'menu/main_menu_tpl': tap not taken after 2 attempt(s)",
  then step 3 aborts; the next attempt 1-2 min later succeeded, so no run was lost.
- Cause (incident 20261209_013835390): the prestige started while the run climbed back to the hold floor
  with Auto on (floor 39 -> 50 in ~6 s, a floor about every 0.5 s); the game drops taps while floors load.
  The new `floor_auto` step was not involved (it found Auto already on).
- Change: `_menu_open(..., retries=N)`; the prestige uses 4 retries (5 tries x 2 s, ~12 s). Other
  workflows keep 1. Test `test_prestige_menu_tap_outlasts_a_floor_climb`.
- Verified: tests.test_verified_taps, test_workflow_safety, test_config_safety, test_autoplay (181 OK).
- Live 03:19 (with 5 tries): `floor_auto` had just switched Auto on after a contract moved the run to
  floor 36; the climb to 54 dropped taps for ~12 s and only the 5th try worked. Widened to 6 tries x 3 s
  (~18 s) in the follow-up commit; so `floor_auto` does cause a climb when a contract floor is active.

## 2026-12-08

### Max-damage estimate without prestiging (docs only)

- Owner 2026-12-08: use a damage calculator to predict this build's pickaxe damage if it stopped
  prestiging and bought all upgrades and contracts, with the item-box buffs and with the event Golden
  Hamburger (3x). Used the Obelisk Ledger (wiki External Resources) with a fresh stats export (bot paused,
  menus read only, nothing bought). Results and inputs in DEVELOPMENT_NOTES "Max-damage estimate".
- Unverified: the x1.47 gap between the ledger and the in-game damage; the Golden Hamburger factor is the
  owner's 3x, not measured; fight time with the hamburger (ledger cannot toggle it below Obelisk 37).

### Gem spending survey (docs only)

- Owner 2026-12-08: research where to spend gems next (pets, skins and quests, the next pickaxe damage
  skill, card gilds). Read Pets/Skins/Quests, Skill-Tree, Store, Cards and Construct in game (bot paused,
  no purchases; resumed) and the wiki Gem Spending Guide, Pets, Skins, Skill-Tree, Cards and Store.
- Recorded the state in DEVELOPMENT_NOTES "Gem spending state". Recommendation given to the owner:
  skill points for "Wait My Ultra Crits Can Crit?" first, then the Crab quest skin, then the Freebie card gild;
  save for platinum statues (Obelisk 35).
- Unverified: card gild gem costs (wiki only), whether skill bits convert to points, Totem unlock.

### Archaeology build for Minos: optimizer run on the account (docs only)

- Owner 2026-12-08: use the IoM Arch Optimizer and the account's data to pick the best setup for the
  Minos idol and decide whether to save banked seconds.
- Read the Archaeology screens in game (bot paused via `g.sh pause`, no purchases or respec; resumed),
  drove the optimizer's Python engine from `~/scratch/arch/sim/` on saturn; full grid of all 35,915
  splits of 28 points. Best: Str 11 / Agi 6 / Per 7 / Luck 4, 0.0421 rare/min vs 0.0215 now (x1.96).
  Verified the idol cost (`0.005 L^2 + 0.085 L + 0.91`, L = fragment-bought idols of the tier; the
  wiki formula is wrong) and the random idol pick per tier. Verdict: respec, then spend the 6,822 banked
  seconds; save them only before a big multiplier (Fragment Gain gem upgrade, card gilds).
- Recorded in [ARCHAEOLOGY.md](ARCHAEOLOGY.md). Engine matched in-game damage and stamina; the build's
  yield is simulated, not yet measured in game. Respec not applied (owner's call).
- Follow-up: simulated the Archaeology gem upgrades (table in ARCHAEOLOGY.md): Fragment Gain 10 = +14% rare
  for 6,285 gems; not worth it for Minos (saves under half a day), gems stay on Construct.
- Follow-up: fragment upgrade packages (table in ARCHAEOLOGY.md): Flat Damage to 25 (100 common) = +5.2% rare
  and frees 2 Str; rare upgrades wait until Minos 5 (best payback 4.5 days).
- 2026-12-09 re-run at level 30 from the owner's screens: best Str 8 / Agi 6 / Per 8 / Luck 8 (+5% rare vs
  9/6/9/6); engine fix: pet skins not owned (rows 5-7 = -1), which removed a uniform +3% fragment error.

### Archaeology research notes (docs only)

- Owner 2026-12-08 asked how to get the Minos idol upgrade and whether Strength or Luck is better for
  early idol fragment farming, given the flat damage upgrades and the "pause" advice.
- New [ARCHAEOLOGY.md](ARCHAEOLOGY.md) (linked from AGENTS.md and the wiki table in
  DEVELOPMENT_NOTES.md): Minos requirements and idol cost curve, early block stats, skill and flat
  damage upgrade tables, the wiki's build advice with marked inferences, and the pausing advice.
- Verified: wiki pages read via the MediaWiki API; links checked. Nothing verified in game; the bot does
  not automate Archaeology.

### Star chasing follows the star generation buff; it beats the climb, the hold and delving

- Owner 2026-12-08: base star chasing on the increased star generation buff (telescope icon), not
  Auto-catch, and let that buff take precedence over delving. Founder packs give both buffs and
  Auto-catch lasts longer, so Auto-catch kept the miner parked after the extra stars had stopped.
- `features/floors.py`: new `star_buff()` (template `images/workflows/hud/star_gen_buff_tpl.png`,
  ROI (0,600,150,1000), threshold 0.8; buff frames incl. menu-dimmed ones score 0.83-1.0, 3700+
  incident/debug frames without it <= 0.6). All buff rules in `manage_star_floor` use it.
  In prestige runs (progression mode) `_star_buff_park` now parks on the deepest star floor reached
  (>= 19, preferred zone first) while the buff runs, ahead of the climb and the hold on
  STAR_CHASE_FROM_FLOOR; two checks without the buff end it (`[FLOORS] star buff ended -> back to the
  climb / hold floor`), then the hold moves back or floor Auto resumes the climb. The star-floor hold
  also blocks Deep Delve jumps (`delve_active` needs a free floor).
- Verified: new tests (climb parks and resumes, hold left and regained, template on the two real
  frames); test_autoplay, test_arbiter, test_arbiter_cutover, test_targets, the floor/star/vein test
  files and test_workflow_engine pass. Live: not yet seen with the buff.

### Sandcasium done: back to hold 54, prestige at 149

- Owner 2026-12-08 ~17:10: "Finished sand" (it was Challenge 46, "Mine 5.00e6 Sandcasium Ore",
  8.48e6 reached; reward 10 Challenge Coins). `floors.STAR_CHASE_FROM_FLOOR` 49 -> 54 and
  `floors.PRESTIGE_TARGET_LEVEL` 143 -> 149 (`tools/prestige_target.py --hold 54` re-run: best 149 at
  49.5 min, PP/h index 3.32e3; the 152 used before was a little past the optimum). Backup
  `config/user_settings.json.bak-20261208-sand-done`.
- The prestige at level 144 (17:06-17:09) aborted twice while the owner was playing unpaused (the
  Challenges page, then the item bag over a Founder drop: Prestige / Confirm not found), then went
  through at 17:09:17; the new `floor_auto` step logged "switched on" before it. The restart came
  after it completed.

### Sandcasium: hold floor 49, prestige at 143; upgrade buying back on

- Owner 2026-12-08: the challenge is done, upgrades back on (`floors.CRAFT_BUY_UPGRADES` = true,
  backup `config/user_settings.json.bak-20261208-craftbuy-on`). Next goal: mine Sandcasium.
- Sandcasium only drops on floors 49 (80%, Clamite 20%) and 50 (50/50) (`features/ore_map.py`), and
  49 still insta-clears, so prestige runs now hold 49: `floors.STAR_CHASE_FROM_FLOOR` 54 -> 49.
  `tools/prestige_target.py --base-dir ~/repos/Idle-Obelisk-Miner-Bot`: hold 49 best level 143
  (33.7 min to it, PP/h index 2.94e3), hold 54 best 149 (3.32e3; the 152 in use was a little past it).
  So `floors.PRESTIGE_TARGET_LEVEL` 152 -> 143 (152 on floor 49 would take ~4 h). Cost: ~10% PP/h
  while farming Sandcasium. Backup `config/user_settings.json.bak-20261208-sandcasium`.
- To undo after the Sandcasium goal: STAR_CHASE_FROM_FLOOR 54, PRESTIGE_TARGET_LEVEL 149 (re-run the
  tool first), restart.
- Verified: restart 16:51, `prestige_check: not due - target level 143 ... level 127`. Holding 49 not
  yet seen in this run.

### Setting CRAFT_BUY_UPGRADES: Craft + Buy without the Buy (off for a challenge)

- Owner 2026-12-08: a setting to switch off the Buy part of "Craft All + Buy All", off for now
  (upcoming challenge). New setting `CRAFT_BUY_UPGRADES` (WebUI section "Floor priority", default on)
  and workflow condition `upgrades_buy_on` / `upgrades_buy_off`. `craft_and_buy` keeps Craft All;
  opening the Upgrades page, Buy All (or the pickaxe taps while a target farms World 2) and the
  pickaxe level read now sit in an `if upgrades_buy_on` branch.
- Not touched: Smart Craft's own upgrade buying (`SMART_CRAFT_BUY_UPGRADES`; Smart Craft is off
  locally), the Contracts page (`contracts_buy`), the prestige PP upgrades and targeted upgrades.
- Local config: `config/user_settings.json` `floors.CRAFT_BUY_UPGRADES` = false (backup
  `config/user_settings.json.bak-20261208-craftbuy`).
- Verified: CraftBuySettingTest; test_autoplay, test_registry, test_workflow_engine,
  test_verified_taps, test_workflow_safety and all dashboard JS tests pass; workflow definitions load.
  Live: see the restart check below this entry's commit.

### Prestige switches floor Auto on first

- Owner 2026-12-08: the `prestige` helper now starts (after closing a leftover menu) with a new step
  type `floor_auto`, which switches the floor Auto toggle on before the Prestige menu opens. The new
  run then descends from floor 1 while the Prestige page is still buying PP upgrades, instead of
  waiting for the floor Auto guard (checks every 30 s) after the page closes.
- `floor_auto` (features/workflows.py) reads the toggle with `floor_auto._read` on a fresh frame,
  taps it when off and re-reads; a hidden toggle or a failed tap is logged (`[WF] floor_auto: ...`)
  and never fails the workflow. Validation and the dashboard workflow editor know the step.
- Verified: FloorAutoStepTest (off -> tap -> on, already on, hidden toggle, order in `prestige`);
  test_autoplay, test_verified_taps, test_workflow_safety, test_workflow_engine and the dashboard
  editor JS tests pass. Not yet seen in a live prestige.

### Bomb rotation: Chain after D20

- Owner 2026-12-08: Chain moves from the first step of `bomb_rotation_fire` to right after the
  `bomb_gem_chain` helper (Battery, Gem, Cherry, Battery, D20), so the Battery always goes first and
  spends any free Cherry charges. Chain was first since 2026-12-06 because runs that yielded to
  Grainbow restarted from the top; Grainbow is off for prestige runs.
- Condition unchanged (above the excess count, `"excess"`); Basic, Mega and Infinity still follow
  with `BOMB_EXCESS_CLEAR`.
- Verified: new test `test_chain_fires_after_the_gem_chain`; test_autoplay, test_drone_pause and
  test_workflow_engine pass. No local `user_workflows.json` override exists, so the built-in order is live
  after the restart. Not yet seen in the game log.

### Veinmorpher preference Cloud (Beach star unlocked)

- Owner ~14:50: the Beach upgrade is done; Veinmorpher priority back to
  Cloud. Local `STAR_PREFER_ZONE` beach -> cloud. Closes the open item of the
  Beach entry below.
- First hold-54 run (13:38-14:34): level 152 after 56.3 min, 1.2e6 base PP/h
  (best before ~9.6e5); 48 at 30.7 min, 54 at 47.2 min. Measured this run:
  Exp recharge ~12.7/min, net -66/min while firing; Veinmorpher recharge
  ~2.9/min, net -82/min (482 -> 95), so it fires a burst about every 35 min
  once drained. Exp rose 766 -> 1425 (the Veinmorpher held part of 49-54).
  The model (`tools/prestige_target`, arrival 47.2 min level 146, Exp 1669)
  prefers 154 at ~68 min, only ~2% better PP/h than 152 and driven by the
  surplus Exp; target kept at 152.

| Local file | Change |
|---|---|
| config/user_settings.json | `floors.STAR_PREFER_ZONE` cloud (backup .bak-20261208-cloud) |

### Veinmorpher preference back to Beach for now (2k Beach veins for a star)

- Owner ~13:50: Veinmorpher priority Beach for a while: about 2k more Beach
  veins unlock another star; after that switch to Cloud. Local
  `STAR_PREFER_ZONE` cloud -> beach (13:5x). Trade-off accepted: inside the
  preference (49-54, the climb and hold floors) the Veinmorpher takes the
  slot from 100 charges, ahead of Exp (~8x XP there), so runs level slower
  until the switch to Cloud.
- Open: switch `STAR_PREFER_ZONE` to cloud once the owner reports the star
  unlocked (the bot does not read the Beach vein count).

| Local file | Change |
|---|---|
| config/user_settings.json | `floors.STAR_PREFER_ZONE` beach (backup .bak-20261208-beach2k) |

### Docs: floor clear requirement and the account's multiplier

- Question: how many clears each floor needs, with and without buffs.
  Wiki (Floors, Stats/Prestige, Prestige, Skill-Tree, Pets, Skins, Construct):
  floor x 5 / 15 / 35 / 105 by world, times the Floor Clear Requirement
  multiplier, with its sources listed in the DEVELOPMENT_NOTES wiki table.
- The 2026-12-06 stats export has `floor_clear_requirement_multi` 0.36, so the
  real cost is about 1.8 x floor in World 1 and 5.4 x floor in World 2. Docs
  only, no code change.
- Unverified: the game's rounding, how the sources combine, and whether the
  clear counter under the floor button counts down (it read 3 on floor 18).
- Update: the owner read a requirement of 58 on floor 37, so the multiplier is
  now 0.315 (maxed Tier 2 artifact, 13 levels x Easy Progressor, inferred).
  The banner times give 0.80 s per clear (0.62-0.66 s in buffed runs), so the
  floor arrival times can be calculated offline. DEVELOPMENT_NOTES (Floors)
  lists the requirements, the cumulative clears and the arrival times. World 2
  rate not measured yet.

### Floor survey 49-54; prestige runs hold 54, target level 152

- Survey 13:20-13:35 with the owner's pause on (own taps: auto-fire to Exp,
  floor Auto on/off; the bot sends nothing while paused): XP/min 49 ~8e12
  with Exp (~1e12 with the Veinmorpher), 50-53 8.4-10e12, 54 1.0-1.3e13;
  level 140 -> 150 in 15 min. 54 still insta-clears (its rate is x1.5 of 49,
  as its XP per ore); owner: the slowdown starts at 55 (next range).
- Interim target 150 (unpause 13:37; prestige 13:38 at level 150 after 67
  min, 8.62e5 PP/h).
- Projection (`tools/prestige_target` simulate, 48 at ~28 min level ~140,
  48 -> 54 in ~15.5 min at ~9e12, hold 54 at 1.15e13 with Exp / 1e12
  without, Exp 17.5/min recharge, 48/min burn): arrive 54 at ~44 min level
  ~150, best level 152-153 at 49-53 min, PP/h index ~4270 vs ~3415 for a
  48 hold (+25%).
- Local settings: `STAR_CHASE_FROM_FLOOR` 54 (hold floor), `PRESTIGE_TARGET_LEVEL`
  152, `STAR_PREFER_ZONE` beach -> cloud: the Veinmorpher's preference zone
  (fires from 100 charges, ahead of Exp) was Beach 49-54, i.e. the new climb
  and hold floors, where Exp is worth ~8x; the owner lacks Cloud veins
  (31-36). In excess (>= 1050) the Veinmorpher still fires anywhere from 31.

| Local file | Change |
|---|---|
| config/user_settings.json | `floors.PRESTIGE_TARGET_LEVEL` 150 (13:37), then 152; `STAR_CHASE_FROM_FLOOR` 54; `STAR_PREFER_ZONE` cloud (backups .bak-20261208-target150, .bak-20261208-hold54) |

### ws-scrcpy viewer: full-size, low-frame-rate defaults (owner)

- The browser viewer on saturn:8000 fell back to 480 px / 512 kbit / 24 fps
  (upstream player defaults) on every refresh without saved settings, too
  small to read the game font. All six players' defaults are now bounds
  1600x1600, 10 fps, 2 Mbit/s, matching `obelisk-bot screen`. The
  ws-scrcpy checkout's diff (with the older localhost bind) is now in the
  repo as `tools/ws-scrcpy/local-settings.patch`; AUTOPLAY.md "Remote
  viewing" shows how to re-apply it.
- Verified: rebuilt `dist` bundle carries the new defaults (no 480/720
  defaults left), service restarted, 200 on 127.0.0.1:8000; the patch
  reverse-applies cleanly to saturn's checkout. Not yet confirmed by
  watching in a browser. Old dist backed up to
  `/tmp/ws-scrcpy-dist.bak-20261208` on saturn.

### HUD XP is cumulative (correction); prestige at a target level picked offline

- Correction: the HUD XP pair is cumulative within the run ("13.0e12 /
  14.6e12" at level 136, 13:05; "14.6e12" at 136 -> "17.6e12" at 137). One
  level costs ~1/6 of the second number. `tools/xp_rates.gain` and
  `run_tracker._gain` added a whole level cost per level-up between two
  readings, overstating XP/min ~15x across level-ups. Wrong as a result:
  "3.4e13 XP/min on 48", "49 is 17-57x slower" (same level and bomb: 49
  ~6e11, 47 ~5e11, 43 ~2e11; owner sees mostly instant clears on 49), and
  the live predictor's rate. The x1.2 per level and the 8% optimum hold.
  Exp on vs off at the same floor: 46 2.6e12 vs 43-47 2-5e11 (~5-10x).
- Fixed: both gains are the plain cumulative difference; the projection
  costs the next level threshold x 0.2 (then x1.2 per level); xp_rates
  fractional level from the cumulative pair; `--until`.
- Owner 13:15: real-time rates are unreliable with the bomb toggling; with
  one clear per tick below 49, pick the level offline and prestige there, so
  interruptions (manual play, star watching) do not matter. New setting
  `PRESTIGE_TARGET_LEVEL` (floors, 0 = the XP-bar rule): due once the level
  is reached (30 min without a level-up still prestiges). New read-only
  `tools/prestige_target.py`: measures the hold floor's XP/min with/without
  Exp, Exp recharge/burn and the arrival (minutes, level, XP, Exp stock),
  simulates the hold and prints the level with the best 1.084^L / minutes.
  First result (since 2026-12-07 21:18, 10 runs; no Exp-on sample on 47-49
  yet): arrival ~28 min at level ~140, base 6e11; with an assumed Exp rate
  of 2.6e12 -> 142, 4e12 -> 145. Interim local target 143.
- The 48 hold re-tapped 48 at 13:06:45 while the owner had moved to 49 by
  hand (automation was unpaused after a restart); the owner paused at
  13:06:53.
- Tests: test_target_level_ignores_the_rate; predictor/projection tests use
  cumulative XP.

| Local file | Change |
|---|---|
| config/user_settings.json | `floors.PRESTIGE_TARGET_LEVEL` 143 (backup .bak-20261208-target) |

### A closed bomb panel is opened to read the counts

- 12:42 (after a restart) to ~13:05 the bomb panel was closed (screenshot:
  floor 48 "Modifiers" box, cards at the bottom instead of the bomb bar).
  exp_autofire logged "floor or Exp charges unknown" every check for the
  whole run: with no counts and no remembered bomb the policy had no
  answer, and the panel was only ever opened to switch, so it was never
  opened. Auto-fire went unmanaged (run at level 134 after 30 min, XP/min
  2.7-4.4e12).
- floors.manage_autofire: a check that finds the panel closed taps the
  toggle once, re-reads and leaves it open (its normal state; log "[FLOORS]
  bomb panel was closed -> opened to read the counts").
- Tests: test_autoplay test_closed_bomb_panel_is_opened_to_read;
  test_arbiter_cutover test_stale_counts_are_unknown allows the toggle tap
  (still no switch on stale counts).

### Prestige by the XP bar (rule "xp"); Exp spending per floor

- Owner ~12:40: switch to the level-calculated prestige. `prestige_check`
  step `rule: "xp"` (auto_prestige): due when the next level is further away
  than ratio (0.08) x run time at the current XP rate
  (`run_tracker.predict_due`, rate from HUD readings under one auto-fire
  bomb, the last reading's age taken off); no final-stretch discount; the
  stall rule (plain 8% / 2 min) only while no rate is known; 30 min without a
  level-up still prestiges. The log adds the projected prestige level
  (`run_tracker.project`): at 3.4e13 XP/min on 48 from level 142 at 30 min
  that is ~147 after ~10 more min (2e13: ~143, 5e13: ~150; an earlier
  estimate of 145 ignored that T grows too).
- `tools/xp_rates.py --exp`: per run Exp charges spent per floor, minutes on
  48+, stock at start/end. Overnight: Exp recharges ~17.5/min (267->588,
  538->851, 760->1080 in 18 min without firing; was taken as 8), ~525 per
  30-min run, ~11 min of auto-fire; spent almost all on 43-47 (some on
  38-42 by the excess tier), 0-3.4 min per run on 48+.
- Tests: test_projection_at_a_fixed_rate,
  test_xp_rule_step_uses_the_prediction_and_falls_back_to_the_stall;
  test_after_world1_parks_for_the_rest_of_the_run now sets its own run time
  (it failed alone: it relied on run state left by earlier tests).

### Prestige runs hold floor 48; final stretch from the climb floor; level-up timing; contracts back on

- Overnight (22:46 -> 12:10, ~30 runs): good runs level 139-143 after
  25-32 min (8-9.5e5 base PP/h); a third ended at level 124-126 after
  18-20 min (~4e5). Example 11:51-12:10: floor 42 at 18.5 min, then
  "DUE - final stretch ... no level-up for 1.9 min (threshold 1.5 min)":
  the World 1 final stretch (5% / 90 s) fired at the start of the 43-48
  climb; the shadow XP predictor was not due in those runs. Exp (777
  charges, below excess) did not fire on 38-43 (tiers 0:44,excess:38), so
  XP/min there was ~1e12 against ~1e13 in the good runs.
- 22:11-22:46 run: insta-clear holds to 48 and breaks on 49 (XP/min
  3.4e13 -> 2e12 / 6e11, 17-57x slower; Chain paused, the Veinmorpher in
  the slot).
- Owner 2026-12-08: hold 48 (deeper later, after upgrades). Prestige runs
  (auto_prestige on) in progression mode now move to the climb floor
  (STAR_CHASE_FROM_FLOOR, local 48 again) once reached and hold it until the
  prestige (`floors._hold_floor`, log "prestige run: holding the climb floor
  48"; re-tapped only when the floor reading shows another floor), instead
  of following star floors. `final_stretch()` in prestige runs = climb floor
  reached (was World 1 cleared).
- run_tracker: a level-up dates from the first reading at the new level
  (the median of three saw it one scan late, so every stall was ~1 scan
  too long).
- contracts_buy was switched off (no toggle left in the rotated logs; the
  shipped default is on), so contracts bought nothing and the [RUN] contract
  figures were stale. Switched on again (wf_auto:contracts_buy, 12:24).
- Tests: test_autoplay test_prestige_run_holds_the_climb_floor,
  test_prestige_run_final_stretch_waits_for_the_climb_floor,
  test_levelup_dates_from_its_first_reading; floor/arbiter suites.

| Local file | Change |
|---|---|
| config/user_settings.json | `floors.STAR_CHASE_FROM_FLOOR` 60 -> 48 (backup .bak-20261208-hold48) |

## 2026-12-07

### Prestige runs: the Auto-catch buff no longer parks the progression climb

- Run 21:50-22:10: best level 118 after 20.0 min (78% of its own hindsight
  best). At 22:01 "Auto-catch active (climb) -> moved to star floor 27"
  took the miner from floor 32 to star floor 27 with floor Auto blocked
  until the stall rule prestiged (2.6 min without a level-up); the 20:45 run
  did the same (21:06, 21:13 on floor 22). The shadow XP predictor was not
  due at that stall ("next level in 0.2 min").
- `floors.prestige_runs()` (auto_prestige on): in progression mode
  (after_world1) the Auto-catch buff no longer parks during the climb
  ("Auto-catch running; climbing on (prestige run)"); star floors are
  followed from STAR_CHASE_FROM_FLOOR (60) as before, and contracts mode
  (buff_only) is unchanged. Owner reasoning applied: stars "as we go",
  progression first (same as Grainbow off).
- Test: test_autoplay test_prestige_run_climb_ignores_the_buff.

### Veinmorpher only from the Cloud zone (VEINMORPH_MIN_FLOOR)

- Owner ~22:10: set the Veinmorpher's minimum to Cloud; Cloud veins are
  short. Before, in excess (>= 1050) it fired on any floor up to
  STAR_MAX_FLOOR, e.g. floor 5 at 21:52 in a prestige run.
- New setting `VEINMORPH_MIN_FLOOR` (floors, default 0 = no minimum, WebUI
  via the registry); `bomb_policy.veinmorph(..., min_floor)` returns False
  below it, also in excess; legacy (floors.veinmorph_wanted) and arbiter
  (beliefs cfg veinmorph_min_floor) both pass it. Target vein farming
  (bomb_policy.vein_farm) is not limited.
- Tests: test_veinmorph test_min_floor_cloud,
  test_min_floor_setting_reaches_the_arbiter; test_arbiter, cutover,
  autoplay, config_safety, registry, node tests.

| Local file | Change |
|---|---|
| config/user_settings.json | `floors.VEINMORPH_MIN_FLOOR` 31 (backup .bak-20261207-veinmin) |

### Prestige predictor (shadow), floor XP table, climb to 60, Exp from 44

- Owner ~22:00: build the XP-bar prestige predictor and collect data; look
  up the XP-per-floor chart; measure how long progression takes and where
  insta-clear stops.
- Shadow predictor (`run_tracker.note_xp`, `xp_rate`, `predict_due`): XP/min
  from the HUD readings of the last 5 min under the current auto-fire bomb
  (a bomb switch starts a new window, so a dip from Exp running out or the
  Veinmorpher taking the slot is not taken for a plateau); due when the next
  level is further away than ratio x run time (exact discrete rule:
  finishing a level pays while r < 0.084 T). Logged each check as
  "[WF] prestige_check (shadow): ..."; the "[RUN] new run" summary adds when
  it was first due. It never acts.
- `ore_map.ORES` (wiki Ores page: HP, XP, modifier per ore) with
  floor_xp / floor_hp / floor_mods; `tools/xp_rates.py` now counts XP across
  level-ups (wiki XP formula), adds kills/min (XP/min / XP per ore; flat
  while floors insta-clear) and modifiers, and `--floors` (minutes to first
  reach each floor per run).
- 21:18 run: floors 1-42 in 17.6 min, then ~2.2 min per floor 43-48 (the x15
  World 2 clear requirement at ~300 clears/min, unchanged pace, so still
  insta-clear); XP/min still rising 9.4e12 -> 4.0e13 from 43 to 48; the run
  ended on the 5% final-stretch stall as 48 was reached, after which the
  star follower moved up to floor 40.
- Exp tiers -> `0:44,excess:38` (XP per ore rises from 44; Exp needs only
  ~5.5 min per run, so late and deep).
- Local: `floors.STAR_CHASE_FROM_FLOOR` 60 (was the default 48): progression
  keeps climbing to the end of Valley before following stars.
- Tests: test_autoplay (+ test_xp_predictor_knows_a_slow_level_at_its_start,
  test_xp_predictor_not_due_while_levels_are_quick).
- Unverified: where insta-clear stops (Valley 55-58 "Ultra crit+ only"
  first candidate); whether the predictor beats the stall rule (compare in
  the [RUN] lines).

| Local file | Change |
|---|---|
| config/user_settings.json | `floors.STAR_CHASE_FROM_FLOOR` 60 (backup .bak-20261207-chase60) |

### First clean prestige run; Exp tiers 0:38; XP requirement curve

- Run 21:18-21:50 (Grainbow off, floor state fixed): best level 141 after
  32.7 min, base PP/h 8.55e5 (previous run 108 / 33.5 min / 5.83e4).
  Floors 7 -> 39 in 16 min, then ~1 floor per 2 min to 48 (reached 1 min
  before prestige). XP/min (cumulative XP from the requirement curve) grew
  ~x4 per 2 min to floor 39, then plateaued at 1-2e13 from floor 43; level
  time 0.6 -> 2.0 min over the last levels. Prestige by the 5% final-stretch
  stall (the 8% rule would have waited to ~142-143 / 35 min).
- XP requirement (HUD xp_needed, 130 levels 34-173, stable across days):
  geometric, x1.200 per level, need(L) ~ 2.06e10 * 1.2^(L-100). PP grows
  x1.084 per level, so at a fixed XP/min PP per XP falls ~10% per level; the
  prestige point is set by where XP/min stops growing (the plateau).
- Exp: 1936 -> 891 on floors 39-48. Tiers 0:48,excess:38 would spend only
  the 1050-950 band in steady state (48 comes too late) -> `0:38` (any stock
  from 38, start at 100, down to 0).
- Verified: test_autoplay, test_arbiter, test_config_safety, node tests.

### Manual prestige reset the run but not the floor state

- 20:47: after the owner's manual prestige (20:15-20:45 pause) the floor
  manager still held the previous run's deepest floor (72), logged "floor
  48 reached, following stars" on floor 13 and parked on star floors 13-22
  for the whole run; the first auto-prestige came at level 108 after 33 min.
  Only the workflow's mark_prestige step reset floors/targets/detect_floor;
  run_tracker's level-drop path (manual prestige) did not.
- run_tracker.note_level now calls the new reset_features() after a
  confirmed level drop (same three resets; log "[RUN] per-run floor/target
  state reset (manual prestige (level drop))"). A single misread still
  resets nothing (median of three).
- Test: test_autoplay test_manual_prestige_resets_the_floor_state.

### Back to prestige runs: auto-prestige on, Grainbow off, Exp on deep floors

- Owner ~21:10: the last statue gild let the account clear an obelisk; that
  is the limit of current progression, so back to prestiging (veins and
  stars collected along the way). Exp bombs matter again; neither Exp nor
  the Veinmorpher may be wasted. Owner ~21:25: turn off the Grainbow pause
  strategy for prestige farming (resources are not a priority, it slows
  progression).
- Found: the Exp Bomb sat at the shared bomb cap (1934, with Mega and
  Infinity) since ~2026-12-05, so its whole recharge was lost. Cause: on
  floors <= BOMB_GRAINBOW_MAX_FLOOR (60) Grainbow hunting allowed only the
  Transmuter, and the Exp allowance (STAR_EXP_MIN_FLOOR) was 0 locally;
  floors >= 60 are Mega/Infinity floors. Measured from metrics.csv: Exp
  recharges ~8/min (12-03/04, below the cap), auto-fire nets ~-40/min, so
  Exp needs ~17% of the time on auto-fire to stay off the cap.
- `exp_autofire` default `exp_floor_tiers` 0:38,300:19,excess:1 ->
  0:48,excess:38 (any stock from floor 48, the progression climb floor; the
  excess from 38): the bank is spent on deep floors, where XP per charge is
  highest. The Veinmorpher keeps precedence on its vein floors (unchanged).
- Data collection: each level scan now also writes `xp_floor` (the floor,
  "" when unknown/stale) and each panel read `bombs.veinmorph` to
  temp/metrics.csv. New read-only `tools/xp_rates.py`: levels/min and XP/min
  per (level band, floor, auto-fire bomb), and `--runs` (time to each level
  mark per run). Old data is not comparable (XP/min on floor 39 rose 2.8e11
  -> 1e12 -> 4e13 over 12-03..12-07), so calibration needs fresh runs.
- Live actions (not in git): auto_prestige switched on (dashboard command
  wf_auto:auto_prestige); grainbow_fire switched off (wf_auto:grainbow_fire;
  with it off, hunting is False and the floor manager sets the drone pause
  mode off, so neither rainbow detector queues Grainbow); temp/targets.json
  "Gild Statue 9 (Enemite)": 1 (owner bought it; backup .bak-gild9).
- Verified: test_autoplay, test_arbiter, test_arbiter_cutover,
  test_veinmorph, test_config_safety, test_targets, node tests (46).
  Pre-existing failure, unrelated: test_watch_display
  test_check_steps_report_hits (KeyError 'last_hit', also without these
  changes). Unverified: XP per Exp charge by floor, the best prestige floor
  and level now; FLOOR_PRIORITY is "progression" (owner, ~20:45).

### Gild 9: missing row in World 3 (diagnosis and back-off)

- Watcher 21:00: after the owner's prestige during a pause (20:15-20:45),
  "Gild Statue 9 (Enemite)" logged "row not found" every ~6 min. A new
  full-page save (`temp/targets/missing_<name>.png`) showed the Statues tab
  reading only "Build World 3 Monument To Unlock (Ob42)" (lava World 3
  background, level 89, gems 373 after 2098 at 20:11). The World 2 gild row
  cannot appear there, so the template is not at fault.
- A missing row now backs off 30 min (`MISSING_ROW_BACKOFF_S`) instead of
  `check_every_s`, so Construct is not reopened every few minutes. Behavior
  otherwise unchanged (release, no prestige hold).
- Verified: tests/test_targets.py (47 OK); live page image 21:02:57.
  Unverified: whether the owner bought Gild 9 (gems dropped ~1725) and when
  the World 2 statues show again.

### Valley in the star hunting range

- Owner: add Valley to the accepted star hunting range. Local setting
  STAR_MAX_FLOOR 54 -> 60 (Valley 55-60; backup
  `config/user_settings.json.bak-20261207-valley`). This also lets the
  Veinmorpher fire on Valley floors (its rule uses STAR_MAX_FLOOR).
- Code: `ore_map.VEIN_ZONES` gains "valley" (55, 60); STAR_PREFER_ZONE
  choices and the workflow `veins` choices (validation + editor) gain Valley,
  plus Stone and Magma for the `veins` field. Fixes the workflow validation
  of the built-in defaults, broken since the Gild 7 step (`veins: 'Stone'`,
  test_config_safety).
- Verified: test_config_safety, test_targets, test_veinmorph, test_ore*,
  node tests.

### Targeted upgrades farm their short veins (Veinmorpher with the buffer)

- Owner: let the targeted build harvest the veins it needs, Veinmorpher on
  if available (usual threshold), on the last floor of the vein zone. Gild 8
  (14:50 crop) is short of Virtual veins 18357/33270 and gems 1648/1900;
  VR-Tin 7.40e9/3.81e9 is met. Before, a short veins cost released the target.
- `features/targets.py`: when the first cost (the step's `veins` zone) is
  short and the zone has a floor range, the target stays armed (prestige
  held) and farms the zone's last floor (Virtual 19-24 -> 24); bars that are
  still short are farmed first. A short gem cost no longer stops it; gems
  alone still release. A known vein farm skips the Plenty+Transmuter
  `min_charges` gate. New flag `state.target_veins` (zone while farming veins).
- `bomb_policy.vein_farm`, the arbiter and the legacy `manage_autofire`:
  while `target_veins` is set, the Veinmorpher goes on auto-fire whenever it
  has the standard buffer (`buffered`, BOMB_EXCESS_RANGE; once on, down to 0);
  otherwise the farm bomb (Transmuter/Plenty) as before. The farm pulse is
  skipped for vein farms.
- Verified: tests test_targets (vein farm floor, gate, release when veins
  met, bars first), test_veinmorph VeinFarmTest, test_arbiter,
  test_workflow*, test_drone_pause, test_autoplay, test_report, test_star*,
  node tests.
- Live 14:57 (first deploy, 4d64e3e): Gild 8 still released on its veins.
  Cause: `workflows._step_target_upgrade` never copied the step's `veins` into
  the target config, so neither vein farming nor the 2026-12-04 vein-zone star
  preference ever ran from the workflow. Fixed (passes `veins`; test
  `test_step_passes_its_vein_zone`).
- Unverified: vein yield per hour on floor 24 with the Veinmorpher; zones
  without a known range (Stone, Magma) are not farmed (wait as before).

### Targeted upgrade queue: statue Gilds 6-9

- Owner asked for a targeted build for the current and future statue gilds.
  Every queued target was bought (Gild 5 on 2026-12-07 ~07:48), so nothing
  aimed at the next gild.
- Added four `target_upgrade` steps from the wiki "Gilded Statue Costs" table
  (rows 3 and 5 matched the game): Gild 6 Atomic veins 19.66k + Radion-73
  1.82b (floor 41) + 1700 gems; Gild 7 Stone 25.55k + Copper 2.63b (floor 3) +
  1800; Gild 8 Virtual 33.22k + VR-Tin 3.82b (floor 19) + 1900; Gild 9 Atomic
  43.19k + Enemite 5.54b (floor 37) + 2000. `veins` sets the star-floor zone
  preference while the veins are short (Stone has no known range).
- Statue steps now queue strictly in order, even while an earlier one waits
  for veins or gems: the Statues page shows only the next gild, so a later
  step could have farmed the wrong bar and bought the earlier gild under its
  own name (`features/workflows.py` `_step_target_upgrade`).
- Verified: tests/test_targets.py (new: statue queue order, every gild bar
  has a farm floor), test_workflow*.py.
- Live 14:14-14:16: the game's next gild was already row 7 (Stone veins
  29704/25592 met, Copper 740e6/2.63e9 short, gems 3266/1800 met; crop
  `temp/targets/Gild_Statue_6__Radion_73__20261207_141446.png`), so Gild 6 had
  been bought outside the bot. Local change: `temp/targets.json` "Gild Statue 6
  (Radion-73)": 1 (backup `.bak-gild6`). Gild 7 then armed and moved to floor 3
  for Copper. Row 7 matches the wiki exactly.
- Unverified: costs of Gilds 8-9 in game (wiki only); a gild bought by hand
  shifts the step names by one (add it to `temp/targets.json`). While
  STAR_PREFER_ZONE is set (beach) it overrides the gild's vein preference.

### Grainbow runs put the Veinmorpher back on auto-fire

- Owner asked why floor delving made no progress overnight. In the
  veinmorph priority the bot was in star tracking ~75% of 00:43-07:58 (the
  Veinmorpher stayed in excess): its star floors (27-41) are inside the
  Grainbow hunting range, 240 Grainbow runs in 100 min each switched
  auto-fire off and put the Transmuter back, the Veinmorpher returned only
  at the next 60 s auto-fire check, so it fired a fraction of the time
  while the Battery rotation refilled it (1054-1262). Delving ran only in
  the short windows below the excess.
- `floors.grainbow_mark`: after a run (not a timeout, no target farming)
  the Veinmorpher goes back on auto-fire while it qualifies
  (`veinmorph_wanted` on the exact floor), judged on the bomb that was on
  before the run (so the excess hysteresis continues down to 950); else the
  Exp / Transmuter restore as before. The run also refreshes the
  Veinmorpher count from its panel frame. Owner: "That is the intended
  function."
- Tests: test_drone_pause (`test_veinmorpher_goes_back_on_after_a_run_while_it_qualifies`).

### Standard start buffer for bombs that fire while they have charges

- Owner: the Veinmorpher went on and off every minute on floor 54 as single
  charges refilled (23:56-00:00). Rule for all such cases: start only with
  a buffer, the same number as the excess hysteresis (`BOMB_EXCESS_RANGE`,
  100), then keep firing down to 0.
- `bomb_policy.buffered(count, on, buf)`, used by: the Veinmorpher inside
  the star preference (was: any charge), the Exp Bomb's start (was the
  constant `EXP_START_MIN` 100, now the setting), and Plenty / Transmuter
  during a Deep Delve (was: any charge). Excess-gated rules already had
  their hysteresis; Mega / Infinity -> Founders keeps its own resume buffer
  (`BOMB_DESTRUCT_MIN` x 3).
- Tests: test_veinmorph BufferTest and the arbiter case.

### Floor priority "veinmorph": stars in Veinmorpher excess, else delving

- Owner: delve floors while the Veinmorpher Bomb is not in excess, follow
  star floors while it is.
- New `FLOOR_PRIORITY` choice `veinmorph` (dashboard drop-down "Veinmorpher
  (stars in excess, else delve)"): `floors.active_priority()` resolves it to
  `stars` while the Veinmorpher count (read with the auto-fire check) is at
  `BOMB_EXCESS` (kept down to `BOMB_EXCESS` - `BOMB_EXCESS_RANGE`), else
  `contracts` (Deep Delve contract jumps; star floor only with the Auto-catch
  buff). An unread count keeps the last choice; a change logs
  `[FLOORS] floor priority veinmorph -> ...`. The star floor step, the
  `delve_active` condition and the progression climb check use the resolved
  mode. Deep Delve keeps its own gate (Plenty / Transmuter in excess).
- Leaving stars: the contracts mode releases the star floor after two checks
  without the Auto-catch buff (existing rule).
- Local setting: `FLOOR_PRIORITY` stars -> veinmorph (via the dashboard API).
- Tests: test_veinmorph (hysteresis, star step and Deep Delve follow it).
- Veinmorpher auto-fire slot template re-cut from the first live switch
  (2026-12-06 23:56, floor 54; frame `tests/data/bombs/autofire_slot_veinmorph_on.png`):
  1.00 on it, the panel-cut one scored 0.658 (below 0.7, the switch passed
  only through the unsure-read allowance). Live: four switches on floor 54
  23:56-00:00 with 1-3 charges each (it drained the stock there).

## 2026-12-06

### Local setting: STAR_MAX_FLOOR 48 -> 54 (Beach veins unlocked)

- `[TARGET] bought Unlock Beach Zone Veins (1/1)` at 22:45. The Beach zone
  (49-54) now has veins, so star floors and the Veinmorpher reach floor 54:
  `config/user_settings.json` floors `STAR_MAX_FLOOR` 54 (was 48; backup
  `user_settings.json.bak-20261206-beach`), restart 23:0x (pause kept).
  Owner then: `STAR_PREFER_ZONE` deepsea -> beach (49-54; backup
  `user_settings.json.bak-20261206-preferbeach`): star floors and the
  Veinmorpher below the excess count now prefer the Beach zone.

### Veinmorpher Bomb on auto-fire while it qualifies

- Owner: the Veinmorpher Bomb is unlocked (bomb panel row 1, sixth slot
  (591,1131), right of Founders; 1740 charges at the first look). Each fire
  rolls 10% "all ores to veins" and 10% "all veins golden" on the screen
  (wiki Bombs). Owner rules: on floors with unlocked veins any hit kills an
  ore, so the screen is always full; "if it is worth firing it is worth
  auto-firing": on auto-fire when it qualifies, off when it does not.
  Qualifies: floor read exactly and at most `STAR_MAX_FLOOR` (0 = no
  limit), with charges, and either in excess (`BOMB_EXCESS`, kept down to
  `BOMB_EXCESS` - `BOMB_EXCESS_RANGE`) or inside the star tracking
  preference (`STAR_PREFER_ZONE`, else the zone a waiting target is short
  of, else 19-24). It goes ahead of the other auto-fire choices and of
  Grainbow hunting (accepted: interferes a little); target farming keeps
  its bomb; on a guessed floor what is applied stays.
- `bomb_policy.veinmorph` (shared rule), the arbiter (`decide`, live with
  `ARBITER_AUTOFIRE` on) and legacy `manage_autofire` both use it;
  `floors.AF_BOMBS`/`AF_SLOT`/`AF_NAMES` know the bomb; its count is read
  with the other counts when the panel is open, only when its icon
  (`bomb_interface/veinmorph_bomb_tpl`, 1.00 on its slot, <= 0.40 elsewhere)
  is there. Auto-fire slot template `autofire_slot_veinmorph_tpl` is cut
  from the panel icon (provisional; other slot templates score <= 0.51 on
  it); a switch is accepted with an unsure slot read and saves
  `temp/veinmorph_autofire_slot.png` for cutting the real one.
- `floors.star_prefer()`: the star tracking preference, shared by the star
  floor step and the Veinmorpher.
- First version (same day, replaced before it ran: the bot was paused) was
  a 30 s workflow firing one charge per run.
- Tests: test_veinmorph (rule, arbiter, legacy, live panel frame
  `tests/data/bombs/panel_veinmorpher_1740.png`). Unverified live: the
  switch confirmation with the provisional slot template.

### Dashboard behind https://obelisk.wedrifid.dev (trusted proxy origins)

- Owner: the dashboard at https://obelisk.wedrifid.dev (Caddy on ceres,
  tailnet-only vhost, fleet page card). Caddy terminates TLS, so the bot saw
  plain http and its exact-origin check rejected the browser's https origin.
- `web/security.py`: `OBELISKBOT_TRUSTED_ORIGINS` (comma-separated exact
  origins) is accepted in addition to the server's own origin; the peer-IP
  restriction and the cross-site check are unchanged. The infra
  `obelisk-bot` script sets it to `https://obelisk.wedrifid.dev` (infra 1a361c4).
- Tests: test_dashboard_security (new `test_trusted_proxy_origins`).

### Chain suit: find the suit row per frame (panel moved up)

- Owner: the Chain Bomber suit was not being equipped. From ~18:00 every
  swap logged "Suits tab not reached": the Suits panel is now drawn ~200 px
  higher (row top y 197, was 398; frame `tests/data/drones/suits_panel_high_midas_only.png`,
  taken with the bot paused), so the fixed tile rows saw no equipped suit
  and `on_suits` rejected the page. Cause of the move not known (game layout
  state; it was stable 11:00-18:00).
- `drone_suits.row_top` finds the row from an equipped tile's white border
  (two lines 101 px apart in a tile's column band); tile taps and border
  checks use it. `_tap_until` keeps the row found before the taps (with no
  suit equipped the row cannot be found). The tiles' x and size are unchanged.
- Tests: test_drone_suits (new `test_panel_drawn_higher`), test_drone_pause,
  test_replay pass.

### Dashboard: floor priority drop-down (live), contracts mode

- Owner: switch to contract completion (star floor only with the star buff:
  `FLOOR_PRIORITY` "contracts", whose star step is buff_only), and a UI
  drop-down to choose the mode.
- New `GET/POST /api/floor_priority` (web/config_api.py): POST validates the
  mode against the registry choices, saves `floors.FLOOR_PRIORITY` in
  user_settings.json (atomic, other keys kept) and sets
  `settings.FLOOR_PRIORITY` in the running process. `floors.floor_priority()`
  reads it on every floor manager run, so no restart. The Controls card has a
  "Mode" drop-down (dashboard-status.js). The settings card field stays; a
  save there still needs a restart as before.
- Tests: `tests/test_floor_priority_api.py`; config/dashboard-related Python
  tests and Node (46) pass (tools/run_tests.sh, named files).

| Local setting (saturn, 2026-12-06) | Old | New |
|---|---|---|
| `floors.FLOOR_PRIORITY` | stars | contracts (via the new drop-down API) |

### tools/run_tests.sh: up to 7 threads, nice 19

- Owner: tests may use up to 7 cores at lower priority; named tests still
  preferred. Default `TEST_THREADS` 2 -> 7, and the run is under
  `taskpolicy -c utility` plus `nice -n 19`. macOS cannot pin a process to
  cores; the thread cap and priority are the limits.

### tools/run_tests.sh: test suite without slowing the emulator

- A plain full suite on saturn used all cores (cv2 threads = 10) and slowed
  the emulator: bot captures 0.18 -> 0.23 s during each run, scrcpy lag.
- `tools/run_tests.sh` runs unittest under `taskpolicy -c utility` (nice 19
  off macOS) with `cv2.setNumThreads(2)` (`TEST_THREADS`; the
  `OPENCV_FOR_THREADS_NUM` environment variable had no effect). Measured
  15:24: 93 s, captures 0.175 s during the run vs 0.173 s before.
  `TEST_CLAMP=background` (efficiency cores only) took 11 min, captures
  0.208 s: not worth it.
- Extra arguments go to unittest, e.g. `tools/run_tests.sh tests.test_drone_suits`.

### Dashboard screenshot viewer near-live

- The viewer served the newest of game_scr/freebie_scr/lootbug_scr/wf_scr;
  between workflows that was game_scr, captured every 15-45 s, and the page
  polled every 5 s. `SCREENSHOT_VIEWER_FILES` now also lists
  `star_stream_scr.png` (the Stars worker's ~0.3 s rolling frame) and the
  page polls every 1.5 s. No extra captures. A local
  `screenshot_viewer.SCREENSHOT_VIEWER_FILES` override would replace the list
  (none on saturn).
- Related (not in this repo): `obelisk-bot screen` (scrcpy) lagged and then
  sped up because the emulator's software H.264 encoder (media.swcodec)
  used 170% of the AVD's 400% CPU at full size; the infra script now asks
  for 800 px at 15 fps, 2 Mbit/s.
- Tests: full Python suite and Node (46) pass.

### Bomb rotation: Chain first

- Chain had not fired after bc50295: no rotation completed after the deploy.
  Today 1-5 runs per hour, about half "ended early" for `grainbow_fire`
  (30+ rainbows an hour); a yielded run restarts from the top and Chain was
  the last step. The Chain step now runs right after the Fire All mode check.
- Tests: full Python suite passes.

### Chain suit swap: poll for pages instead of fixed waits

- Live 2026-12-06: 14 of 128 menu-route swaps failed (mostly "Drones tile
  not found" after the fixed 0.8 s), and 3 of 45 after the Drones pin went
  in ("Suits tab not reached", "chain did not unequip"). `_open_suits` now
  polls fresh frames every 0.3 s (2 s for the Drones tile and page, 1.5 s
  for the Suits tab), and `_tap_until` waits up to 1.2 s for the border to
  change before a second tap (a second tap too early toggles it back).
- Tests: full Python suite passes. Live rate still to read from `[SUITS]` lines.

### Chain bomb back in the bomb rotation (above the excess count)

- Owner request: the Chain bomb fires again in `bomb_rotation_fire`, still
  only when its slot shows more than the excess count (`BOMB_EXCESS`, 1050;
  every bomb was at its 1693 cap at 13:55). Since 2026-12-04 Chain shared the
  `BOMB_EXCESS_CLEAR` switch (off) with Basic, Mega and Infinity, so it never
  fired. New `bomb_count_gt` value `"excess"`: the excess count without that
  switch (validation accepts it); only the Chain step uses it. Basic, Mega and
  Infinity are unchanged (off). Fire All spends every Chain charge.
- Tests: full Python suite passes; `ExcessClearSettingTest` covers `"excess"`.

### Page pins as shortcuts; snowflake taps re-aimed per tap

- Owner request: when the bottom bar's pins show the target page, tap the
  pin instead of main menu -> tile. New `features/pins.py` (templates
  `images/workflows/pins/{craft,upgrades,drones,sell}_pin_tpl.png` from
  live frames). The Chain suit swap opens Drones by its pin (one tap
  instead of two plus a wait); `craft_and_buy` opens Craft and Upgrades by
  their pins (an `if` step with the old route as `else_steps`).
- Snowflakes: each tap took ~0.2 s, so in a window with several flakes the
  later taps aimed where the flake was up to ~2 s before. `falling()` now
  also returns the fall speed (gold/blue fits via `moving_targets(detail=True)`),
  and `_tap_flakes` moves each aim down by speed x time since the aims were
  computed, skipping flakes predicted below the page or onto a HUD box.
  Flake taps press 40 ms (`FLAKE_TAP_MS`, was the default ~100 ms).
- Tests: full Python suite (951) and Node (46) pass; new
  `test_burst_taps_are_re_aimed_by_fall_speed`,
  `test_drones_pin_skips_the_main_menu` (fixture `tests/data/pins/`).
- Unverified live at commit time: that a 40 ms press registers on a flake
  (no tap has been confirmed by a "+N Snowflakes" text yet), and the pin
  routes (read `[WF:craft_and_buy] if-step` and `[GRAINBOW] ... Chain Bomber suit` lines).

### Docs: event_collect row, field cap 20, snowflake tap record

- `docs/AUTOPLAY.md`: the `event_collect` row still said 150 s and described
  hold mode first; it now gives the 60 s interval, the path/hold/HUD-row
  scheduling, the early exits and the snowflake catcher. The event section
  notes the field cap of 20 (owner, player menu dropdown).
- `docs/DEVELOPMENT_NOTES.md`: snowflake taps counted from the logs (803
  purple, 63 gold, 0 rainbow in 433 visits); no real rainbow flake seen yet.
- Docs only; no code change.

### Chain suit: leave the slot free (GRAINBOW_CHAIN_SUIT_RESTORE)

- Owner 2026-12-06 ~12:10: do not put Frogger back; at this rate of rainbow
  floors it is not worth it. The slot stays free (1/2) so the Chain Bomber
  goes on at once.
- New setting `GRAINBOW_CHAIN_SUIT_RESTORE` (floors, on/off, default on).
  Off: after the clear only the Chain Bomber is unequipped. `swap()` uses a
  free slot without unequipping anything, so the first run frees Frogger and
  later runs need two taps fewer each way. Log: "Chain Bomber suit off (slot
  left free)".
- Test: test_no_restore_leaves_the_slot_free.

| Local file | Change |
|---|---|
| config/user_settings.json | `floors.GRAINBOW_CHAIN_SUIT_RESTORE` "off" (backup .bak-20261206-norestore) |

### Golden floors are 100%: Chain suit back on, Exp allowance off (local settings)

- Stats export 12:00 (method in DEVELOPMENT_NOTES.md): golden_floor_chance
  100, so every rainbow floor is a Golden Rainbow (x51 x 12.81). The 27
  Chain suit swaps of 11:28-11:45 were all legitimate.
- Exp on auto-fire ignores the drone pause: 0 of 23 Grainbow runs with Exp
  firing still found the paused rainbow, 49 of 99 otherwise.
- Owner 12:05: swap both.

| Local file | Change |
|---|---|
| config/user_settings.json | `floors.STAR_EXP_MIN_FLOOR` 0 (Exp allowance off), `floors.GRAINBOW_CHAIN_SUIT` "frogger" (backup .bak-20261206-expoff) |

### Chain Bomber suit for golden rainbow clears (GRAINBOW_CHAIN_SUIT)

- Owner 2026-12-06 ~11:20: in the rainbow bomb response, equip the Chain
  Bomber drone suit (fuel effect +100% Golden Floor Multiplier) before Plenty
  fires, clear, then unequip; it replaces the Frogger suit. Only on golden
  floors: the fuel is expensive to run constantly.
- Learned live with the bot paused 11:21:33-11:23:12 (own taps: Main menu ->
  Drones -> Frogger off, Chain on, Chain off, Frogger on, Fuel tab, close).
  Facts in DEVELOPMENT_NOTES.md (Drones). The inherited
  `change_drone_one/two` workflows' suit templates fail on "Capped!" tiles
  (0.42), so tiles are found by fixed place and read by their white border.
- New `features/drone_suits.py`: `equipped()`, `on_suits()` (new template
  menu/permanent/drones/nav/suit_slots_header_tpl.png), `swap()` with a
  read after every tap, `chain_on()` / `chain_off()`, back to the mine with
  `ui_nav.back_to_mine`.
- `grainbow_mark`: when the run's first frame labels the floor golden
  (G.Rainbow mode, rainbow still there) and `GRAINBOW_CHAIN_SUIT` names a
  suit: Transmuter shot, suit swap, Plenty re-selected (the bomb panel stays
  open across the menu), Plenty fires; after the after-shots the replaced
  suit goes back. A failed swap back leaves `state.chain_suit_on` set and the
  next run retries. If the swap does not return to the mine the run stops.
- New setting `GRAINBOW_CHAIN_SUIT` (floors section; off / frogger / midas /
  bombbear, default off).
- Tests: tests/test_drone_suits.py (borders, page check, setting, swap on
  saved frames), test_golden_floor_clears_with_the_chain_suit.
- Live 11:28-11:45: 27 golden runs swapped on and back, no failure. The
  run takes ~9.3 s instead of ~3.5 s. Whether the pause survives the menu
  trip could not be read from the saved stages (Plenty clears these floors
  within 0.6 s either way), so the frame read on the return to the mine is
  now kept as stage "2b_suit_on" and the log says "(rainbow still there)"
  or "(rainbow gone after the menu: pause ended?)".

| Local file | Change |
|---|---|
| config/user_settings.json | `floors.GRAINBOW_CHAIN_SUIT` "frogger" (backup .bak-20261206-chainsuit) |

### Golden Rainbow samples (G.Rainbow pause mode)

- Owner 2026-12-06 ~10:30: collect tagged Golden Rainbow samples for a later
  visual detector (needed for the next feature: equip the Chain bomb skin
  for the clear). Gold pixel counts do not separate the kinds: all 65 saved
  rainbow detect frames had 9-10k gold px (the sparkles include gold).
- The game is the label: in the "Drones Paused on G.Rainbow Floors" mode
  only a golden floor waits for the bombs; a plain rainbow floor is cleared
  by the drones within about a second. The run's first frame (already read
  for the bomb panel) comes after the stream's three rainbow frames, so a
  rainbow still on it = paused = "golden", gone = "cleared". No extra frame
  or wait (owner: do not slow the run).
- First version (c4adaa5) used a motion probe (two extra frames 0.3 s apart,
  at most `BOMB_GRAINBOW_FROZEN_PX` = frozen). Wrong on Deepsea (43-48):
  rising bubbles change about 6k px over 0.3 s on a frozen field, so 24
  paused floors were labelled plain. Replaced; the saved samples were
  re-filed by the first-frame rule (29 golden, 10 cleared by 11:10).
- The instance's shots (detect, Transmuter, Plenty, after) are copied to
  temp/rainbow_samples/golden or /cleared (600 files each, not rotated with
  temp/grainbow), metric `rainbow_sample` "floor|label", log
  "[GRAINBOW] sample: golden (rainbow still on the first frame: paused ...)".
- Open: about as many floors pause in G.Rainbow mode as did in Rainbow mode
  (29 in ~40 min vs 15 in 13 min). Either this account's rainbow floors are
  mostly golden, or the mode does not filter as its name says. Owner to
  check a sample.
- Tests: golden, cleared and no-sample (Rainbow mode) cases in
  tests/test_drone_pause.py; the replay test keeps one read before the
  first tap.

| Local file | Change |
|---|---|
| config/user_settings.json | `bombs.BOMB_GRAINBOW_PAUSE_MODE` "rainbow" -> "grainbow" (backup .bak-20261206-goldenmode) |

### Exp in excess spent while star hunting (STAR_EXP_MIN_FLOOR)

- Owner 2026-12-06 ~10:00: allow Exp charges in excess (`BOMB_EXCESS`, down to
  `BOMB_EXCESS` - `BOMB_EXCESS_RANGE`) to be spent while star hunting, from
  floor 25 (a setting, to raise once deeper floors are the norm).
- Before: on a star floor inside the Grainbow range (`BOMB_GRAINBOW_MAX_FLOOR`
  60 locally, so every star floor) the hunting rule replaced the bomb policy's
  choice with the Transmuter or nothing. Journal 10:01: "bomb policy: exp (Exp
  1677 ...)" then "hunting: auto-fire transmuter".
- New setting `STAR_EXP_MIN_FLOOR` (floors section, default 25, 0 =
  never). New pure rule `bomb_policy.star_exp()`: parked on a star floor, an
  exact floor at or deeper than that floor, and the Exp count at the excess count
  means Exp on auto-fire, also while Grainbow hunting. Wired into the arbiter
  (cfg `star_exp_min_floor` from beliefs.config_belief) and the legacy
  shadow (`floors.star_exp()`).
- Rainbow floor pattern: `grainbow_mark` already stops whatever is on
  auto-fire before its Transmuter + Plenty shots. At the end it now puts the
  Exp Bomb back on (instead of the Transmuter) when the rule still holds
  (log: "Exp Bomb back on auto-fire (star floor, excess)").
- Trade-off (owner rule 2026-12-04): auto-fire cannot stop in time for a
  Golden Rainbow floor, so some of its rocks can break under Exp before the
  Grainbow run takes over. Watch the `grainbow` metric outcomes on star floors.
- Tests: six arbiter cases (excess, hysteresis, short, below the floor,
  setting 0, not parked) and the Grainbow put-back
  (test_exp_in_excess_on_a_star_floor_goes_back_on_after_a_run).

### XP reader: engineering notation

- The `xp` metric stopped on 2026-12-04 13:46 at 970t: the reader knew the
  units k/m/b/t only, and the next unit has no template. The owner switched
  the game to engineering notation (HUD "4.94e15/5.01e15").
- New xp-font template images/digits/xp/e.png (13x8), and
  `digit_reader.parse_amount` reads "<mantissa>e<exponent>". The letter units
  still work. Fixture tests/data/metrics/xp_4.94e15.png; tests test_xp_text,
  test_parse_amount.
- Other readers: bomb counts, gems, pickaxe levels and floor numbers read
  plain integers (bomb counts up to 1677 still read correctly after the
  switch); no other reader parses units.

### Floor 1: the greyed up arrow counts as the mine HUD

- 2026-12-06 09:30, floor 1 challenge: a rainbow floor stayed frozen (drones
  paused, no Grainbow). On floor 1 the HUD's up arrow is greyed out (there is
  no floor above). `floors.on_mine` matched only the red arrow (score 0.836 <
  0.85), so the star stream saw "not on the mine" and never noticed the
  rainbow. exp_autofire, floor_confirm and target_upgrade skipped with "mine
  HUD not visible".
- New template images/workflows/hud/floor_up_arrow_top_tpl.png (`HUD_UP_TOP`),
  accepted by `on_mine` and `ui_nav.PAGES`. Fixture
  tests/data/floors/mine_floor1_rainbow_paused.png. Test:
  test_floor_1_greyed_up_arrow_is_the_mine (and the floor panel is still not
  the mine).

### Challenge "1000 stone veins without leaving floor 1" (local settings)

- Owner 2026-12-06 ~09:22. Local changes:
  - `floors.FLOOR_PRIORITY` "leveling": no star floors, no contract jumps.
  - `smart_craft.FLOOR_AUTO_GUARD` false: floor Auto stays off.
  - Workflows `target_upgrade` and `contracts_delve` switched off on the
    dashboard (temp/workflow_auto.json): target farming moves floors.
- With the bot paused, the miner was moved by hand from floor 39 to floor 1
  (Floor Select needs `input swipe` hold taps; `input tap` did nothing).
  Picking a floor switched floor Auto off.
- Side effect: floor 39 was a drone-paused rainbow floor when the bot was
  paused. The owner fired Grainbow by hand at 09:28:01 (logged as floor None,
  cleared by Plenty).
- Aborted 09:38 (owner): the challenge means "without having left floor 1
  since the prestige", so it needs a prestige first (not wanted). Restored at
  09:39: FLOOR_PRIORITY "stars", the `smart_craft.FLOOR_AUTO_GUARD` override
  removed, target_upgrade and contracts_delve on. 09:40:19 moved to star floor
  27 (signs on 4, 12, 18, 21, 27, 57; no Deepsea sign, 57 > STAR_MAX_FLOOR).
- (Was) Restore after the challenge: FLOOR_PRIORITY "stars", FLOOR_AUTO_GUARD true
  (or remove the `smart_craft` section), target_upgrade and contracts_delve
  back on, restart. Backup `config/user_settings.json.bak-20261206-floor1`.

| Local file | Change |
| --- | --- |
| `config/user_settings.json` (saturn) | `floors.FLOOR_PRIORITY` "leveling", `smart_craft.FLOOR_AUTO_GUARD` false (temporary, floor 1 challenge) |
| `temp/workflow_auto.json` (saturn) | `target_upgrade` and `contracts_delve` off (temporary) |

### Event collection every 60 s, contracts_buy every 600 s

- Owner 2026-12-06 ~09:10: event resources outpace the collection cycle. The
  last 10 visits found 13-20 occupied slots (mostly 18-20 of ~22) after
  113-145 s, so spawns were lost at the cap. `event_collect` interval_s
  120 -> 60. Contracts buying is low priority: `contracts_buy` interval_s
  300 -> 600 (config/config_workflows.py).

### STAR_MAX_FLOOR: star floors only up to 48

- Owner 2026-12-06 ~09:05: the deepest star floor to follow is 48 for now,
  the end of Deepsea and the last zone with unlocked veins until the Beach
  unlock. This limits star tracking only, not floor Auto, contract jumps
  or target farming.
- New setting `floors.STAR_MAX_FLOOR` (0 = no limit, the default).
  `_move_to_deepest_sign` ignores sign floors past it, and its "no star floor"
  result names the cap. Test: test_star_floors_in_world_2 with the cap at 44
  picks 22 instead of 45.

| Local file | Change |
| --- | --- |
| `config/user_settings.json` (saturn) | `floors.STAR_MAX_FLOOR` 48 (rollback: 0 and restart) |

### Star floors in World 2; Deepsea first for the Beach veins unlock

- Owner 2026-12-06 ~08:55: track star floors in World 2 and prefer the first
  World 2 range (Deepsea 43-48), then the deepest. The next veins unlock
  (Unlock Beach Zone Veins: Deepsea veins 2498/11275, Sandcasium 12.9m/125m,
  Clamite 162m/125m at 08:51) needs Deepsea veins.
- `floors._move_to_deepest_sign` read the World 1 tab only. It now also opens
  the World 2 tab (`_world2_signs`), unless `_max_floor` is known to be <= 42.
  World 2 uses the World 1 row layout, so `sign_floors` + 42. A locked tab
  reads as no floors (`world_has_floors`). The pick is over both worlds, and
  the target's button is tapped on its own tab. The latest World 2 panel is
  saved as temp/floor_panel_world2_last.png, so the sign read can be checked by
  eye: no real World 2 panel with a sign exists yet. On the saved World 2
  panel (Deep-Sea banner, no sign) `sign_floors` reads none.
- Unlock Beach Zone Veins gets `veins: Deepsea` (targets.vein_prefer). Local
  `floors.STAR_PREFER_ZONE` "deepsea" (it applies even while the target waits
  for its 1700 charges).
- Test: test_autoplay `test_star_floors_in_world_2` (a sign pasted onto the
  World 2 panel at floor 45: picked with Deepsea, None and Virtual preferences,
  tapped on the right tab; the live World 2 panel from 08:56 reads signs 47,
  54 and 60, as shown, now fixture floor_panel_world2_signs_47_54_60.png).
- Live 08:56:43 after the restart: "moved to star floor 47 (signs on [7, 26,
  36, 47, 54, 60])", "(prefer 43-48: STAR_PREFER_ZONE deepsea)".

| Local file | Change |
| --- | --- |
| `config/user_settings.json` (saturn) | `floors.STAR_PREFER_ZONE` "deepsea" (rollback: "auto" and restart) |

### Super stars are tapped (star stream)

- Owner 06:08 sent a photo of a super star: a large pale blue star (body
  hue ~100-105, sat ~75-85, val 230+) with a saturated violet rim and a small
  trailing sparkle, ~140 px across. The old SUPER logger spec (sat >= 120,
  area <= 9000, no tap) could not match it, so super stars were never caught.
- Two real super stars were already saved: tests/data/stars `super_120411`
  (2026-12-04, labelled optional) and temp/catch_debug
  `super_20261205_213702` (saved by the logger as a "candidate"; now
  tests/data/catcher/superstar_field_*).
- New `catcher.SUPER_STAR` (pale blue body, star-like motion guards) plus
  `SUPER_RIM`: violet (hue 118-128, sat >= 120) of at least 200 px within
  90 px of the target's position (2 of 3 frames at first; all 3 and moving
  since the 06:20 fix below). The body alone also matched
  rock swaps on ice floors (2 sets) and the Space -> Cloud banners (1 set). The
  rim rule removes them: 2/2 real super stars, 0 false hits on all 401 sets
  in temp/catch_debug and the labelled sets.
- The star stream (STAR_STREAM_MODE on) adds `catcher.super_targets()` to
  every star set. Super stars are tracked and tapped like gold stars, and the
  first tap per star logs `[CATCH] super star at (x, y) track N` and saves
  temp/catch_debug/superstar_*. Cost: +46 ms per set (period 430 ms). The burst
  worker (mode off/shadow) does not tap super stars.
- Tests: tests/test_super_star.py; test_star_stream's dataset test expects the
  super star in super_120411 only. Full suite OK, node fail 0.
- 06:20:28, a minute after the deploy: a false hit. On an ice floor a rock
  turned into a violet-rimmed flower (frames 1-2) and was tapped once
  (harmless: a tap on the mine field). Fix: the rim must show in all 3 frames
  and its centre must move at least 30 px from frame 0 to frame 2
  (`SUPER_RIM["move_px"]`). The set is now fixture
  tests/data/catcher/ice_flower_field_*; still 2/2 real, 0 false hits.
- Unverified live: a super star tapped in the game (about 1 in 100 star
  spawns).

## 2026-12-05

### Star chasing with Cloud star floors first; mine holds 1 s

- Owner 20:40: switch to star chasing, with the Cloud star floors (31-36)
  first, because the next statue gild needs Cloud veins. Holds 1 s instead
  of 500 ms.
- The gild target was wrong. Its row (temp/targets crop 17:56) shows Cloud
  veins 10553/15143, Angelite bars 1.45b/1.25b (met) and gems 1002/1600,
  which is wiki row 5. Gild 4 (Space, Meteorite) was bought outside the bot's
  count. `Gild Statue 4 (Meteorite)` / veins Space became `Gild Statue 5
  (Angelite)` / veins Cloud / costs `-,Angelite,-` (config_workflows.py).
  While its Cloud veins are short, `targets.vein_prefer()` makes star
  following prefer floors 31-36 (the existing 2026-12-04 mechanism). The
  purchase count is keyed by name; Gild 4 was never counted, so nothing is
  lost.
- The gild checks its row only from 1700 Plenty + Transmuter charges (1372
  at 21:23, spent by the mine holds), so the vein preference never started.
  New setting `floors.STAR_PREFER_ZONE` (auto | virtual | space | cloud |
  atomic | deepsea | beach, default auto) names the zone outright. It
  overrides the step's `prefer_floors` and a gild's vein zone, and logs
  "(prefer 31-36: STAR_PREFER_ZONE cloud)". Test in test_autoplay.
- Local settings: `floors.FLOOR_PRIORITY` "stars", `floors.MINE_HOLDS_MS`
  1000, `floors.STAR_PREFER_ZONE` "cloud". Mine holds only run past the Grainbow range, so they idle on the
  Cloud floors.

| Local file | Change |
| --- | --- |
| `config/user_settings.json` (saturn) | `floors.FLOOR_PRIORITY` "stars", `floors.MINE_HOLDS_MS` 1000, `floors.STAR_PREFER_ZONE` "cloud" (rollback: "leveling" / 500 / "auto" and restart); backup `config/user_settings.json.bak-20261205-cloudstars` |

### Star stream "on" (local setting)

- Owner, via the star stream session, 17:44: the rolling star stream
  replaces the burst worker (star taps, watchers, the rainbow soft hold for
  Grainbow). The code has been live since 46c1d61.
- Verified after the 17:44:19 restart: "[STREAM] worker started (live:
  taps)", "[STARS] STAR_STREAM_MODE on: the star stream replaces the burst
  worker", no Traceback, auto_prestige False.
- Mine holds yield to the stream's rainbow hold: it takes the action lock,
  so the holds stop. With the burst worker off, `catcher.rainbow_lasting()`
  no longer updates. The holds still test every frame of their own for a
  rainbow (`catcher.rainbow_burst`).
- To watch: "[HOLD] ... expired" lines, postponed workflows after rainbow
  holds, star catches per hour (20-50/h with the bursts), Grainbow lock waits.

| Local file | Change |
| --- | --- |
| `config/user_settings.json` (saturn) | `star_stream.STAR_STREAM_MODE` "on" (rollback: "shadow" or "off" and restart); backup `config/user_settings.json.bak-20261205-streamon` |

### Mine holds: background holds on the deep floors (MINE_HOLDS)

- Owner 17:05: on deep floors where the drones are slow, they farmed pickaxe
  resources by hand: a resource bomb on auto-fire plus their own holds on the
  mine field (the range buff widens a hold), with crafting and buying as the
  bot already does. Wanted: low-priority holds that stop at once when
  anything else needs the game or a rainbow frame shows, only where the
  Megabomb strategy applies, never in the Grainbow range.
- New `features/mine_holds.py` worker (thread `mine-holds-worker`, slot
  `mine_holds_scr`). With `floors.MINE_HOLDS` "on", on a known floor past
  `BOMB_GRAINBOW_MAX_FLOOR` and from `BOMB_DESTRUCT_FLOOR`, it captures a frame
  and holds (450,480) and (450,820) for `MINE_HOLDS_MS` (500) each. It never
  takes the action lock. Each hold is a passive input
  (`core.tapper.passive_tap(..., hold_ms=)`, which skips if any other input
  went out since the frame). It holds only while the lock is free, no
  workflow waits, the mine HUD is up and no frame shows a rainbow. A feature
  that takes the lock waits at most one hold for its first tap.
- Bombs: `bomb_policy.deep_early()` + `wanted(deep_resource=)`. With
  MINE_HOLDS on, the resource bomb (the larger of Plenty / Transmuter)
  replaces Mega / Infinity on the destruct floors while the stock is at
  least `MINE_HOLDS_BOMB_MIN` (300, down to 150 once firing). Below that,
  Mega / Infinity again, and the holds go on. Legacy and arbiter both pass it.
- Tests: tests/test_mine_holds.py (blocked reasons, both holds, lock taken
  mid-round, skipped passive hold, giving way counted not logged, policy
  threshold). Routine yields to other features are counted in the 5-min
  summary, not logged one by one (17:45 fix after a noisy first hour). Full
  suite 926 OK, node 46 pass.
- Unverified live at commit time: hold damage per second, whether the
  passive check ever skips, the effect on clear times.

| Local file | Change |
| --- | --- |
| `config/user_settings.json` (saturn) | `floors.MINE_HOLDS` "on" (rollback: "off" and restart); backup `config/user_settings.json.bak-20261205-mineholds` |

### Grainbow: no rainbow re-check; the star stream holds the lock for it

- Owner 2026-12-05. About 830 Grainbow runs today: when the run started at
  once the rainbow was there (0% "no rainbow floor on screen"), but after a
  1-3 s wait for the action lock 52% found it gone, and 77% after 4-9 s
  (consecutive workflows leave only a short mine flash).
- `floors.grainbow_mark`: the 3-frame rainbow re-check (~1 s) is gone (owner:
  the response is cheap). On the frame it reads the bomb panel from, it only
  checks that the green drone pause is on; otherwise it returns `drone pause
  not on (...)` without a tap. Live now for the Stars worker's bursts too.
- New `features/action_hold.py`; `workflows._run_workflow` takes over a lock
  reserved for it. The star stream (on mode) takes the lock on the first
  rainbow frame with the green pause visible, confirms with frames back to
  back, and hands the lock to `grainbow_fire`. It releases at once when the
  rainbow is ruled out (owner: no stale state). The rainbow test is skipped
  while no pause mode is set. Shadow mode journals the hold timings without
  locking. Details: DEVELOPMENT_NOTES "Star stream".
- `star_catcher._grainbow(force=)` returns whether it queued; the burst
  Grainbow watcher stands down in stream mode on.
- Verified: tests (action_hold, hold step live/shadow, hand-off in
  test_workflow_safety, grainbow_mark without the re-check, replay), 39
  related test files (864 tests). Not verified live: the hold in "on" mode.

### Floor priority switched to leveling (local setting)

- Owner 15:5x: stop contract chasing, level/delve deep with the destructive
  bombs. No code change: `floors.FLOOR_PRIORITY` "leveling" (no star floors,
  no contract jumps, floor Auto climbs; Mega / Infinity from the destruct
  floor).
- Verified live after the restart: 15:59:03 "star_floor: leveling mode: no
  star floor", 15:59:12 Megabomb on floor 65; auto_prestige False.
- Cosmetic: the "floor 48 reached ... progression mode follows stars" log
  line also prints in leveling mode; behaviour is unaffected.

| Local file | Change |
| --- | --- |
| `config/user_settings.json` (saturn) | `floors.FLOOR_PRIORITY` "leveling" (rollback: "contracts" and restart); backup `config/user_settings.json.bak-20261205-leveling` |

### Star catcher: skip every Founders crate, not only the best one

- 14:07:04 (found in the star stream shadow trial): two Founders crates fell
  at once on a space floor. `catcher._off_crate` only knew the crate
  `founders._find_crate_by_color` scored best (the upper one), so the lower
  crate's parachute (area 8648, moving down 118 px/s) was a star target. Its
  tap was skipped only because of other input; a tap opens the crate dialog.
- `founders.find_crates_by_color` returns every crate; `_off_crate` drops
  targets near any of them. `_find_crate_by_color` (Founders) is unchanged.
  New labelled negative set `tests/data/stars/crate2_140704` (65 sets now);
  the frozen holdout is untouched.
- Verified: tools/eval_catcher.py 43/43 with 0 false hits (it was 1 false hit on
  the new set before the fix); test_star_dataset, test_star_holdout,
  test_founders, test_star_catcher, test_star_stream,
  test_screenshot_consumers (102 tests).

### Grainbow: the Transmuter in excess stays on auto-fire around a run

- Owner 2026-12-05: Grainbow hunting may win over the contract bombs as long
  as its state applies at once after a contract jump (it does: Deep Delve's
  auto-fire step, live 15:27:31 jump -> 15:27:37 auto-fire off, pause mode
  on). While hunting, the Transmuter in excess (from `BOMB_EXCESS`, kept down
  to excess - range) is on auto-fire (its damage is off in the game
  options). `grainbow_mark` now skips the opening Transmuter shot when the
  slot already fires the Transmuter, and at the end puts the Transmuter back
  on auto-fire when hunting still applies and it is in excess (was: off
  until the floor manager's next run). Logged as "Transmuter was already on
  auto-fire" / "Transmuter back on auto-fire (excess)".
- Arbiter cutover live since 15:24 (`[ARBITER]` journal mode "arbiter"):
  0 differences in the first checks.
- Verified: tests/test_drone_pause.py (new run with the Transmuter on),
  full suites.

### Floor priority setting, contract bombs at once, arbiter on

- Owner 2026-12-05: the floor priority was a code change per run goal. New
  settings section `floors` (dashboard card "Floor priority"):
  `FLOOR_PRIORITY` contracts (default, as live) / stars / leveling /
  progression and `STAR_CHASE_FROM_FLOOR` (48). `floor_manager`'s
  `star_floor` step has mode `setting`: contracts = `buff_only` (star floor
  only with the Auto-catch buff), stars = `always` (follow the star floors
  from the start, buff or not), leveling = `off` (never parks, releases a
  star floor), progression = `after_world1` that now waits for
  `STAR_CHASE_FROM_FLOOR` (48, the first World 2 range; owner: the World 1
  veins are upgraded) instead of floor 42; the floor panel is read until
  then. Deep Delve (`delve_active`) jumps only in the contracts mode.
- Contract chasing: right after the jump Deep Delve runs the auto-fire step
  (Plenty / Transmuter in excess on, Mega / Infinity off) instead of
  waiting up to 60 s for the floor manager (live 11:02: jump at :31, switch
  at :53). During a contract floor hold the resource bombs in excess now
  also beat Mega / Infinity on floors from `BOMB_DESTRUCT_FLOOR`
  (`bomb_policy.wanted(contract=...)`, legacy and arbiter). Hold 120 -> 45 s
  and the workflow checks every 30 s (was 90 s): owner, a contract can be
  done in ~30 s.
- Arbiter: `CONTRACT_HOLD_BEATS_STAR` False (owner: contract chasing when no
  star buff, i.e. the star chase wins when it runs; the setting decides when
  it runs). Local config: `arbiter.ARBITER_AUTOFIRE` "on" (owner waived the
  prestige-in-journal requirement; `--ready` had nothing else missing).
- Verified: tests (mode mapping, always / leveling, progression climb to 48,
  contract bomb rule, arbiter table updated), full Python and node suites.
  Live: see below once observed.

| Local file | Change |
| --- | --- |
| `config/user_settings.json` (saturn) | `arbiter.ARBITER_AUTOFIRE` "on", `floors.FLOOR_PRIORITY` "contracts" (rollback: "off" and restart); backup `config/user_settings.json.bak-20261205-arbiter` |

### Event: thorn-cluster scenery is not an ore (no more holds on it)

- Owner 2026-12-05: the event visit seemed to wait on the Fight page after
  clearing. Frames of the 12:24 and 12:27 visits: the corrupted stage's
  field carries teal-crystal thorn clusters (scenery, also outside the ore
  columns, changed only when the map changes). One inside an ore slot read
  as occupied, so the visit held it up to `max_holds` (6, ~9 s) per visit
  (12:21: "1 still occupied (1 after 6 holds)"; 12:25: 5 holds on (650,837)).
  `occupied_slots` now skips a slot whose non-ground pixels are >= 60%
  magenta with <= 5% red/gold (`_scenery`); ores are blue or red/gold.
  On 2827 occupied slots of the saved frames the rule caught 116, all
  clusters (crops checked by eye).
- Verified: tests/test_autoplay.py (two new frames,
  tests/data/event/event_fight_scenery_*.png), full suites. Not verified yet:
  live visit length.

### Bomb rotation: one screenshot, verified selections, no idle waits (`bomb_chain`)

- Owner 2026-12-05: the gem chain took ~3.6 s per bomb (17 s for five).
  New step `bomb_chain` (`bombs` "battery,gem,cherry,battery,d20"): one
  fresh frame locates every bomb slot, the Fire All button and the Fire All
  mode icon (`mode/fireall_mode_tpl`; the step fails without a tap when the
  panel is in slow / rapid mode, which `bomb_fire_mode_all` fixes first).
  Per bomb: tap the slot, verify the gold selection frame (0.4 s + a fresh
  frame, one re-tap, else fail: the only wait that guards a state change),
  arm + fire 0.5 s apart (`arm_interval_s`, unchanged, not yet measured),
  then 0.1 s (`after_fire_s`, was 1.0 s; the next tap is a verified
  selection). Dropped: the 0.5 s wait after each select (already verified)
  and a template screenshot per tap. Yields to a queued urgent trigger
  between bombs (`yield_urgent`). `bomb_gem_chain` is now this one step;
  `bomb_spend_cherry` uses it for its Battery Fire All.
- Checked on a live read-only frame: all 8 bomb slots, Fire All and the Fire
  All mode icon match (1.0; slow 0.28, rapid 0.33).
- Verified: tests/test_bomb_chain.py, full Python and node suites. Expected
  ~1.6 s per bomb; live timing below once measured.
### Star stream: rolling star/rainbow tracker (experiment, shadow first)

- Owner 2026-12-05: replace the Stars worker's bursts (three frames every 2 s)
  with one frame every ~0.43 s compared over the last three, first as a
  shadow dry run compared against the current mechanism.
- New `features/star_stream.py`, setting `STAR_STREAM_MODE` off/shadow/on
  (registry section "Star stream", default off: no behaviour change),
  `catcher.moving_targets(detail=True)` and `frame_blobs(colours=...)`
  (defaults unchanged), `tools/shadow_compare.py`. Details: DEVELOPMENT_NOTES
  "Star stream".
- Verified: `tests/test_star_stream.py` (14 tests, including identical
  targets to the burst detector on all 64 labelled sets) and the 31 related
  Python test files (734 tests) on saturn; dashboard escaping node test.
  Not verified: live behaviour (shadow trial pending).
- Log volume (automator request): successful captures of the stream's slot
  `star_stream_scr` are no longer logged (`screen_cache.QUIET_SLOTS`; failures and
  recovered retries still are; frames stay in the flight recorder). Note `FULL` is
  the loudest `bot_log` level (bot.log + WebUI), not the quietest. Test:
  `tests/test_screen_cache.py`.
- Deployed 2026-12-05 12:06 (`9660248`) in shadow mode: the stream runs at
  ~2.4 frames/s; its first event was a real rainbow floor (drones paused).

| Local file | Change |
| --- | --- |
| `config/user_settings.json` (saturn) | `star_stream.STAR_STREAM_MODE` "shadow" (trial; rollback: remove the section or set "off" and restart); backup `config/user_settings.json.bak-20261205-starstream` |

### Bomb rotation gives way to a queued Grainbow (`yield_urgent`)

- Owner 2026-12-05: Grainbow waited up to 20 s for the action lock behind the
  bomb rotation (09:41, behind `bomb_gem_chain`) and an event visit (10:56).
  New workflow flag `yield_urgent`: before each step (also inside
  `call_workflow` helpers) a flagged run ends while an urgent trigger is
  queued and logs `[WF:<slug>] urgent workflow(s) waiting [...] -> yielding at
  step i/n`, then `ended early for [...]`; the next run (600 s) does the rest.
  Set on `bomb_basic_rotation_all`, `bomb_rotation_fire`, `bomb_gem_chain`,
  `bomb_spend_cherry`; dashboard editor field "Yield to urgent"; validation.
- Event visits: no change. The event page hides the mine, so a rainbow is only
  seen before the visit covers the screen (10:56:08, 1 s after the start); the
  visit already ends between holds when an urgent trigger waits.
- Verified: tests/test_workflow_engine.py YieldUrgentTests (nested helper,
  unflagged runs unaffected, the flags), full Python and node suites. Not
  verified yet: a live yield.

### Star floors: back to contract chasing when no Auto-catch buff

- Owner 2026-12-05: "Switch back to contract chasing (when no star buff)".
  `floor_manager`'s `star_floor` step goes from `after_world1` (follow the
  World 1 star floors for the rest of the run) back to `buff_only`: park on a
  star floor (`prefer_floors` 19-24 or the vein zone a gild is short of, else
  the deepest >= 19) only while the Auto-catch buff runs; without the buff the
  star-floor hold drops, so floor Auto and the Deep Delve contract floor jumps
  (`delve_active` = delve on and no floor hold) move freely.
- Verified: Python and node suites; live log after deploy. Not verified yet:
  a contract jump following a buff end in the live run.

### Grainbow: a Founders crate on floor 40 is not a rainbow floor (branch `fix/grainbow-floor40`, deployed)
- Problem: about 120 floor-40 Grainbow runs were "cleared by Plenty" in
  4-5 s, but two (05:05:37 and 08:44:28) timed out after 63 s with 69 holds
  and set the pause mode off for 180 s; 08:42:23 also needed 39 s of
  Infinity + holds. Their frames (`temp/grainbow/20261205_084243_*`,
  `084324_*`; 05:05 via `catch_debug/rainbowfloor_20261205_050725_*`) show
  no rainbow stars: floor 40's flower ores plus a Founders crate. The crate's
  blue/orange parachute lifted the floor over `catcher.rainbow_burst`'s
  thresholds (7 buckets, entropy 1.8 vs 1.2-1.4 without it), so the stars
  worker queued runs while the crate lay there, and `_rainbow_gone` never saw
  it gone. High field motion (36k-170k px vs 0-13k on real runs) fits: the
  floor was not paused.
- Change: `rainbow_burst` also needs 3000 px in the pure-green hue bucket
  (45-60): real rainbow frames have 5600+ (400+ saved frames), floor 40
  and crate frames 700 or less. Return shape unchanged.
- Verified: new test `test_flower_floor_and_founders_crates_are_not_rainbow`
  (fails without the change) with five new fixtures; the existing paused,
  running, snow and burst fixtures still read as rainbow; 857 Python tests
  OK, 46 JavaScript tests pass. Not verified live.

### Freebies: passive shop-button gauge watcher instead of 15-min Store visits (branch `fix/freebie-passive`, deployed)
- Owner 2026-12-05: replacing the passive bottom-right indicator with a
  15-min Store visit (`d5d420f`) was a regression; "where there is passive
  indication on the main page we have the ideal case of a watch that
  doesn't spam navigation". The game's claim-all is always on.
- Change: a `freebie_gauge` watcher (`features/watchers.py`, hosted by the
  Stars worker, mine frames only, every `FREEBIES_GAUGE_EVERY_S` 30 s) reads
  `freebies.shop_fill()` and requests a visit at `FREEBIES_GAUGE_TRIGGER`
  (0.75); while the gauge stays high it asks again at most every
  `FREEBIES_CHECK_INTERVAL_S_FIRST` (300 s). The worker no longer visits at
  startup or every 15 min; it sleeps until a request, the dashboard toggle
  or the safety net `FREEBIES_SAFETY_INTERVAL_S` (3 h after the last visit).
  Unreadable gauges on mine frames are counted and logged at most every
  10 min. `FREEBIES_CHECK_INTERVAL_S_SLOW` is unused (the local 900 s value
  no longer matters). New settings in settings/validation/overrides/API/
  dashboard.
- Overflow alarm (owner addition): when the watcher reads the gauge at
  >= 98%, it logs "[FREEBIES] ERROR gauge full (...): possible overflow,
  packs may be lost - lower FREEBIES_GAUGE_TRIGGER" (level FULL: file and
  dashboard log) once per full episode (until the gauge drops) and counts it
  in `state.freebies_gauge_full_count` (`/api/state` freebies
  `gauge_full_count`). It means the trigger is too high or visits fail.
- Threshold: 0.75 of the 13-pack bank is about 10 packs. One tap claims
  them all; the remaining ~3 packs are about 10 min at the 3:16 refill seen
  today (30 min at 10 min/pack), enough for action-lock waits. Visits drop
  from 4/h to about one per 33 min (or per 100 min at 10 min/pack).
- What `d5d420f` fixed and how it stays fixed: (1) the shop button can turn
  into a sale shortcut -> the button is only read, never tapped; navigation
  stays Main menu -> Store; (2) packs lost with 45-min visits claiming one
  pack each -> claim-all takes the whole bank per visit and the gauge
  triggers before the bank is full; (3) no reward check -> each claim is
  still confirmed by the banked drop, and a full gauge after a visit that
  claimed nothing is logged with a frame dump and re-requested.
- Verified: 863 Python tests OK, 46 JavaScript tests pass (watcher hits at
  0.75 and not at 0.74, real full/partial/empty gauge frames, one request
  per cooldown, mine-only, no visit without a request, safety-net visit).
  Unverified live: the watcher on the Stars host (needs a restart), the
  sale-shortcut look of the button (would read as unreadable or red).

### Event snowflakes beside the field, no rainbow taps on the player (branch `fix/event-flakes-wide`, deployed)
- Problem (owner 09:13): flakes also fall outside the Fight field
  (`eventflake_20261205_091332_1`: purple flake at (840, 693)), but the
  search only covered the field. Live after `fix/event-flakes`, two
  "rainbow" taps (09:10:41, 09:18:48) hit the player: its HP bar, damage
  numbers and "+N Coins" popup formed three hue bands; enemy HP bars were
  logged as unknown falling blobs.
- Change (`features/event_collect.py`): flakes are searched in
  `FLAKE_AREA` (0, 165)-(900, 1350) minus `NO_TAP` (Player/enemy boxes and
  Wave line, Seasonal bar, plus a 20 px margin for aims) and the field
  outline. Each pixel is compared with its own region's ground: the field
  lanes inside, the page background beside the field (`_off_ground`)
  outside, where the purple flake is found by its pale body / white cross
  or its outline. Rainbows and logged unknown blobs need a white core and
  must be over 110 px from the player (found by its green HP bar);
  mostly-red blobs are not logged.
- Verified: new fixtures `tests/data/event/flake_offfield_*` (the 09:13
  set; the tap test moves its flake to build the window, tap at ~(840,
  710)) and `flake_player_popups_*` (the 09:18 false rainbow: no taps, no
  logs), the earlier flake fixtures unchanged; full Python and JS suites.
  Flake analysis per frame grew by roughly 2x (wider area, ~0.1 s on the
  Mac). Not run in game; whether a tap beside the field collects the flake
  is not confirmed.

### Freebies: count every pack a tap takes, keep tapping while packs stay banked (branch `fix/freebie-claim-all`, not deployed)
- Live 09:00:32 after `fix/freebie-gift`: "claimed 1 of 13 banked
  (confirmed)". The Store frame right after (`temp/freebie_scr.png`, now
  `tests/data/freebies/store_after_claim_0_13.png`) shows "Banked: 0/13",
  "Full in: 42:53" and a dark Claim: the one tap took all 13 packs, so the
  bank did drain. The log and statistics counted taps, not packs (+5 gems
  instead of 13 packs x 10 gems; the pack now shows 10 gems, 1 item chest,
  32% relic chest, 12% skill bit).
- Change: each confirmed tap counts the banked drop as packs
  (`freebies_claimed_count`, gems and gem statistics); the visit keeps
  tapping while packs stay banked and Claim is lit (at most 20 taps, stops
  on the first unconfirmed tap); log "claimed N of M banked in T tap(s)".
  `FREEBIES_DIAMONDS_PER_CLAIM` default 5 -> 10 (per pack). The 900 s visit
  interval stays: with a refill of about 3:18 per pack the 13-pack bank
  takes about 43 min to fill, so a 15-min visit never lets it overflow.
- Verified: 850 Python tests OK, 46 JavaScript tests pass; the 0/13 frame
  reads banked 0, Claim dark, gauge 0%. Unverified: whether a tap ever
  leaves packs banked (no live case seen; the loop covers it).

### Freebies: Freebie Pack row under the bottom toolbar, shop-button gauge (branch `fix/freebie-gift`, not deployed)
- Owner report 08:50: the freebie bank is maxed and not collected; the
  bottom-right shop button is fully green (it fills green in proportion to
  the banked packs). Log: claims every 15 min until 06:22 ("claimed 1 of 5
  banked"), then from 06:38 every visit "nothing claimed (? banked)".
- Cause: the Store layout changed about 06:30 (a "Gotta Go Fast Bundle" and a
  timed Founder's Bundle above Resource Packs). The Store now opens with the
  "Freebie Pack" label at y 1445, at the very bottom of the list; its Claim
  button lies under the bottom toolbar (y >= 1470). `read_pack` only rejected
  rows cut off at the frame edge (1600), so it accepted the row: the Claim
  sample read the toolbar (not green -> dark) and "Banked: 13/13" read
  "1313" (the '/' runs into the toolbar) -> `?`. No scroll, no claim, and the
  visit counted as completed. Frame: `temp/freebie_scr.png` 08:44, now
  `tests/data/freebies/store_row_cut_full_13.png`.
- Fix (`features/freebies.py`): a row counts only when its Claim box ends
  above the list bottom (y 1470). When the label is visible but cut off, the
  visit slow-scrolls on from there (no scroll back to the top). New
  `shop_fill()` reads the bottom-right shop button's green gauge (strip
  x 717-732, y 1474-1552: green rows / coloured rows); each visit logs it
  ("shop button freebie gauge N%"), and a full gauge (>= 95%) after a visit
  that claimed nothing logs a warning, dumps the frame to
  `temp/freebies_debug/` and retries after `FREEBIES_CHECK_INTERVAL_S_FIRST`.
  The upstream bottom-right templates (`freebie_full*.png`, unused since
  `d5d420f`) stay unused: the button can turn into a sale shortcut, so
  claiming still goes through Main menu -> Store.
- Verified: 845 Python tests OK, 46 JavaScript tests pass. New fixtures:
  the cut-off Store frame (row rejected, label found), gauge frames
  `mine_gauge_full.png` (100%), `mine_gauge_partial.png` (~18%),
  `mine_gauge_empty.png` (0%); scripted cycles for scroll-on-from-here and
  the full-gauge retry.
- Unverified: a live claim after the scroll (how far one slow scroll moves
  the row from y 1445; up to 4 attempts), the "13/13" reading on a fully
  visible row (the ROI fits two-digit counts on paper), and the left HUD
  gift icon with a rising count (121 at 00:00, 176 at 08:50), which is not
  the Freebie Pack and is not handled.

### Event snowflakes: purple basic flakes, rainbow taps, sway-tolerant tracking (branch `fix/event-flakes`, not deployed)
- Problem: since the corrupted stage (~05:55) every visit logged "0
  snowflake tap(s)": the basic flake is now dark purple (owner 08:50:
  "Basic snowflakes are also a different colour now"), not blue. Rainbow
  flakes were only logged, and the "Rainbow snowflake?" log fired on the
  pink ground's own texture (hue 148), the green miner and pickup text.
  The constant-velocity fit also missed swaying blue and golden flakes
  over frames 1-2 s apart (holds grow to 2 s).
- Change (`features/event_collect.py`): `find_flakes` taps in the order
  rainbow, gold, blue, purple and logs one `[EVENT] tapped N <kind>
  snowflake(s) at [...]` line per kind (the summary tally counts kinds as
  before). New `falling()` chain: each of the two steps must go down 8-400
  px/s, sway at most 50 px + half the drop, keep the area, and the two
  fall speeds agree within 3x. Purple flakes: dark outline relative to the
  frame's ground colour (`purple_mask`, only when the ground is the
  corrupted pink). Rainbow: falling bright non-ground blobs with at least 3
  hue bands of 12 % each (`flake_kind`); a tapped rainbow saves its frames
  as `eventrainbow_*`. Gold and blue use the old specs with both the strict
  fit and the chain. Unknown colours are still logged (not mostly green
  ones). `catcher.FALLING_ANY` removed.
- Verified: fixtures from saved frames `tests/data/event/flake_*`
  (purple 07:40 and 08:59, rainbow 2026-12-04 21:36, swaying gold 20:22,
  a corrupted field without flakes) plus a synthetic rainbow-before-gold
  test on pink; over all 60+ saved `eventflake_*` sets the new code finds
  swaying blue flakes in 11 sets, gold in 2, the rainbow and 2 purple ones
  (checked by eye: 4 blue, both gold, the rainbow, both purple) and no
  Fight-page false positive (golds on the
  Refinery/Training-page sets are gated by the page check). Full Python
  and JS suites. Not run in game: tap hits and rewards are unconfirmed;
  corrupted-stage golden and rainbow flakes were not seen, so their
  colours are assumed unchanged.

### Auto-fire: read the slot first, keep it on a guessed floor (branch `fix/legacy-guess-slot`, not deployed)
- Problem (arbiter cutover finding, confirmed by Fable): on a guessed floor
  legacy `manage_autofire` decided from the remembered `_applied` before
  reading the slot, so with Founders on the slot and Exp in memory it
  re-applied Exp. After a restart (no memory) it also swapped a Mega on
  the slot for Infinity (more charges).
- Change: the slot is read before the decision and seeds `_applied`
  (`[FLOORS] auto-fire shows X, expected Y -> following the screen`); on a
  guessed floor the bomb may only stay or go off (target farming
  excepted). `tools/arbiter_journal.py --ready` excuses slot vs memory and
  guessed-floor differences only for records of the older legacy (trace
  without `slot_first`).
- Verified: new `test_guessed_floor_keeps_the_slot_not_the_memory` and
  `test_restart_seeds_applied_from_the_slot`; the arbiter now agrees in both
  former divergence cases; both full suites. Not run in game.

### Event collection: corrupted stage (branch `fix/event-corrupted`, not deployed)
- Problem: at ~05:55 the event moved to its "corrupted" stage (owner): the
  field turned pink and the click damage reset. The slot rule treated every
  pink pixel as an ore, so every visit held all 22 slots 3 times (66 holds,
  ~41 s) and logged "22 still occupied", mostly holding empty ground; real
  ores, now needing more hits, often survived. Separately, the Fight-page
  check (tab template only) also matched the Refinery and Training pages
  (05:36, 05:56).
- Change (`features/event_collect.py`): `occupied_slots` compares each slot
  with the ground colour measured per frame (median of the two ore lanes);
  on snow this equals the old rule. A held slot that still shows its ore is
  held again at once, each hold longer (`hold_duration`: 500, 1000, 1500,
  2000 ms ...), up to `max_holds` (6) per visit and `max_hold_ms` (2000); a
  Bauble that survived a path visit is held from then on; the HUD-row
  slots (RISKY_SLOTS) keep the base 500 ms hold. A queued urgent trigger
  (`state.workflows_waiting_urgent`, e.g. `grainbow_fire`) ends the visit at
  the next action boundary. One
  `[EVENT] pass N` progress line per pass; the summary adds "N cleared" and
  how many slots stayed occupied after the hold cap. `on_fight_page` also
  requires the field's dark outline. Step options `max_holds` and
  `max_hold_ms` (validation, editor fields); the built-in step now uses
  `max_passes` 8 and `max_seconds` 60 (was 6 / 45).
- Verified: `tests/test_autoplay.py` (new corrupted, Refinery and Training
  fixtures; repeat holds, hold cap, time budget), both full suites. Not run
  in game: the hits needed per ore at base damage and the resulting visit
  length are unmeasured.

### Deep Delve decides before navigating (07:30)
- Owner 2026-12-05: the follow check goes before any navigation; when it
  would do nothing (star following owns the floor, bombs not in excess, a
  target farms, a contract floor hold) no page is opened. The whole step
  list of `contracts_delve` now sits inside `if delve_active`. Side effect
  (accepted): the Complete tap also only happens while delving.
  Verified: definitions validate, full suites. Unverified live.

### Arbiter cutover step 2: auto-fire behind a setting (experiment branch, not deployed)
- Problem: the advisor's cutover plan lets auto-fire follow the arbiter
  first, behind a setting with legacy as the rollback, once the shadow
  journal shows several hundred clean checks covering prestige, contract
  jumps, Grainbow and target farming. Nothing measured that yet.
- Change (branch `exp/arbiter-cutover`): setting `ARBITER_AUTOFIRE`
  (`off` default | `on`) in a new registry section `arbiter` (validation,
  overrides, API defaults, schema and dashboard card generated). With `on`,
  `floors.manage_autofire` keeps its screen reads and taps but takes the
  bomb from `arbiter.decide()`; legacy's choice is journaled
  (`"mode": "arbiter"`) and logged as `[ARBITER] legacy would differ` when
  it changes. An arbiter error or no choice falls back to legacy for that
  check (logged at most every 10 min). Chain, drone mode and the floor stay
  legacy. `tools/arbiter_journal.py --ready` prints the exit-criteria
  checklist. Details in DEVELOPMENT_NOTES "Arbiter experiment".
- Verified: `tests/test_arbiter_cutover.py` (equivalence of the
  manage_autofire scenarios with `off`/`on`, divergence cases: stale
  counts, slot after a restart, memory vs screen on a guessed floor; guard
  rails; the checklist) and both full suites. `--ready` on the live journal
  (04:15): 218 checks of 300, prestige not seen, contract jump / Grainbow /
  target farming seen, 0 unexplained auto-fire differences: NOT READY.
- Not verified: never run with `on` in game; the setting stays `off`.
  Found: as written, `test_guessed_deep_floor_changes_nothing` lets legacy
  re-apply Exp from memory on a guessed floor while the slot shows
  Founders (the arbiter keeps Founders). Legacy is unchanged.

### Verified taps (experiment branch, not deployed)
- Problem: the game sometimes drops a tap; the next step then runs on the
  wrong screen and aborts (Deep Delve incident 01:04). Fixed so far by a
  hand-written retry branch in `contracts_delve`.
- Change (branch `exp/verified-taps`): optional `expect` on `click_template`
  and `tap_xy` (a condition or `"changed"`, plus `expect_roi`,
  `expect_timeout_s`, `expect_retries`); unmet -> re-tap (re-locating the
  template), then the step fails and an automatic incident bundle is
  requested. Validation and editor fields. The Deep Delve branch is replaced
  by `expect` on its main-menu step; `craft_and_buy`, `contracts_buy` and
  `prestige` main-menu steps get the same. Details in RELIABILITY "Verified
  Taps" and DEVELOPMENT_NOTES "Verified taps".
- Verified: `tests/test_verified_taps.py`, the editor case in
  `tests/test_dashboard_workflow_conditions.cjs` and both full suites.
  Not run in game. A saved `config/user_workflows.json` keeps its own steps
  (the built-in changes only apply without one, or after copying them in).

### Arbiter shadow: fixes from the first live journal (branch `exp/arbiter-2`, not deployed)
- Problem: the first 322 shadow checks (2026-12-04 23:53 to 2026-12-05
  02:41) showed four kinds of difference: floor guard x6, star move during
  a contract hold x6, drone state x3, auto-fire x1.
- Change (arbiter only, no legacy behaviour change): a Grainbow-held floor
  now suspends the floor Auto guard like every other owner (only floor Auto
  leaves it on); after a restart the hysteresis is seeded from the
  auto-fire slot on screen and the reasons say so (journal 02:40: Mega on
  the slot, legacy without memory switched to Infinity; the arbiter keeps
  Mega while it has charges); a drone-state mismatch within 5 s of a
  pause-mode switch is not a difference (`floors.last_trace["drone_set_ts"]`,
  record only); contract hold vs star chase is one named constant,
  `arbiter.CONTRACT_HOLD_BEATS_STAR` (contract first, owner decision
  pending); the "Why?" card shows the active holds as chips (owner, floor,
  time left or no expiry); new `tools/arbiter_journal.py` summarises the
  journal by kind with first/last time and an example.
- Verified: `tests/test_arbiter.py` (`JournalFindingsTest`), full Python
  suite and the JavaScript tests; the tool on the live journal copy.
- Unverified live. The star-move difference stays until the owner decides.

### Incident -> test tool (experiment branch `exp/incident-tests`, not deployed)
- Problem: an incident bundle was only evidence; the fix had no regression
  test built from it.
- Change: `tools/incident_to_test.py` builds a test (case data, golden,
  `tests/test_incident_<name>.py`) from a bundle for a function or a
  workflow, with `--bless` to accept intended changes. First case: the Deep
  Delve menu retry (`tests/data/incidents/deep_delve_menu_retry`).
- Verified: unit suite OK and node tests fail 0; a sabotaged golden fails with
  the re-bless hint. Not verified: other bundles/targets (functions with
  several capture calls per frame), recorder bundles from other hosts.

### Incident viewer (experiment branch, not deployed)
- Problem: flight-recorder bundles could only be read by hand from
  `temp/incidents/`.
- Change (branch `exp/incident-viewer`): dashboard card with bundle list,
  frame scrubber with slot filter and real-speed playback, bot inputs drawn
  as fading markers, a synchronized log pane and a streamed zip download;
  API in `web/incidents_api.py` confined to `temp/incidents`. Details in
  DEVELOPMENT_NOTES "Incident viewer".
- Verified: `tests/test_incidents_api.py` and `tests/test_dashboard_incidents.cjs`
  plus the full suites. Not verified in a browser.

### Workflow engine: condition combinators, nested if, wait_stable (experiment branch, not deployed)
- Problem: workflow conditions were one if-chain of flat kinds and `if`
  blocks could not nest, which forced merged special kinds (`delve_active`,
  `floor_free`); waits were fixed sleeps.
- Change (branch `exp/workflow-engine`): condition kinds in a `@condition`
  registry with `all` / `any` / `not` combinators (6 levels) and a new leaf
  `delve_on`; nested `if` up to the new setting `WORKFLOWS_MAX_IF_DEPTH`
  (default 3, WebUI Settings -> workflows); step `wait_stable` (wait until an
  ROI stops changing, timeout, fails only when `required`); per-step
  `max_times` and `on_error: continue|abort`. Validation, the workflow editor
  (JSON editing for combinators, depth-aware If option and drag and drop,
  Max Times / On Error fields) and docs updated. Saved workflows keep their
  meaning; the old kinds stay.
- Verified: `tests/test_workflow_engine.py` (29 tests: `delve_active` ==
  `all[delve_on, floor_free]` and `floor_free` ==
  `not(any[star_floor_active, target_farming])` for every input combination,
  short-circuit and abort propagation, depth limits, nested if run,
  cancellation and lock release, wait_stable on synthetic frames, max_times,
  on_error, stuck guard / fail_wf still ending the run through `continue`) and `tests/test_dashboard_workflow_conditions.cjs` (editor round
  trip); the full Python and JavaScript suites pass on neptune; the built-in
  workflows still validate.
- Unverified: nothing ran in game; `wait_stable` thresholds on real
  (animated) screens are not measured. No local `config/user_*.json` change.

### Bomb rotation: ensure Fire All mode before firing (live fix, commit `d56b841`)
- Problem: from 23:03 on 2026-12-04 every rotation aborted at
  `bomb_gem_chain` step 2 (`fire_all_bomb_tpl` score 0.508) and the owner
  had to fire the bombs manually. The mode button (~(658,1328)) was on
  **Fire Slow**: the Fire button read "Fire Slow" (`slow_mode_tpl` 1.000),
  so Fire All never matched. Founders' `bomb_spend_cherry` failed the same
  way. This was the documented open item "if the bomb panel is ever switched
  to single Fire mode ... the mode buttons were not explored".
- Change: helper workflow `bomb_fire_mode_all` reads the mode icon
  (mushroom = Fire All, turtle = slow, rabbit = rapid) and clicks a visible
  slow or rapid icon. Four top-level `if` steps in the order slow, rapid,
  slow, rapid reach Fire All from any starting mode for either cycle
  direction; they stop clicking once the icon is gone and tap at most twice.
  `bomb_rotation_fire` calls it after the two metrics and before the first
  bomb; `bomb_spend_cherry` calls it after opening the panel in both
  branches. No new step type, setting or WebUI field.
- Verified: the new fixture `tests/data/metrics/bomb_panel_fire_slow.png`
  (live frame 00:51:13) gives slow 1.000 / Fire All 0.682 / rapid 0.177 in
  ROI [590,1290,740,1370]; the Fire All frame gives Fire All 1.000 / slow
  0.277 / rapid 0.333. A simulated mode button reaches Fire All from every
  mode in both cycle orders with at most two taps. 94 tests in
  `test_workflow_safety` and `test_autoplay` pass on saturn.
- Live: deployed to saturn and restarted at 01:07. The first post-deploy
  rotation (01:16:39-01:16:58) ran `bomb_fire_mode_all` as a no-op (the owner
  had already restored Fire All manually at ~01:02), then five Fire All taps
  (Battery, Gem, Cherry, Battery, D20) and completed. The click path that
  switches slow/rapid back is covered by the simulated test only; a live
  mode switch and the real cycle direction have not been observed.

### Stuck guard (experiment branch `exp/stuck-guard`, not deployed)
- Problem: nothing noticed a click loop (the same button tapped with no
  effect) or a bot that sat off the mine for minutes; such runs only
  showed up later in the log.
- `core/stuck_guard.py` after AzurLaneAutoScript's click record and stuck
  timer: `same_target`, `click_loop` (12 of the last 15 taps, or 6+6),
  `step_loop`, `step_abort_loop` and `no_progress` (see RELIABILITY.md
  "Stuck Guard"). `core.tapper.tap(name=...)`; workflow click/tap steps,
  buy_rows, the feature tap helpers (founders, freebies, lootbug, items,
  smart_craft, skill_tree) and floors buttons are named. Frame signatures
  come from `screen_cache.capture_screen`. Explicit exclusions for star
  taps, Grainbow, event collection, farm pulses, hold-and-wiggle and a
  step's own repeats. Settings section **Stuck Guard**, mode `observe`
  (log + incident bundle once per reason per 10 min); `act` aborts the
  running workflow and runs `ui_nav.back_to_mine`. `tools/stuck_replay.py`
  replays a bot.log through the detectors.
- Live log replay (saturn bot.log.3..bot.log, 2026-12-04 14:05 to
  12-05 00:07, about 10 h; the rotation keeps no more): 0 responses with
  the defaults. 3,104 counted taps; 5,518 excluded (event 4,733, step
  repeats 629, stars 129, Grainbow 27). Margins: the busiest click history
  held 5 of 15 for one name (fire_all_bomb) and 5+2 for two (12 and 6+6
  needed); before completed runs cleared the history, close_menu+main_menu
  reached 5+5. One unverified `same_target` candidate (fire_all_bomb 6
  times in 60 s; frames unknown). bomb_gem_chain step 2 aborted 3 times in
  10 h (fires at `STEP_FAILS` 2). Mine evidence never paused for more than
  64 s. Lower thresholds tried: `REPEAT_TAPS` 4 + `LOOP_TAPS` 8 gave 122
  unverified candidates and no loop; `NO_PROGRESS_MIN` 1 gave nothing.
- Verified: full Python suite (689 tests) and every `node --test` file;
  new `tests/test_stuck_guard.py` (synthetic tap/frame/step sequences,
  every exclusion, tapper naming, observe/act responses, workflow abort and
  recovery, monitor recovery, settings, log replay parser). Mine frame
  signatures measured on 600 consecutive `temp/catch_debug` pairs: max cell
  diff median 52, 5th percentile 3, so a single quiet mine pair can look
  static; same_target therefore needs every frame of the window below 12.
- Unverified: not run against the live game. The "screen unchanged"
  threshold on real stuck menus, the HUD check's behaviour under popups,
  and act-mode recovery are untested in game.

### Star detector tuned on a labelled set (experiment branch, not deployed)
- Branch `exp/star-eval` only; `saturn-autoplay` and the live bot are
  unchanged. Problem: the star worker missed visible falling stars (an
  audit found 14 near-miss sets with a star, none detected).
- New labelled set `tests/data/stars/` (60 bursts from saturn's
  `temp/catch_debug/` plus the 4 catcher fixtures; 43 stars, 24 sets
  without one, labelled by eye) and `tools/eval_catcher.py` (precision,
  recall, false-hit list, `--sweep` grid, `--raw` hit counts on unlabelled
  folders).
- `catcher.STAR` retuned (hue from 16, val 200, cluster 70, area up to 9000,
  fit 40 px / 0.35, area ratio 0.3-3.3, speed 40-200 px/s) with new
  options in `moving_targets`: `static_drop` (pixels set in all three
  frames are ignored), `edge_pairs` (a star entering at the field edge,
  seen in two frames, with direction, growth and speed guards),
  `target_area` and `core_min` (a target needs 2500 px and 400 px of body
  hue 24-34) and `skip_crate` (no target on a Founders crate). Score on the
  set: recall 13/43 -> 43/43, false hits 3 -> 0 (the old spec tapped a
  falling Founders crate twice). Holdout of 14 newer sets (all reviewed):
  6/6 star sets, 0 false hits (old spec 3/6).
- Star worker: when every tap of a check was skipped for other input (19%
  of tap rounds on 2026-12-04), it waits one settle period and looks again
  once with fresh frames (`star_catcher._retry_after_skip`); never re-uses
  the stale aim. Rebased onto the watcher host (`e0b8587`): the watcher
  tick (loggers, drone pause, Grainbow) still runs once per check after the
  first observe, never in the retry; retry taps use `passive_tap` from the
  star worker thread, which the stuck guard never records (excluded scope).
- Verified: full unit suite; new `tests/test_star_dataset.py` pins 43/43
  and 0 false hits and the edge/static/core guards; worker retry tests.
  The space-star fixture aim moved about 25 px (an orange ring joins the
  blob in frame 2; still on the sprite). Unverified: live behaviour,
  CPU cost (+12 ms per check offline), and false hits on floors or events
  the set does not cover (Deepsea, Beach, event tabs with gold pickups).

## 2026-12-05

### Deep Delve: retry a dropped main-menu tap (02:50)
- First diagnosis from a flight-recorder incident bundle
  (`20261205_010408563_auto_wf_contracts_delve_step3_click_template`): the
  main-menu tap at 01:04:07 came right after a Grainbow run, the frame 1.1 s
  later still showed the mine with the bomb panel, so step 3 (Contracts tile)
  failed and the run aborted. The tile step is now optional and an `if
  last_step_failed` branch taps the main menu once more before requiring the
  tile. Verified: workflow definitions validate, full suites. Unverified live.

## 2026-12-04

### Morning report (branch `exp/morning-report`, experiment branch, not deployed)
- Problem: finding out what the bot did overnight meant grepping a 70k-line log.
- Change: `features/report.py`, `tools/report.py`, `GET /api/report?hours=N`
  and a collapsed dashboard card summarise runs/prestiges, floors and star-floor
  time, stars and near misses, Grainbow outcomes, targets, bomb switches,
  workflow aborts and incident bundles, arbiter differences by kind, errors and
  restarts. Read-only; see DEVELOPMENT_NOTES "Morning report".
- Verified: `tests/test_report.py` (fixture excerpts), the Python and Node
  suites, `/api/report` through the Flask test client, and
  `tools/report.py --hours 8` against the live files. Not verified: the card in
  a browser.

### Watcher host and ui_nav (branch `exp/watchers`, merged and deployed 23:35)
- Problem: four passive checks were piggybacked inside
  `star_catcher.check_once` (super-star and rainbow-burst loggers,
  `drone_pause.watch`, `grainbow_check`), and every feature had its own
  "close the menu" helper.
- `features/watchers.py`: a registry of `Watcher(name, detect, every_s,
  needs_mine, act, trigger, priority, expires_s, cooldown_s, observe_only)`
  and `tick(frame, gray, on_mine)`, which runs the due detectors on one
  shared frame (`on_mine` worked out once). A hit goes to a lock-free
  `act`, to `workflows.queue_run` (with cooldown) or, in `observe_only`,
  only to the log. The Stars worker stays the host thread: its first frame
  is the tick frame. The four checks were moved into watchers as a pure
  refactor (same order, same log text); `grainbow_check()` is kept as
  `grainbow_detect()` plus `_grainbow()`. Per watcher status (runs, last
  hit, hits/hour, last error) goes to `state.watcher_status`, then to
  `/api/state` `star_catcher.watchers`, then to the Stars tile tooltip.
- `features/ui_nav.py`: `where(img)` (mine, floor_panel, main_menu,
  menu_page, unknown) from existing templates, and `back_to_mine()`, which
  re-checks after every tap and never taps on an unknown screen.
  `targets._close_page` now uses it (`max_steps=1`).
- Verified: full Python suite (634 tests) and every `node --test` file;
  new `tests/test_watchers.py`, `tests/test_ui_nav.py` (fixture frames
  from `tests/data`), plus watcher cases in `test_star_catcher.py` and
  `test_dashboard_status.cjs`. Behaviour equivalence was checked with a
  replay. 266 saved three-frame sets (saturn `temp/catch_debug` rainbow,
  rainbowfloor, super and near-miss sets, plus `tests/data/grainbow` and
  `tests/data/catcher`) went through the old and the new `check_once`,
  each once with the recorded drone mode and once preset to "grainbow",
  with a fake clock. The 532 checks gave identical statuses, log lines,
  passive taps and `queue_run` calls (diff empty).
- Deliberate differences, all on error or edge paths: an exception in one
  logger no longer skips the loggers after it in the same check. An
  exception in `_grainbow` is now logged as `[GRAINBOW] check error`
  instead of ending the check with `error: ...`. `targets._close_page`
  takes one more screenshot to verify the close. It also closes a floor
  panel that was left open, and logs `[NAV] back to mine: stopped on ...`
  when the mine does not show afterwards.
- Unverified: nothing ran live. Not deployed, not merged into
  `saturn-autoplay`.

### Flight recorder and watchers merged into saturn-autoplay (23:47)
- `exp/watchers` (f39f903) fast-forwarded and deployed after a Fable MERGE
  review; `exp/flight-recorder` (7dee0d4) merged after a Fable MERGE
  re-review and deployed with `FLIGHT_RECORDER_ENABLED` switched on in the
  local settings (see the entries below for both designs).

### Two guess/rainbow bugs found by the shadow arbiter (23:40)
- The shadow arbiter port (experiment branch exp/arbiter) disagreed with
  legacy in two places, both against owner rules:
  1. The Exp Bomb tiers still used a guessed floor below 60 (parked star
     floor or deepest reached): after an unseen contract jump it could start
     Exp on a shallow floor. Now any unread floor counts as unknown in
     manage_autofire (the applied bomb is kept until the banner/panel read).
  2. The star_floor step could move the miner off a drone-paused rainbow
     floor before its Grainbow run. It now skips while a pause mode is set
     and the Stars worker sees a rainbow (same test as the lootbug).
  Verified: full suite. No dedicated test for (1) yet (the arbiter branch
  has `test_legacy_acts_on_a_guess`); unverified live.

### Flight recorder, incident bundles and replay harness (merged and deployed 23:47, recorder on)
- Built on branch `exp/flight-recorder`; not on `saturn-autoplay`, not deployed,
  the live bot was not restarted. Overnight experiment from the architecture
  review: when a workflow aborts there was no record of what the bot saw.
- New `core/flight_recorder.py` (in-memory rings of captured frames, inputs
  and log lines; off by default, settings section "Flight Recorder"),
  incident bundles in `temp/incidents/` (on a workflow step abort and from the
  new dashboard button **Save incident**, `POST /api/incident`), and
  `core/replay.py` + `tools/replay.py` (saved frames through a feature
  function, taps recorded, never sent). Details: DEVELOPMENT_NOTES.md
  "Flight recorder & replay".
- Verified: `tests/test_replay.py` (11 tests: Grainbow fixture replay through
  the real `floors.grainbow_mark`, seams, ring limits, bundle round trip,
  rate limit/pruning, workflow abort hook, settings API, endpoint); full
  Python suite 627 OK; `node --test tests/*.cjs` 30 OK; overhead
  micro-benchmark (see notes). Unverified: a live run with the recorder on
  (bundle sizes and abort frequency overnight), the dashboard button in a
  browser.
- Review fixes (ITERATE): ring snapshots taken under the recorder lock;
  automatic bundles limited per workflow step (10 min) with their own
  quota; replay refuses to run in a bot process; `features/targets.py`
  files resolved under `settings.TEMP_DIR` (same live path); virtual
  `time.time` with timed bundle frames and `--slot` required for multi-slot
  bundles; startup and first-full-ring coverage log lines. Verified: 16
  tests in `tests/test_replay.py`, full suite 632 OK.

### Arbiter experiment, shadow mode (experiment branch `exp/arbiter`, not deployed)
- Problem (Fable architecture review): the floor, the auto-fire slot, the
  drone pause mode and the Chain toggle are decided by if-chains over private
  module memory and undeclared `state` flags; diagnosis is log archaeology.
- Change: `features/beliefs.py` (typed Belief(value, source, ts, exact)
  snapshot of the existing sources, read-only), `features/arbiter.py` (pure
  `decide(beliefs, intents, now)` porting the current policy, explicit floor
  priorities target > Grainbow hold > contract hold > star > floor Auto,
  time-boxed intents, owner rule "guessed floor: only safer actions" by
  construction), a shadow hook after the `exp_autofire` step (journal
  `temp/decisions.jsonl`, rotated at 5 MB, 2 kept; `[ARBITER] shadow differs:`
  only on disagreement), `GET /api/arbiter` and a "Why?" dashboard card.
  `floors.manage_autofire` records its decision in `floors.last_trace`
  (record only). No behaviour change.
- Verified: `tests/test_arbiter.py` (table of the test_autoplay /
  test_targets / test_drone_pause scenarios, a 21k-case parity grid against
  `floors.wanted_bomb`, helper parity, journal rotation, shadow logging);
  full Python suite and the JavaScript tests.
- Review follow-up (same day): rebased on 0c39cd6 (legacy now agrees on
  guessed floors); the bomb rules moved to `features/bomb_policy.py`, called
  by both legacy and the arbiter (no behaviour change: the legacy tests
  pass unchanged); intents without a real deadline no longer carry a fake
  lease; stale bomb counts and an unseen auto-fire slot are guesses;
  `desired_floor` is a floor, `hold` or `free`; the star_floor step is
  compared too; a difference is logged when it changes (the journal counts
  repeats); the dashboard read changes no memory.
- Unverified: never run live; the disagreement rate on saturn is unknown.
### Dev ergonomics: settings registry and recognition inspector (experiment branch, not deployed)
- Branch `exp/dev-ergonomics` on the fork; not merged into `saturn-autoplay`,
  not deployed, bot not restarted, no adb used.
- Problem: a setting needed edits in five places (settings, validation, API
  defaults, JS hints, overrides), and nobody could see why a template missed.
- Change A: `config/registry.py` declares the BOMB_* settings once; defaults,
  validation rules, override application, API defaults, the new
  `GET /api/config/schema` and the dashboard Bomb Stock section (label, note,
  hint, unit, select for the pause mode) are generated from it. Other sections
  stay on the old path; migration steps are in DEVELOPMENT_NOTES ("Adding a setting").
- Change B: `core.vision.find_template_detail`, `web/inspector_api.py` and the
  "Recognition Inspector" dashboard card run a template against the cached
  screenshot or an uploaded PNG and show score, box, second candidate and ROI.
  It never captures a frame.
- Verified: `tests/test_registry.py` golden test (output captured from the old
  code), `tests/test_inspector.py`, node tests; full Python and node suites
  green. Unverified: the new dashboard card and Bomb Stock form in a real
  browser against the live bot.

### Destructive bombs and Chain only on a read floor (23:35)
- Found by the Fable architecture review: `manage_autofire` used
  `current_floor()`, which falls back to the deepest floor reached. After an
  unseen contract jump up, a guessed 60+ could switch auto-fire to
  Mega/Infinity and run Chain on a shallow floor, against the owner rule
  "only safer actions on a guessed floor". Now a guessed floor >= the
  destruct floor counts as unknown (the applied bomb is kept), and Chain
  changes only when the floor is read (`detect_floor.known_floor`).
  Verified: unit test `test_guessed_deep_floor_changes_nothing` (guess keeps
  Exp and Chain; a read 64 picks Mega and runs Chain); full suite.

### Gild 4 queued; star floors follow the veins a gild is short of (23:20)
- Gild Statue 3 bought 22:50:15. New target row "Gild Statue 4 (Meteorite)"
  (wiki: Space veins 11.63k, Meteorite 863.81m, 1500 gems).
- Owner 2026-12-04 23:10: if a gild misses particular veins, prefer star
  floors in that range (as with Virtual). New `target_upgrade` option
  `veins` (zone of the row's first cost; Gild 3 Virtual, Gild 4 Space).
  When a page check finds that cost short, `targets.vein_prefer()` returns
  the zone's floors (`ore_map.VEIN_ZONES`: Virtual 19-24, Space 25-30, Cloud
  31-36, Atomic 37-42, Deepsea 43-48, Beach 49-54) and the star_floor step
  uses it instead of `prefer_floors`; a changed preference re-picks the
  star floor at once (`[WF] star_floor: ... (prefer 25-30: Space veins short)`).
  Verified: unit tests (zone map, preference set/cleared). Unverified live:
  the first Space re-pick (expected within 5 min of the first Gild 4 check).

### Star taps go out on rainbow floors (22:40)
- Owner: star taps should not wait while a rainbow shows; they do not
  interfere with Grainbow. `star_catcher.check_once` still runs
  `grainbow_check` (queues the run on a paused rainbow floor) but no longer
  returns before tapping. The lootbug still waits on such floors.
  Verified: unit tests. Unverified live: that a star tap never ends a
  drone pause before the Grainbow run.

### Grainbow: act on the first rainbow check (22:25)
- Owner: if a lasting rainbow can be detected, a rainbow can; with the pause
  mode set, act at once. The Stars worker now queues the run on the first
  check (every 2 s, 3 frames) whose frames are all rainbow while a pause
  mode is set (was: frozen, or rainbow for 4 s). Reaction about 2-3 s.

### Star chasing, Virtual zone first (22:15)
- Owner: switch to star chasing; star priority Virtual zone first (its veins
  feed Gild 3), otherwise the highest. floor_manager star_floor: mode
  after_world1 (World 1 is cleared: follow the World 1 star floors for the
  rest of the run, buff or not), new option `prefer_floors` "19-24"
  (`floors.pick_sign`: deepest star floor inside the range, else the
  deepest). Grainbow hunting and its reaction run unchanged; only the floor
  preference changed. While parked, contract jumps wait (floor hold).

### Grainbow: 5 s between runs (22:05)
- Owner 22:00 "stuck" on floor 27: not stuck - the contract hold kept the
  miner on floor 27 and each new rock set came up rainbow and paused again;
  every run cleared its set (frames show the collection), but the 30 s
  minimum between runs left each new set waiting. Now 5 s (about one run).

### Targets: a failed page check releases the target (22:00)
- Owner asked whether star tracking during the buff was off. It was blocked:
  21:48:34 the Beach target's page check missed its row, which left the
  target armed; it farmed floor 50 from 21:49:56 and star parking logged
  "paused for a targeted upgrade" until a good check at 21:54:03 found
  veins short and released it.
- Now any failed page check (row not found, page did not open) releases the
  target and waits check_every_s, like a short veins/gems cost.

### Floor tracking: contract jumps, restored floors, audit "behind", floor_confirm step
- First audit evening (20:04-21:41, 13 panel checks): 4 of 7 exact values
  right. Two wrong ones were restored floors after a bot restart (63 ->
  64, 54 -> 59: the miner kept descending while the bot restarted) that a
  look had "confirmed", but looks only confirm the ore pair. The third
  (banner 53, panel 61 seven seconds later) was lag: after a contract jump
  floor Auto descends about a floor a second and the open panel hides the
  banners. The automator passed on two owner cases: the contract floor
  button jumps (63 -> 5 at 20:50, 64 -> 30 at 21:30) were noticed late
  because the Contracts page hides the banner, and after a restart on a
  drone-paused rainbow Space floor (21:36) floor 30 stayed stale for
  minutes (no banner, the picture matches no profile).
- Change: (1) the contract floor button's number is read at the tap
  (white digits on red, "floor" font; colour and grayscale) and noted as
  the exact floor ("contract", learned like a floor tap). (2) A restored
  floor stays approximate after a pair-level look. (3) The audit records
  the tracked value's age; deeper and at most 15 s old counts as "behind",
  not "wrong" (`floor_check` value gains `|age_s`; the tool reports it).
  (4) New workflow step `floor_confirm` (`min_stale_s`, default 60): a
  Floor Select read when the floor has been unknown or stale that long, on
  the mine only, never on a possibly drone-paused rainbow floor (any tap
  can end the pause before the Grainbow marks). Wired into `floor_manager`
  as its third step (`min_stale_s` 60) at the automator's request.
- Verified: 46 tests in `tests/test_detect_floor.py` (contract frames in
  `tests/data/contracts/` read 23/30 in colour and gray, off-centre by up
  to 4 px), related suites, 30 JS tests.

### Grainbow: react to the pause mode; guessed floors change nothing (22:00)
- Owner: base the reaction on whether a pause mode is on - destroying the
  ores of a paused floor is never unwanted - and be careful with decisions
  on a fallback floor guess (only fall back to safer actions).
- Reaction (Stars worker): a drone pause mode set (last classified mode not
  off) and a rainbow that is frozen or stays 4 s -> Grainbow run. No floor
  gate. Star taps and the lootbug wait while such a rainbow shows.
- `grainbow_hunting()` returns None when the floor is only a guess (stale
  estimate, deepest-floor fallback; the contract-hold guess is gone): then
  the pause mode, the Chain pause and the hunting auto-fire choice are left
  as they are. Only a fresh floor (banner/panel) switches them.
- Floor 30 (21:30-21:38, stale "30?" after a restart) and the unseen 20:50
  contract jump were passed to the floor-tracking agent.

### Grainbow: stale floor deadlock fixed; stuck-pause safety net (21:50)
- Owner 21:38: frozen on floor 30 (a moving Space floor). After the 21:36
  restart the tracker restored "30?" as stale; current_floor() skips stale
  values and fell back to the deepest floor (64), so hunting was off; a
  paused floor shows no banner, so it stayed stale; the guard kept the pause
  mode on (rainbow showing) -> paused for good.
- The hunting gate now uses the stale estimate before the deepest floor.
  Safety net in the Stars worker: a pause mode set and a rainbow lasting
  20 s queues the Grainbow run even when not hunting.

### Grainbow: "after" shots at once; Transmuter damage was on (21:45)
- 21:29 instance (rainbow floor 43, paused ~10 s): frame 2 (before Plenty)
  already showed floor 44. Owner: the game option "Make Transmuter Bomb Do
  No Damage" was OFF, so the Transmuter's own hit cleared the cheap floor;
  owner switched it ON at 21:40. The marks still applied: the panel showed
  +1.52m Lapis bars and +654k Quartz bars (owner: the panel lists ores, then
  bars, then veins, then stars, top to bottom).
- "After" shots now at once and 0.7 s after the rainbow is gone (+1.5 s and
  +4 s showed floors 49 and 53).

### Grainbow: five screenshots per instance (21:30)
- Owner: collect before/after shots to see the collected resources (top
  right panel) and whether the Transmuter applied (bars after the clear, its
  markers on the rocks). Saved in temp/grainbow/<stamp>_<stage>.png:
  1_detect, 2_transmuter_off (right after the Transmuter's 0.6 s, before
  Plenty fires), 3_plenty_off, 4_after (1.5 s after the rainbow is gone),
  5_after (4 s after). 300 files kept. 21:01:30 instance already showed one
  charge each spent (Plenty 1394 -> 1393, Transmuter 1033 -> 1032).

### Grainbow detection: persistence instead of stillness; guards (21:05)
- Owner: detection failed on floor 59 (animated snow) and after something
  moved it (the freebie bug). Log 20:49-20:51: floor 59 paused and rainbow
  but snowflakes moved 4260 px (threshold 150); then a contract jump to
  floor 5 went unseen by the tracker (still 63), so the floor manager saw
  "not hunting" and switched the pause mode off (20:50:46); the lootbug was
  tapped at 20:50:48. The "Drones Paused on Rainbow Floors" label is the
  mode button's caption, shown whenever a mode is set: not a pause sign.
- Trigger: frozen (as before) OR a rainbow that stays 4 s on a hunting floor
  (cheap floors clear in about 1 s while the drones run). The workflow
  re-check now needs rainbow on 3 fresh frames (motion only logged). A
  false trigger only marks a rainbow floor.
- Guards: the pause mode is never switched off while a rainbow shows; the
  2 min contract-floor hold counts as hunting; the lootbug waits while a
  rainbow floor shows during hunting; star taps wait while a rainbow shows.
- Tests: snow fixture (tests/data/grainbow/snow_*), persistence trigger,
  hold gate, mode guard, no-rainbow case. 603 Python tests pass.

### Grainbow: Transmuter on auto-fire while hunting with an excess stock (20:55)
- First live instance 20:44:37: rainbow floor 39 frozen (0 px), queued and
  started at once, "cleared by Plenty in 4.0s, 0 hold(s)".
- Owner: while hunting, put the Transmuter on auto-fire when its stock is at
  BOMB_EXCESS, until BOMB_EXCESS - BOMB_EXCESS_RANGE (its damage is off in
  the game options, so it cannot spoil a Golden Rainbow floor); otherwise
  auto-fire stays off (`floors.hunt_bomb`). The protocol switches it off
  first and the floor manager puts it back on its next run.
- Each instance now also logs the charge counts after the protocol, so a
  fired Transmuter + Plenty shows in the log line.

### Grainbow hunting switched on; floor clear speeds (20:45)
- Measured 20:38 (bot paused, auto-fire off, Chain running, drones
  running, pause mode off), time per floor from the banners: 21-31 0.2-0.8
  s, 46-54 0.4-0.9 s, 55-60 ~1.4 s average, 61 5.1 s, 62 6.4 s, 63 37.9 s
  (64 deepest). Owner: "cheap" = cleared within 3 ticks (minimum respawn
  times); up to 60 is near instant. Frames: saturn ~/scratch/mining_ab/run3_*.
- Local config (`config/user_settings.json`, backup in ~/scratch):
  `bombs.BOMB_GRAINBOW_MAX_FLOOR` 60, `bombs.BOMB_GRAINBOW_PAUSE_MODE`
  "rainbow" (plain Rainbow floors too, for faster feedback). Workflow
  `grainbow_fire` switched on (persists in temp/workflow_auto.json).

### Grainbow response = owner protocol; Chain on while hunting; instances logged (20:40)
- Owner protocol replaces the wait-and-see finisher: auto-fire off ->
  Transmuter on 0.6 s (Plenty selected meanwhile; the slot follows the
  selection only while auto-fire is off) -> off/on: Plenty 0.6 s (Infinity
  selected meanwhile) -> off. Then, only while the rainbow is still there
  (two frames without rainbow = gone): Infinity on auto-fire plus
  alternating 0.6 s centre holds (450,480)/(450,820) until it is gone, then
  Infinity off. Infinity and clicks are not scarce, so no waiting. After 60
  s: pause mode off for 3 min.
- The Stars worker queues the run on the first frozen-rainbow check (the
  workflow re-checks on 3 fresh frames): detection under ~3 s; the action
  lock adds 0-1 s usually, up to ~33 s behind an event visit.
- While hunting, the Chain bomb pause is kept running (owner: the drone
  pause stops it too, so its drawbacks do not apply).
- Every instance: `[GRAINBOW] floor N: <outcome> in Xs, H hold(s), charges
  before {...}` and metric `grainbow` "floor|outcome|seconds|holds".
- Detection covers plain Rainbow floors too (same rainbow + frozen look), so
  `BOMB_GRAINBOW_PAUSE_MODE` "rainbow" gives faster feedback.
- Verified: tests for the tap order, Infinity only when needed, alternating
  holds, timeout release, metric. Not live-verified.

### Floor tracking: accuracy audit, new-floor collection, two fixes
- Owner (evening): before relying on the tracked floor, can we tell
  whether it has been right? A log audit 08:13-17:55 (1250 floor changes,
  1135 from banners) found 10 exact values a Floor Select read corrected:
  5 missed banners (one or two floors behind), 1 odd/even look, 1 deep-jump
  guard stall after a prestige (banner 5 on floor 1 waited), 1 look that
  matched unprofiled floor 48 to Space 29-30, 1 confirmed guard wait, and
  1 unexplained 39 -> 36 (log rotated before it could be traced). Panel
  reads that agreed were not logged, so no rate could be computed.
- Change: every Floor Select read now scores the tracker (agree / wrong /
  approx-*; `[FLOOR] panel check: ...`; metric `floor_check` in
  `temp/metrics.csv`; tally on the Floor tile). A wrong exact floor saves
  the last mine frame to `temp/floor_audit/`. `tools/audit_floor_tracking.py
  [--since ...]` prints the rate and the misses. Fixes: a doubtful deep
  banner is also confirmed by the next floors (17 then 18), within 30 s;
  a look no longer moves an exact floor that has no profile.
- Passive collection: on floors without a shipped profile (45+), a banner
  now schedules a sample 4 s later (dropped if the floor changes), learned
  into the profiles and kept as a full frame in `temp/floor_new/` (3 per
  floor) together with the floor's first banner. `tools/build_floor_profiles.py
  ~/scratch/floor_samples temp/floor_new --banners` ships them.
- Verified: 39 tests in `tests/test_detect_floor.py`, related suites, 30 JS
  tests; shadow run 20:00-20:02 against the live cache (no errors, matched
  the live 39 -> 41 move). Unverified: the audit rate over a day.

### Grainbow hunting on cheap floors (20:10)
- Owner design: auto-fire cannot be stopped fast enough when a Golden
  Rainbow floor appears (the owner's own manual play relied on a ~300 ms
  reaction), so hunting keeps auto-fire OFF on cheap floors (up to
  `BOMB_GRAINBOW_MAX_FLOOR`, default 30) and sets the drone pause mode to
  `BOMB_GRAINBOW_PAUSE_MODE` (grainbow). Deeper, or with the workflow off,
  the floor manager sets the pause mode to off (never left on unhandled).
- Detection (cheapest viable): the Stars worker's existing 3 frames per
  check. A rainbow floor (rainbow_burst in every frame) with at most
  `BOMB_GRAINBOW_FROZEN_PX` (150) changed px between frames on two checks in
  a row = drones paused. Saved sets: 51/62 paused sets (02:55-05:05) at
  0-150 px, all 98 later sets with drones running at 443+ px. While a floor
  looks paused the star taps wait (any mine tap ends the pause).
- Response (`grainbow_fire`, "Grainbow: hunt on cheap floors", off by
  default): re-check on 3 fresh frames, one Transmuter + one Plenty via the
  farm pulse (auto-fire on 0.6 s each; the fire mode button is never
  touched, the rotation needs Fire All), wait 5 s; still paused: two 0.6 s
  centre holds (450,480) and (450,820), wait 10 s; still paused: pause mode
  off for 3 min. The bomb rotation stays the carpet-bombing fallback.
- Verified: 590 Python + 30 JS tests (detector on saved paused/running
  frames, hunting gate, cleared / finished-by-holds / released paths). Not
  live-verified: no Golden Rainbow floor since the build; whether the game's
  "Make Transmuter Bomb Do No Damage" option is on was not checked.

### Auto-fire state read from the screen; deep-floor mining tests (19:20)
- Bug: the floor manager trusted its memory of the auto-fired bomb. A test
  script killed mid-run left auto-fire off (19:06) and the bot kept
  reporting Mega "unchanged". Now, whenever the bomb panel is visible, it
  reads Stop/Auto and the slot icon (`slot_bomb`); a different known bomb or
  auto-fire off drops the memory so the wanted bomb is applied again (an
  unsure slot read is left alone). Test: founders-on frame while Mega is
  remembered -> re-applied.
- Owner-requested mining tests on floor 64 (Ultra crit+ only / Health +500%,
  Chain running), clears per 45 s, two reps: Mega auto-fire 5+5, with a
  centre hold 6+6; Founders 2+1 / hold 0+1; auto-fire off, drones running
  0+0 / hold 1+1; drones paused + auto-fire off 0+0 / hold 1+1. A centre
  hold at (450,650) shows the pickaxe radius (most of the field). Frames on
  saturn ~/scratch/mining_ab. Shallow (Grainbow-hunting) floors not measured.

### Event collection every 120 s (19:00)
- Hybrid path mode live test (event agent): 16 slots in 11.5 s, 0.72 s/slot
  vs ~0.78 hold mode. It measured ~8 spawns/min (3 -> 15 ores in 82 s);
  visits 150-180 s apart arrived at 19-21 of 22 slots, so longer gaps may
  overflow. `event_collect` interval 150 -> 120 s.

### Event collection: hybrid path mode on by default (live test 19:20)
- Live test of the hybrid (paused bot, Fight page only, scratch copy of
  71fdfbb): `18 hold(s) (2 path gesture(s)) on 16 slot(s) in 3 pass(es),
  11.5s, 15 slot(s) occupied on arrival, 0 still occupied`; each
  three-Bauble gesture took 0.91-0.94 s (three holds ~1.8 s). 0.72 s per
  slot against 0.75-0.95 s (typically ~0.78) in the last 12 live hold-mode
  visits; the saving grows with the share of plain Baubles (6 of 15 here),
  and heavy ores cost the same as in hold mode.
- The shipped `event_collect` step now uses `mode: "path"`, `dwell_ms: 260`
  (`config/config_workflows.py`; the live checkout has no
  `config/user_workflows.json`). Set `mode` to "hold" in the editor to go
  back.
- Spawn rate seen while waiting for the field to fill: 3 -> 15 ores in
  82 s (~8/min, not the ~6/min assumed). Live visits arrive at 19-21 of 22
  slots after 150-180 s gaps, so gaps above ~170 s probably overflow the
  field (oldest ore overwritten). Interval left at 150 s for the automator
  to decide (proposal: 120 s).

### Event collection: hybrid path mode, off by default (automator approval 17:50, live test 18:30)
- Live after the cache fix (deployed 17:42): `21 hold(s) on 20 slot(s) in
  3 pass(es), 14.4s, 19 slot(s) occupied on arrival` (21-24 s before).
  Star worker unchanged after the `_blob_list` crop (near-miss and
  super-candidate lines as before).
- New `event_collect` step option `mode: "path"` (default "hold"). One
  finger walks each column over the plain (blue) Baubles in segments of at
  most 4 stops and 1 s of dwell (`segments`), resting `dwell_ms` (260) on
  each; every other ore (`plain_bauble` false: golden, brown, Cookies,
  Bells) gets a classic `hold_ms` hold. `core.tapper.path` sends one
  `input motionevent DOWN/MOVE/UP` script under the input gate and sends an
  UP if the script fails. Safety (automator's rules): the slots
  (250|650, 1077) and (250|650, 1157), over mine HUD controls when the page
  closes, are never in a path and get single holds after their own fresh
  page check; every action starts only after a Fight-page frame captured
  during the end of the previous one; the series stops at the first failed
  check, on cancel, and (both modes) when "Pause after current" is set.
  WebUI editor fields Mode / Dwell per Ore; validation `mode` hold|path,
  `dwell_ms` 50-1000.
- Live test 18:30 of the first version (heavy ores as 780 ms one-ore
  gestures, paused bot, Fight page only): `23 hold(s) (18 path gesture(s))
  on 21 slot(s) in 4 pass(es), 21.7s, 19 occupied on arrival, 0 still
  occupied`; all gestures ended cleanly, but 14 of 19 ores were heavy
  (golden Baubles, Gingerbread, Milk & Cookies), so it was slower than
  holds. Hence the hybrid; not pushed and not on by default until a live
  test of the hybrid.
- Verified: 581 Python tests (segments skip risky slots, one column, <= 4
  stops / 1 s; long stop alone; plain-Bauble colour test on a live frame
  `tests/data/event/event_fight_golden_ores.png`; hybrid paths only plain
  Baubles and holds golden ores; UP after a failed script; risky slots held
  singly after a fresh frame; no gesture after a non-Fight frame; pause
  stops between segments), 30 JS tests.

### Destructive bombs from floor 60, Chain pause by depth, Deep Delve threshold + floor hold (18:50)
- Owner: from about floor 60 resource bombs are slow and wasteful. From
  `BOMB_DESTRUCT_FLOOR` (60) the floor manager puts Mega or Infinity
  (more charges) on auto-fire, ahead of the Exp Bomb and Plenty/Transmuter;
  it stays on one until it is below `BOMB_DESTRUCT_MIN` (50); both below:
  the Founders bomb, back to Mega/Infinity from 3x the min. Star parking
  and target farming keep their own rules.
- New auto-fire slot templates for Mega, Infinity and Founders (captured
  live 18:25 with the bot paused; fixtures `tests/data/floors/autofire_on_*`).
  `floors.slot_bomb` takes the best-scoring template: the Exp template
  scores 0.78 on the Megabomb, above AF_SLOT_THR 0.7.
- Toggle fix: the bomb panel button at (525,1332) with the Chain icon is the
  **Chain bomb pause**, not the Cherry toggle (same look for every
  selection). The real "Auto bomber consumes cherry stacks" toggle sits
  right of the auto-fire Stop/Auto button (~(187,1077)); `drone_pause`
  now keeps that one green and sets the Chain pause by depth (owner:
  paused on low floors so it does not interfere with the specialty bombs,
  running from BOMB_DESTRUCT_FLOOR). Templates renamed `chain_*`, new
  `cherry_*` cut from live frames.
- Deep Delve: jumps only while the larger of Plenty/Transmuter is at
  BOMB_EXCESS (stays live down to excess - range; condition
  `delve_active`), and the jump holds floor Auto off for 2 min
  (click_template `hold_floor_s`, read by the floor Auto guard).
- Verified: 575 Python + 30 JS tests; slot templates checked against the
  five live fixtures. Not yet live-verified at the time of writing.

### Contracts: Deep Delve workflow (18:10)
- Owner request: a contracts-only workflow for deep delves while the
  resource bombs overflow. `contracts_delve` (every 90 s, off by default):
  Menu -> Contracts -> Complete -> the current contract's floor button
  (skipped while parked for the Auto-catch buff or farming a target,
  `floor_free`) -> close. It buys nothing.
- While it is on, `floors.delve_on()` makes the floor manager keep Plenty or
  the Transmuter on auto-fire while either has charges, ahead of the Exp
  Bomb, ignoring BOMB_EXCESS and a queued target's saving (an armed target
  and star-floor parking still switch them off); an empty resource bomb on
  auto-fire is swapped for the other.
- Verified: 573 Python tests (new `test_delve_keeps_resource_bombs`),
  `load_workflow_definitions()` accepts it. Switched on live by the owner's
  request; first live runs: see below once logged.

### Event collection: snowflake analysis cached per frame, field crop (17:45)
- First live run of the change above (17:38): `26 hold(s) on 22 slot(s)
  ... 23.6s, 21 slot(s) occupied on arrival ... 3 snowflake tap(s) (blue 2,
  gold 1)`: flakes caught, but not faster. The window re-analysed all three
  frames with three specs for every hold: 0.23 s per hold on saturn.
- Now each frame's blob lists are cached in the window, and
  `catcher._blob_list` works on the spec's field plus the 2 px dilation
  margin instead of the whole frame (2.4x faster; also used by the star
  worker). 0.034 s per hold on saturn.
- Verified: 572 Python tests (new: one analysis per frame and spec, crop
  matches the full frame); the cropped and full-frame `_blob_list` agree on
  107 frames x 5 specs (two centroids differ in the 3rd decimal).
- In-game tests (paused bot, Fight page, owner OK via the automator): see
  DEVELOPMENT_NOTES "Event ores: taps, holds and drags".

### Event collection: page check overlapped with the hold, snowflakes from the hold frames, golden flakes (owner 17:30)
- Measured (saturn bot.log 16:48-17:19): `event_collect` took ~28 s every
  ~165 s (22 s in the step: ~24 holds of 500 ms, a fresh PNG screencap of
  ~0.19 s before every hold since the 09:43 fix, and a 0.9 s three-frame
  snowflake look after every pass; 0-2 flake taps per visit). ADB shell
  round trip ~0.05 s.
- Now the frame that must show the Fight page before the next hold is
  captured during the last 0.22 s of the current hold (same frame age at the
  next hold as before, ~0.2 s less per hold). Those frames feed a rolling
  three-frame snowflake window, so flakes are watched during the whole visit
  and tapped between holds; the per-pass looks are gone (one final look
  stays). Expected step time ~14-16 s instead of 21-24 s (estimate, not yet
  measured live).
- Golden snowflakes (wiki Events Guide: x5+ value; Rainbow x25+) were never
  looked for: `catcher.FLAKE` only accepted light blue. New
  `catcher.GOLD_FLAKE` (gold hue) is tapped; falling blobs that are neither
  blue nor gold are logged as `[EVENT] falling non-blue/non-gold blob(s)
  (Rainbow snowflake?)` and saved as `temp/catch_debug/eventflake_*` (once
  a minute at most), not tapped. Flake specs now require a downward speed
  of 30 px/s ("fall"): rising "+125 Coins" text and ice-blast bubbles moved
  steadily enough to pass otherwise.
- The `[EVENT] collected` line now gives slots held, slots occupied on
  arrival, seconds since the last visit and flake taps per colour, to check
  the 150 s interval against the field cap.
- Verified: 570 Python tests (new: no hold after a non-Fight frame, capture
  inside the hold, arrival count, gold flake must fall, Rainbow candidate
  not tapped); replay of the 24 saved Fight-page frame sets from
  `temp/catch_debug`: the one real blue flake still found, no gold or
  Rainbow false positives. Not verified live yet; a golden flake has not
  been seen in a frame (assumed gold, not confirmed).

### Capped resource bombs fire while targets only wait for veins (owner 17:30)
- With only vein-bound targets left (Gild 3, Beach), `targets.saving()` said
  "saving for ..." and kept Plenty / Transmuter off at the cap. Now only an
  armed target blocks them; a queued one blocks only below the excess count
  (from 1050 per bomb the 1700-charge bank is already full).
- Verified: 566 Python tests.

### ws-scrcpy on saturn, tailnet only (owner 17:20)
- ws-scrcpy (browser scrcpy) set up outside the repo, see AUTOPLAY.md
  "Remote viewing": localhost-only bind patched in, `tailscale serve` on
  tailnet port 8000, launchd agent. Verified: 200 from atlas over the tailnet,
  connection refused on the LAN address. Viewer use not tried yet.

### Dashboard over Tailscale (owner 17:10)
- `web/security.py` treated only loopback, link-local and private addresses
  as trusted; Tailscale's 100.64.0.0/10 is neither private nor global in
  Python, so the owner's phone (mercury, tailnet) would get 403 away from
  home. Tailscale ranges are now trusted like the LAN (origin checks
  unchanged). Verified: security tests (100.85.x / 100.104.x / fd7a:... allowed,
  100.128.0.1 and 100.63.255.255 refused), 566 Python tests.

### Rotation Battery -> Gem -> Cherry -> Battery -> D20; capped Plenty used while farming (owner 14:10)
- Owner: with 100+ Cherry charges the free bombs went to the Gem bomb. Each
  fired Cherry makes the next bomb free, so `bomb_gem_chain` now fires
  Battery, Gem, Cherry, Battery again, D20 (all Fire All, every select
  verified): the free bombs land on the Battery (cap growth).
- Farming used the Transmuter strictly (Plenty only when the Transmuter was
  empty), so a capped Plenty wasted its recharge. `floors.farm_bomb()`:
  Plenty while it is at the excess count (from BOMB_EXCESS 1050 down to
  950), else the Transmuter.
- Verified: 566 Python tests (FarmBombTest). Live 14:08 (counts read from
  frames): start gem 32 / cherry 367 / battery 32 / d20 130; Battery -> 0;
  Gem -> 0; Cherry 378 fired -> 0; Battery again (2 own charges) -> gem 96,
  cherry 94, d20 233 (about 94 Battery effects from the free bombs); D20 ->
  gem 152, cherry 150, battery 56. Live 14:08 farming: Plenty (capped) on
  auto-fire. The first run (14:05) stopped at the Cherry select: a menu was
  over the panel (event_collect closed it next), not the new order.

### Targets: recheck 30 s after a purchase; Workshop rows every 2 min (owner 13:55)
- Owner saw the Megabomb row affordable while the target waited. Crops:
  13:46 Twinklestone 1.08m/3.38m (short, read right), 13:51 17.3m -> bought
  (2/6). Bars on the farm floor rise fast, so the 5 min page check left the
  row affordable for minutes. Now the page is looked at again 30 s after a
  purchase when more are wanted (`RECHECK_AFTER_BUY_S`), and the three
  World 2 Workshop targets check every 120 s.
- Live 13:53: cherry toggle green, right toggle running, pause mode off.

### "Auto bomber consumes cherry stacks" kept off (owner 13:50)
- Owner: the green "II" button beside the fire-mode button (about
  (525,1332)) must always be green (the auto bomber does not consume Cherry
  stacks). Saved frames: green until 10:50, red from 10:55 (no logged bot tap
  there; restart, freebies, event collect and my Workshop probe ran in
  between). `drone_pause.TOGGLES` now holds both panel toggles (right drone
  toggle, cherry toggle) with pixel-exact templates; the auto-fire step
  switches either back whenever the bomb panel shows it in the unwanted look
  and logs `[GRAINBOW] ... -> switched back`.
- Verified: 565 Python tests; live result below.

### All World 2 Workshop rows as targets; farm pulse off (owner 13:45)
- Targets "Workshop Bomb Damage" (9/24, 15 purchases; Lapis, Quartz,
  Glacialite) and "Transmuter applies Plenty" (0/1; Thunderstone, Crabrock,
  Hailstone INFERRED from the ore order) after the Megabomb row. The latter's
  label wraps onto two lines: new step field `label_dy` (validation, WebUI)
  moves the row anchor (+20). Both rows read right on the 10:58 Workshop frame.
- Owner watched a farm pulse (select Transmuter, Auto on/off, Plenty on/off):
  disable it; a pulse belongs in a Grainbow workflow if anywhere, and should
  then use the single Fire button (the fire-mode button at about (658,1328)
  cycles Fire All / rapid / slow; the rotation needs Fire All). New setting
  `BOMB_FARM_PULSE` (default off): while a target farms, the Transmuter (else
  Plenty) goes on plain auto-fire regardless of the excess count or saving.
  A 100 s counter watch around the 13:41:37 pulse showed no clear -1 on the
  Transmuter (counts rise about 1 per 5 s; reads are noisy), so the pulse
  was not proven to fire anyway.
- Verified: 564 Python tests (pulse on/off, row reads), 30 JS tests.

### Deep runs: resource bombs before Exp; rotation excess clearing off; Megabomb target (owner 11:00)
- `floors.deep_run()` (auto_prestige switched off and World 1 cleared this
  run): Plenty / Transmuter take the auto-fire slot before the Exp Bomb
  whenever they may fire (from BOMB_EXCESS, down to excess - range; never
  while a target saves them or while parked).
- New setting `BOMB_EXCESS_CLEAR` (Bomb Stock section, default off): the
  rotation's extra Fire All of Basic / Mega / Infinity / Chain above
  BOMB_EXCESS runs only when it is on (owner: on deep clears their damage
  matters). `bomb_count_gt` without a value checks it. Megabomb added to that
  rotation pass (slot (501,1231), mega_bomb_tpl matched 0.996, count read
  1343) and to the condition's bomb list.
- Target "Megabomb Damage Mark" (Workshop World 2, 1/7 -> 6 purchases;
  Twinklestone, Sandcasium, Clamite), queued before the vein-bound Gild 3 /
  Beach. The `target_upgrade` workflow stays switched off (the owner's deep
  run): switching it on banks the resource bombs and moves the miner to
  the Twinklestone floors (47-48) once 1700 Plenty + Transmuter are banked.
- Verified: 562 Python tests (deep_run preference, excess clearing on/off,
  Megabomb row read on the live Workshop frame), 30 JS tests.

### Stray event holds paused the drones; Exp flip-flop on a low floor (owner 10:50)
- The right drone toggle showed "Drones Paused" from 09:42:26-09:43:33
  until 10:37 (saved catch_debug frames). Owner did not touch it, no star
  tap was near it. At 09:42 `event_collect` started on the Fight page, the
  page closed mid-pass and the remaining blind holds landed on the mine:
  the event grid slot (650,1077) is that toggle, row 1157 lies on bomb
  slots (selects a bomb). Fix: a fresh frame and Fight-page check before
  every hold. The auto-fire step resumes the toggle when it shows paused
  (`drone_pause.right_state` / `resume_right`, templates
  right_running/right_paused; probed: one tap toggles).
- Owner saw the Exp Bomb on auto-fire with an empty stock on a low floor
  while Plenty and Transmuter were at the cap: the floor used was the
  deepest floor reached (a contract jump had moved the miner up) and one or
  two regenerated Exp charges re-armed it every minute or two (log
  10:33-10:46: plenty, exp, plenty...). Now the floor is detect_floor's
  current floor when known, and the Exp Bomb starts only from
  EXP_START_MIN (100) charges (once on, down to 0).
- Verified: 560 Python tests (event stops at the first non-Fight frame,
  toggle looks on two live frames, EXP_START_MIN, current floor).

### One "we have excess" bomb count: settings BOMB_EXCESS 1050, BOMB_EXCESS_RANGE 100 (owner 10:10)
- New settings section "Bomb Stock" (WebUI, `config/settings.py`,
  validation, user_overrides): `BOMB_EXCESS` (1050) and `BOMB_EXCESS_RANGE`
  (100). Used by:
  - the bomb rotation: Basic / Infinity / Chain Fire All only above it
    (`bomb_count_gt` without a value; was a fixed 700);
  - the contract auto-fire: `exp_autofire` `resource_min` "excess":
    Plenty / Transmuter from 1050, off below 950 (was 700 / 600);
  - the Exp Bomb: tier "excess:1" fires on any floor from 1050 and stays on
    to 950 (was "900:1" with the 200 tier hysteresis, i.e. 900 / 700). The
    lower tiers (0:38, 300:19) keep the 200 hysteresis.
- Also: since 09:03 `exp_autofire` logged "switch not confirmed" every
  minute (re-switching each time): the Exp slot icon scored 0.799 against the
  0.8 slot threshold (animated spark). AF_SLOT_THR 0.7 (other slots score
  0.34 / 0.52 on that frame; fixture floors/autofire_on_exp_spark.png).
- Verified: 558 Python tests (excess tier and hysteresis, resource_min
  "excess", tier parsing), 30 JS tests. Note: bombs whose cap is below 1050
  would never count as excess (caps seen today: Basic/Chain 1329, Exp 1228+).

### Maxed (yellow) bomb counts were unreadable, so maxed bombs were never fired (owner 09:55)
- 09:51 rotation: `bomb_count_gt` read basic = None and chain = None (both
  1327, at the cap, yellow) and skipped them; Infinity (753, white) fired.
  The yellow ink rule (r >= 140, b < r - 60) dropped the shaded half of the
  digits ("3" split into two glyphs). New rule like the green one: r and g
  >= 110, |r - g| < 30, b < r / 2.
- Verified: a live frame now reads all 8 slots (gem 207 ... basic 1327, chain
  1327, exp 1182); new fixture tests/data/metrics/bomb_panel_maxed_yellow_1327.png
  in `test_maxed_yellow_counts`; existing green/white count tests unchanged;
  558 Python tests.

### Dashboard Auto toggles survive a restart (my deploy at 08:14 lost the deep run)
- Deploying b945156 restarted the bot; per-workflow Auto toggles lived only
  in memory, so `auto_prestige` came back ON (`enabled_default`) and
  prestiged the owner's deep run at 08:15:26 (level 137 after 100.7 min).
  Switched `auto_prestige` and `target_upgrade` off again at 08:17.
- Fix: `toggle_wf` writes `temp/workflow_auto.json` ({slug: bool}); a new
  runtime entry (start-up or workflow reload) takes the saved toggle over
  `enabled_default`. The live file was seeded with the current toggles
  before the restart. Verified: 557 Python tests (new
  WorkflowAutoPersistTest); live: both stayed off after the restart.

### Deep-run progression: star parking only with the buff, resource bombs from 700, verified bomb selection (owner 08:00)
- Owner paused prestige for a deep run and switched `target_upgrade` off. A
  manual Contracts run at 07:43 did not move the floor: `star_floor` mode
  `after_world1` parks on a World 1 star floor for the rest of the run once
  floor 42 is reached, and that hold (`floor_free` false) skips the contract
  floor tap.
- `star_floor` new mode `buff_only` (now the shipped setting): the climb rule
  for the whole run, so the miner parks (deepest World 1 star floor >= 19)
  only while the Auto-catch buff runs; otherwise floor Auto and the contract
  jumps move freely. A failed "no star floor >= 19" look is retried after
  SIGN_RECHECK_S instead of only at a new depth.
- `exp_autofire` new `resource_min` (now 700, `resource_bombs` true): the
  larger of Plenty / Transmuter fires for contracts from 700 charges, off
  below 600, while parked, and while `targets.saving()` is set (a target
  armed, or `target_upgrade` switched on with a purchase still to make). So
  switching the target workflow back on banks the charges again.
- Owner suspected a stray Fire All spent a Plenty stock (Plenty+Transmuter
  2464 at 06:43, 1886 at 07:23; the bot was paused by the owner 06:48-07:16).
  The log shows every bot Fire All right after a successful select tap, but a
  select tap that hits yet does not register would fire the previous
  selection, which after the auto-fire step is Plenty, Transmuter or Exp.
  New `click_template` option `verify_selected`: the tapped slot must show the
  gold selection frame (BGR 75,196,236, measured on a live frame), one more
  tap, else the step fails and the workflow aborts before Fire All. Set on
  every select step of `bomb_gem_chain` and `bomb_rotation_fire`.
- Verified: 556 Python tests (new: buff_only parking, resource_min
  hysteresis and saving, targets.saving, the selection frame on synthetic
  frames, verify retry/fail, rotation selects all verified), 30 JS tests;
  `bomb_select` found the selection frame on a live wf_scr frame. Not yet
  verified live: the first Fire All after deploy, buff_only switching.

### ROOT CAUSE of the poor runs (02:54-05:05): the G.Rainbow drone pause froze mining
- Poor runs went on after the floor-Auto fix (04:29 level 55, 04:40 level 67, 04:51
  level 71). Live at 05:00: floor 9, floor Auto on, but the mine field had 0
  changed pixels over 2-6 s. No miner was visible, static rainbow stars
  covered the floor, and only gold and XP crept up. Dismissing an "Event
  Buddy" popup changed nothing.
- Test (bot paused, 05:05): `drone_pause.set_mode('off')` (it was
  `grainbow`). Within 3 s the mine moved (36285 px changed), the rainbow
  overlay went, the rocks-to-unlock counter fell 14 -> 11, and the level went
  61 -> 62.
- So the "Drones Paused on G.Rainbow Floors" mode I set at 00:15 paused the
  drones, and with them all rock damage, on floors the game counts as Golden
  Rainbow. The floor never cleared (owner: only a floor clear or a manual tap
  ends the pause), and each run stalled until `prestige_check` fired on "no
  level-up". The bot never reacted: the pause button's icon does not change
  during an active pause (classify stayed `grainbow`, distance 0.0).
- Corrections to earlier notes: the static rainbow stars over a paused floor are
  most likely the Rainbow floor's own look, so some "rainbow bursts" and
  "rainbow for Ns" lines were probably Rainbow floors, not a drone shower. Such
  floors seem far more frequent than the wiki suggests (unverified).
- State now: drone pause mode **off** (05:05). The floor-Auto changes were real
  fixes but not the main cause.
- Verified: the first full run with the pause off ended 05:25:41 at best
  level 136 after 22.2 min, base PP/h 8.4e5 (the best clean rate so far).
- Not built yet (owner to decide): a safe Grainbow release. Detect the active
  pause as a mine field with no motion for a few seconds while a pause mode is
  set, fire Transmuter + Plenty, then release with the manual tap (target
  unknown). Until then the mode stays off.

### Floor tracking: false "unusual banner" flags explained
- Automator review of the first three `_UNUSUAL` frames: none is a special
  floor. Two (floor 6, 03:51 and 04:22) carry a black bomb-rotation
  notification strip across the ore-split row; one (03:00:21, logged as
  floor 18) is a banner under the drone's rainbow shower that really reads
  "Floor 13": a misread from before `ad0a8d7`, which now rejects that frame
  (not opaque) and would also have asked for a second frame (13 -> 18).
- Change: when more than 30% of the split row is near-black (normal banners
  at most 22%, the strip frames 35% and 50%), only the "Floor NN" box is
  compared. The two strip frames now score 0.5.
- Verified: 30 tests in `tests/test_detect_floor.py`; the three saved frames.

### Floor tracking: ignore fading banners, confirm deep jumps
- Automator report: `[FLOOR] floor 89 (banner; was 39)` at 04:06:22, put
  right by a panel read 42 s later. The saved crop shows the banner fading
  out: the mine shows through the box and turned the "3" into an "8".
- Change: a banner is read only while its "Floor NN" box fill is opaque
  (BGR within 4 of (41,40,52); 226 of 229 live banners and all 44 sweep
  banners are within 1; the fading ones were 7.8 and 14.7); and a banner
  more than 2 floors below a known floor counts only when a second frame
  shows the same number (`[FLOOR] banner reads floor N ... waiting for a
  second frame`).
- Verified: replay of the 229 saved banner crops: 227 read as before, the
  two fading ones rejected; 44/44 sweep banners; 29 tests.

### Floor Auto guard: own frame when the shared one is stale (poor runs 02:54-03:48)
- Watcher 04:00: three runs prestiged at level 63-70 after 12-16 min (base PP/h
  3e3-7e3; normal is about 131 at 5e5). Cause: floor Auto stayed off for
  12-20 min. It was found off and restored only at 03:14:40 and 03:32:03, so
  the miner stalled and `prestige_check` fired on "no level-up for 2 min".
  It's not the target arms: each `target_upgrade` run took about 10 s.
- What turns Auto off: a prestige, and the Contracts workflow's contract-floor
  jump (owner request; it moves the miner to the contract ore's floor). The
  guard is meant to restore Auto about 30 s later (seen at 04:08:58 ->
  04:09:23). But the guard only read the cached `game_scr` frame (max 30 s
  old), which the Lootbug worker refreshes. While that worker waits (e.g.
  `Founders check due soon/pending`), every check returns "unknown" and does
  nothing.
- Change (`features/floor_auto.py`): with no recent cached frame the guard
  takes its own screenshot. Results say `unknown (no frame)` or `unknown
  (toggle not visible)`, and every change of the result is logged as
  `[FLOOR_AUTO] check: <result> (was ...)` (80e5957).
- Test: `test_no_cached_frame_takes_a_fresh_one`. Full suite OK.
- Live after the fix: the 04:12:31 prestige read `on` 50 s later (the run
  before it reached level 136 in 24.2 min, base PP/h 7.7e5). A contract
  jump at about 04:19: `busy` 04:19:18 (lock held) -> `unknown (toggle not
  visible)` 04:19:28 (menu) -> restored 04:19:59. Whether the stale cache
  explains all of the earlier 12-20 min is not proven; watch for any
  `[FLOOR_AUTO] check:` result other than `on` lasting more than 2 min.

### Target crops pruned by age, not name
- `temp/targets/` kept the 30 newest crops by sorted file name, so every
  `Gild_...` crop was deleted before any `Transmuter_...` or `Unlock_...`
  crop: no Gild crop survived. Now it prunes by modification time.
  Test: `CropPruneTest`.
- Beach veins crop at 03:07: Deepsea veins 261/11275 (7 at 00:42, about
  105/h, before the 2x spawn rate had much effect), bars 0/125m each.

### Target queue: a step waiting for veins/gems no longer blocks the next; Beach veins queued
- Problem: target steps run strictly in order. Gild Statue 3 waits for gems
  (1146/1400) and Virtual veins, and blocked any row queued after it.
- Change (`features/workflows.py` `_step_target_upgrade`):
  - An earlier unfinished step inside its veins/gems wait
    (`targets.waiting_nonbar`) no longer blocks later steps.
  - Only one target is armed at a time (`targets.armed_name()`, saved or
    held). The armed one keeps ticking; every other step logs `queued
    behind X (armed)`.
- Queued after Gild 3: **Unlock Beach Zone Veins** (Deepsea veins 11275 +
  two 125m bars). The bar names Sandcasium + Clamite are inferred from the
  pattern (Deepsea unlock = Atomic veins + Lapis + Quartz; Spawn Rate = gems
  + Glacialite + Twinklestone); the icons are grey and lavender. Farm floor
  50. Unverified: check the target crop once it farms.
- Watchers live check: the Founders follow-up ran at 03:00:12 (`trigger
  'bomb_spend_cherry' (queued by a feature, normal) ran after 10s wait (2
  attempt(s)) -> ok`). A second claim queued while one was pending was
  coalesced (`dropped as duplicate`).
- Test: `test_a_step_waiting_for_gems_does_not_block_the_next`. Full suite OK.

### Deepsea Vein Spawn Rate 2x bought; target re-arm loop fixed
- 02:04 floor 48 reached; Glacialite met by 02:20; 02:31 `[TARGET] bought
  Deepsea Vein Spawn Rate 2x (1/1)` (500 gems spent, owner-approved). Prestige
  followed at 02:31 (level 142 after 109.7 min).
- Bug: Gild Statue 3 then armed, found veins/gems short, released, and
  re-armed on the next tick. Arming resets the page timer, so it opened
  Construct about every 70 s and briefly held prestige each time
  (02:31-02:59).
- Change (`features/targets.py`): a short non-bar cost blocks re-arming for
  `check_every_s` (`_blocked_until`; `waiting for a non-bar cost (veins/gems;
  next look in N s)`).
- Test: `test_non_bar_cost_short_releases` checks no page and no arming on
  the next tick.
- Pitfall for agents: `obelisk-bot restart` can leave `bot.log` shorter, so a
  wait that greps `sed -n "$S,\$p"` from a saved line number misses
  later lines. Follow the log with `tail -F` instead.

### Floor tracking: flag banners unlike the floor's usual banner (Grainbow groundwork)
- Automator request (00:5x): can the banner tell Golden / Rainbow floors?
  No such banner has been seen yet, so `detect_floor` now compares every
  banner's opaque parts with the sweep's banner of the same floor
  (`images/floors/banners.npz`, `tools/build_floor_profiles.py --banners`),
  keeps a crop per floor change in `temp/floor_banners/`, and logs / saves /
  publishes (`state.floor_banner_unusual`) one that differs by more than 8.
- Verified: normal banners 0.0-2.5 (15 live banners, 3 test frames); a
  recoloured split row is flagged once and saved; 26 tests in
  `tests/test_detect_floor.py`.
- Live first full climb (00:54-01:12, floors 1 -> 42): 34 of 41 changes
  from banners, 3 panel reads, 2 exact looks, 2 skipped between frames;
  banner crops 0.8-2.5 from their reference, no unusual banner.

### Grainbow: the lasting-rainbow trigger removed
- 00:15-00:56: `grainbow_fire` ran 16 times on "the mine stays rainbow".
  Every saved `rainbowfloor_*` set shows the drone's rainbow-star shower,
  which can last 8-26 s, not a rainbow floor. The shower twinkles in place:
  rainbow-mask overlap between the first and last frame is 0.93-0.99,
  against 0.88 for a static floor, so overlap can't separate them. The cost
  was 2 charges each.
- Change: the Stars worker no longer queues `grainbow_fire` for a lasting
  rainbow; the `[CATCH] rainbow for Ns` line stays as a log. The only
  trigger is the drone pause button changing its look. Better signal to
  build: the floor-change banner (`detect_floor.read_banner`), if Golden or
  Rainbow floors are named there.

### Target arm gate: an unread bomb count is not zero
- 00:54 `waiting for bomb charges (984/1700)` while the panel showed Plenty
  1238 + Transmuter 987. The animated Plenty icon covered the first digit, so
  the reader returned None. The restart at 00:44 had cleared the stored
  value, so the gate summed Plenty as 0.
- Change (`features/targets.py` tick): when a count is missing it re-reads
  up to twice on fresh frames (0.5 s apart). The gate only sums when both
  counts have been read since the start, otherwise `waiting for bomb
  charges (not read yet: plenty)`. Moving the digit band lower made the
  reader worse on 9 saved frames, so the crop is unchanged.
- Test: `test_an_unread_count_is_not_zero`. Full suite: 540 OK.

### Deepsea veins bought; next Research row queued
- 00:40:54 `[TARGET] bought Unlock Deepsea Zone Veins (1/1)`, about 5 h earlier
  than the 23:44 estimate (the pulsed farm kept speeding up). The hold was
  released and the run prestiged at 00:42 (level 142 after 158.9 min).
- Construct > Research now shows **Unlock Beach Zone Veins** (Deepsea veins
  7/11275, two bars 0/125m: grey and lavender icons, not identified) and
  **Deepsea Vein Spawn Rate 2x** (gems 1070/500 met, Glacialite + Twinklestone
  0/85.2m). New row templates `research_deepsea_spawn_rate_tpl`,
  `research_beach_veins_tpl`; frame `tests/data/targets/research_after_deepsea.png`.
- Queue: Deepsea Vein Spawn Rate 2x (floor 48, 50/50 Glacialite/Twinklestone;
  spends 500 gems, owner-approved for Construct) -> Gild Statue 3. Beach
  veins is not queued: 11275 Deepsea veins will take long, and a waiting step
  would block the gild behind it.
- Tests: `ResearchAfterDeepseaTest`. Full suite: 539 OK.

### Grainbow: drone pause mode recognised and watched
- Owner (00:15): the bomb panel's top-middle button pauses the drones on
  Golden / Rainbow / G.Rainbow floors (first half of Grainbow); the pause ends
  at the floor clear or a manual tap. Cycled it with the bot paused: four
  modes; it was **off**. The icons are pixel-exact.
- New `features/drone_pause.py`: `classify` (mean colour distance to the
  four templates, a match below 1.5), `watch` (star worker: logs
  `[GRAINBOW] drone pause mode: X` on changes, and saves the frame when the
  panel is open but the button matches no mode, to learn what an active
  pause looks like), and `set_mode` (taps until the wanted mode).
- The button next to the bomb Auto toggle (about (190,1075)) is a different,
  two-state drone toggle. Switching it set off the rainbow-star shower at
  once, so the shower is that drone.
- In-game setting changed (owner wants Grainbow): drone pause mode set from
  **off** to **G.Rainbow** at 00:15 with `set_mode` (3 taps, confirmed
  pixel-exact). To undo: one tap on the button (G.Rainbow -> off).
- Second half (the bot's part): new helper workflow `grainbow_fire` (a
  close-menu step and the new `farm_pulse` step: `floors.farm_pulse(force=True)`
  fires one Transmuter + one Plenty now). The Stars worker queues it (urgent,
  expires 60 s, at most once a minute) when the pause button matches no mode
  while a pause mode is set (maybe an active pause), or when every frame has
  been rainbow for 8 s. Log: `[GRAINBOW] <reason> -> fire Transmuter + Plenty
  (queued)`. The pause ends at the floor clear (owner), so the bot does not
  release it. The normal auto-fire step restores its choice afterwards.
- Tests: `tests/test_drone_pause.py` (synthetic frames with the real icons,
  the on_active trigger, and the workflow validating). Full suite: 538 OK;
  JS 30 pass.
- Unverified: what an active pause looks like, and whether a Golden Rainbow
  floor reads as rainbow (8 s) on screen. The first `[GRAINBOW]` trigger
  needs checking: did Transmuter + Plenty fire, and did the floor pay out?

## 2026-12-03

### Floor tracking (state.current_floor)
- Owner (22:00): a floor watcher like the level watcher, holding the
  current floor. The HUD shows no floor number (the box by the floor arrows
  is the rock counter), so `features/detect_floor.py` tracks it from: the
  floor-change banner ("Floor NN", read about twice a second from frames
  other workers cached, no capture), every Floor Select read and floor tap
  the bot already makes, and prestiges (floor 1); between those a colour
  look at the play area matches per-floor profiles on ore pairs. Workflow
  conditions `floor_eq/gte/lte` (False while unknown or stale), Floor tile,
  `detect_floor` settings section and startup switch, metric `floor`.
  Read-only: no taps, no action lock. Existing floor logic
  (`floors.current_floor()`, Exp Bomb rule, targets) is unchanged.
- Data: a labelled sweep of floors 1-44 taken by the automator session
  (22:39-22:54, bot paused, target hold kept; `~/scratch/floor_samples/` on
  saturn). Profiles: `images/floors/profiles.npz` via
  `tools/build_floor_profiles.py` (.npz because the repo ignores all JSON).
  New `floor` digit font (`images/digits/floor/`) and banner word template.
- Commits `b896305` (tracking, hooks, UI), `9db2549` (banner, pair looks,
  tool, docs), `2498df7` (shipped profiles), `afcabca` (per-pair jump count).
- Verified offline: 21 tests in `tests/test_detect_floor.py`; related
  Python suites and all 30 JS tests pass. Banner reads: 44/44 sweep
  floors (one first-pass frame had no banner) and 26/26 banners in 7 h of
  saved star-catcher frames. Looks, leave-one-out on the sweep: ore pair
  right on 129 of 131 frames (2 misses are neighbouring pairs that share
  Obsidian). Replay over those 7 h followed the floor 17 farm, the 21:25
  climb and a contract jump to Virtual 23/24.
- Shadow run 23:00-23:05 against the live bot's cached frames (scratch
  state dir, captures forbidden): settled on "44?" (pair 43-44 at 0.07-0.09
  vs 0.75 for the next pair; the miner farmed 44), 22 confirming looks, 4
  skipped menu frames; 407 PNG decodes and 6.6 s CPU in 300 s (about 2% of
  one core). It showed jump candidates must be counted per ore pair (the
  closer floor inside a pair flips), fixed with a test.
- Unverified: live banner hit rate with the Stars worker's frames, look
  decisions on Space floors during a climb, floors 45+ (no profiles yet).

### Farming: pulse the resource bombs instead of continuous auto-fire
- Problem: the Deepsea target farmed floor 44 with Transmuter on the game's
  auto-fire. Measured at 23:07, auto-fire spends about 1.3 charges/s:
  Transmuter went 599 -> 514 in 60 s, and was empty at about 23:12. The
  owner says only one Plenty, Exp or Transmuter applies per rock set. A
  floor-44 rock set lasts more than 2 min (rock positions sampled every 5 s,
  23:08-23:11), so nearly every charge was wasted. Meanwhile Plenty sat at
  its cap (1234), wasting its recharge.
- Measured (bot paused, 23:12): switching auto-fire on for 0.3 s or 1.5 s
  fires exactly one charge. The counter updates about 1 s later.
- Change: `floors.manage_autofire` hands farming to the new `farm_pulse`.
  Auto-fire stays off. About every 50 s (each `floor_manager` check) it
  selects Transmuter and then Plenty, switching auto-fire on for 0.6 s each.
  Each pulse is confirmed by Stop disappearing (it retries the Stop tap), and
  a bomb with 0 charges is skipped. Log:
  `[FLOORS] farm pulse: Transmuter Bomb + Bomb of Plenty fired once (floor N, charges before {...})`.
  After the farm ends, the normal auto-fire logic takes over again.
- Yield before the change: Lapis 819k -> 2.30m and Quartz 14k -> 691k from
  22:32 to 23:00, about 53k and 24k a minute. At that rate the 85.2m costs
  would take about 26 h and 58 h. Measured with the pulse (23:16-23:44,
  Transmuter + Plenty once per check): Lapis 24.5m -> 30.4m and Quartz
  17.1m -> 22.2m, about 210k and 182k a minute (4x and 7.5x). Charges now
  rise (Transmuter 107 -> 384 by 23:46). Expected completion about
  05:30-06:00. (Between 23:00 and 23:16 Lapis also jumped 2.3m -> 24.5m,
  probably Craft All turning stocked ore into bars.)
- Tests: `tests/test_targets.py` FarmPulseTest, a fake auto-fire switch
  covering the pulse, the not-due case and an empty bomb. Full suite: 510 OK.

### Star catcher: constant-velocity matching (space floors); super-star logger
- Problem (owner, 22:30): on floor 30 (Space, the background scrolls) one star
  was caught and three were missed. The saved near-miss frames (22:20-22:28)
  show why. The grey glyph cuts the gold body into 2-3 blobs, and a small
  sparkle trails about 45 px behind. Nearest-neighbour pairing then matched
  star to sparkle, the velocity flipped, and the direction test failed. The
  frame gap is also about 0.45 s, not 0.25 s (each screencap takes ~0.2 s).
- Change (`features/catcher.py`):
  - **Clustering:** STAR blobs within 50 px are merged (area-weighted
    centroid). Area cap 7000.
  - **Constant-velocity fit:** for each frame-1/frame-2 pair moving at
    40-600 px/s, the frame-0 position is predicted and must fit within
    12 px or 35% of the step. The best fit wins.
  - **Static rejection:** every matched blob must have left its spot in the
    other two frames.
  - **Size:** areas must stay within 2× between frames.
  - **Timing:** the real capture times are used for the gaps and the
    aim-ahead.
  - **Debug cap:** `temp/catch_debug` keeps the newest 240 files per kind
    (it had reached 219 MB).
- On the 152 saved mine near-miss sets: old matcher 0 targets, new matcher 5.
  All 5 are real stars (the 4 floor-30 misses plus one at 17:40). A contact
  sheet of the first version showed rock swaps and lava as false targets.
  The static rule and the size rule removed all of them.
- Super stars: the wiki (Stargazing) says they come from 1 in 100 star spawns
  and are the main Stargazing upgrade currency, but never describes their
  look. Its currency icon (`File:Super_Star.png`) is a pale blue star with a
  violet rim (OpenCV hue ~113). New loose logger `catcher.SUPER`:
  - matches any bright colour but gold, star-sized, steady drift;
  - logs `[CATCH] super-star candidate(s) at ..., hue [...]` and saves
    `temp/catch_debug/super_*` at most every 2 min;
  - does not tap. It fired on 4 of 152 saved sets, all rock swaps.
  - Later the same night: blobs carry their circular mean hue, and SUPER
    needs the hue to stay within 15 across the three frames (pink Quartz
    -> blue Lapis swaps). Its field starts at y 280, below the World 2
    floor-modifier box. On floor 44, chance alignments of Lapis rocks
    (hue ~113, the same as the icon) still slip through: 4 of the first
    6 saved candidates were noise of that kind.
- Rainbow burst: I scored the floor sweep frames (floors 1-44, 22:39-22:54)
  with the Rainbow-Floor Bombs detector (`rainbow_check` defaults). No floor
  is rainbow by itself. The detector fires only on floors 16, 17 and 27, and
  only in one frame each: a diagonal shower of rainbow stars (top-left to
  bottom-right) that is gone 5 s later. It's probably a star being collected
  (auto-catch or a super star), but that's unconfirmed. The upstream
  workflow would false-trigger on it. New `catcher.log_rainbow_burst()` (star
  worker) logs `[CATCH] rainbow burst on the mine (...)` and saves
  `temp/catch_debug/rainbow_*` at most every 2 min, to learn when it happens.
- Tests: `tests/test_autoplay.py` CatcherTest has a space-floor star (one
  target), a rock swap (none), timestamped gaps and the super-star logger
  (synthetic blue disc). `tests/test_screenshot_consumers.py` now sets the
  new 45 s miss grace to 0 in the "valid frame without match" test. Full
  suite: 505 OK.
- Unverified live: tap hit rate on space floors, and what a super star
  really looks like. Check the `super_*` sets.

### Game-running flicker: grace period before marking the game stopped
- Problem: `is_game_running` matches the HUD icon (ROI 8,3,48,43) and flipped
  to stopped on single misses with score 0.46-0.78 on healthy frames (17
  `True -> False` changes, 26 "game not running -> skipping" ticks since
  14:30); the next scan recovered 15 s later. Each flicker skipped one
  lootbug/workflow tick.
- Change: `core/game_state.py` keeps a running game as running until template
  misses have persisted 45 s (`_MISS_GRACE_S`); a hit resets the streak; a
  game already marked stopped is unchanged; failed captures still mark it
  stopped at once.
- Verified: `tests/test_game_state.py` (4 tests, mocked frames). Not
  verified live (needs a bot restart, which the main session schedules).
  `tests/test_lootbug.py` errors in this venv (cv2/numpy import) with or
  without the change.

### Working rules: reply to the owner in English
- Owner (2026-12-03): the "Communicate with the user in German" line came
  from upstream; agents on this fork talk to the owner in English. Removed it
  from AGENTS.md; project files stay English as before.
- Verified: docs-only change, re-read the Language Policy section.

### Gild Statue bought; two-tap buy buttons
- 21:40 all Gild costs met (Obsidian 710m/410m, gems 1694/1300); the bot's
  tap only armed the button (orange, mean BGR 64,133,229), which still
  counted as lit ("Buy tapped, no visible change"). Confirmed by hand at
  21:41 (owner approved the gild): "Gilded Statue of Appetite", Bomb Cap
  Multiplier 1.5x, Banked Freebie Cap +2; gems 1694 -> 394; a Whale pet card
  dropped. Purchase written to temp/targets.json; the hold was released.
- `targets.check_page`: a button that turns orange after the tap gets a
  second (confirm) tap; orange no longer counts as lit.
- Verified: tests on the lit / armed / dark Statues frames, two-tap flow.

### Fix: miner climbed off the farm floor after a bot restart
- Owner (21:27): the bot started climbing. The 21:25 deploy restart emptied
  the in-memory floor hold; the floor Auto guard (15 s after start) turned
  Auto on and the miner went 17 -> 32 before the target step moved it back
  (21:26:46). Prestige stayed held.
- The farm floor is saved in temp/targets.json (`_farm_floor`, cleared by a
  prestige or release); the floor guard restores the prestige and floor
  holds from it before its first check, and the target step counts it as
  reached.
- Verified: unit test (hold restored in a fresh process; cleared by a
  prestige); live: no climb across the deploy restart.

### Resource farming: Buy All in World 1, craft-chance contracts
- Owner (21:30): while gathering, grab the resource upgrades; in World 1
  simply Buy All (negligible cost for almost all resources); in resource
  mode also buy the extra-crafting contract rows.
- Craft + Buy is pickaxe-only only when farming past floor 42 (new
  condition `target_farming_w2`); World 1 farming keeps Buy All.
- `contracts_buy` pass 3 under `target_farming`: buy up Triple Craft Chance
  and 10x Craft Chance (not strict). It can take points before pass 1 has
  maxed Prestige Point Gain; prestige is held while farming anyway.
- Verified: tests, workflow validation. Unverified live: pass 3 purchases.

### Targets: bank about 1700 bomb charges before farming
- Owner (20:55): wait for a significant stockpile of resource bombs before a
  farming task; the Gild (armed at 1456) ran out and will take a while. Cap
  is now 1061 per bomb.
- `min_charges` 1700 for the queued Deepsea target and as the default for
  new target steps (executor, editor). The armed Gild is unchanged.

### Triggered workflows and the Watchers section (watchers proposal, stages 1 and 2)
- Merged into saturn-autoplay (d393b29) and deployed 21:43 after the Gild.
  First checks: no errors; `/api/state` marks auto_prestige, floor_manager
  and target_upgrade `display: watch`; first hit `[WATCH] floor_manager: hit
  (auto-fire switched to exp); 1 today` matches the workflow's action. Still
  to see: a Founders follow-up `trigger ... ran after Ns wait` line, a
  prestige hit, the dashboard card itself, one day of wait/lateness data.
- Branch `watchers-impl` (on top of the reviewed proposal): `a853073`
  (stage 1), `be1f143` (stage 2), `a5da70c` and `d0ebf7c` (lateness record), plus this
  docs commit. Not merged into `saturn-autoplay` and not deployed yet.
- Stage 1, trigger queue (`features/workflows.py`): runs queued by
  `queue_run` (Founders -> `bomb_spend_cherry`) and the new
  `trigger_workflow` step stay queued until they run: retried while the lock
  is busy (as before) and now also while the game is down (every 30 s, was
  dropped), expiring after 600 s of unpaused time (pause stops the clock),
  with every expiry and drop logged. One pending run per target (a trigger
  during the target's own run queues one further run). `urgent` priority
  makes Smart Craft yield at once (`state.workflows_waiting_urgent`). The
  scheduler checks the queue between due workflows. Each triggered run logs
  its wait. Load-time validation rejects trigger cycles. Editor: new step
  type "Trigger Workflow". Dashboard: a triggered helper appears in the
  Workflows list as "on trigger: <source>" with its last wait and outcome.
- Stage 2, Watchers section: `"display": "watch"` (editor field "Dashboard
  Display") moves a check-first workflow from the Workflows list to a new
  Watchers card: "watching every 60 s · last hit ... · N today", no
  countdown. Hits (`[WATCH] <slug>: hit (...)`) persist in
  `temp/watch_hits.json`; lateness behind the due time is recorded for the
  stage 3 decision.
- Live configuration change on deploy (in-code defaults, saturn has no
  `user_workflows.json`): `auto_prestige`, `floor_manager` and
  `target_upgrade` get `'display': 'watch'`. Dashboard only; intervals,
  steps and locking are unchanged. No settings were added or changed.
- Behaviour changes on deploy: a Founders follow-up queued while the game
  is down now waits instead of being dropped; the follow-up may run between
  two due workflows instead of only at the start of a tick; new log lines
  (see AUTOPLAY.md, "Healthy signs").
- Stage 3 (watcher thread) not built: its gate is not met. The missing
  evidence is listed in WATCHERS_PROPOSAL.md, Staging.
- Verified: `tests/test_triggers.py` (11 tests, including the two "Done
  when" regression tests), `tests/test_watch_display.py` (7),
  `tests/test_smart_craft.py` (urgent yield), the updated queue tests in
  `tests/test_autoplay.py`, two new dashboard tests in
  `tests/test_dashboard_status.cjs`; full Python suite and all JS tests
  pass; the in-code workflow defaults validate. Unverified: everything live
  (no run on saturn yet).

### Fix: Founders follow-up runs dropped while the lock was busy
- Reported by the star-catcher agent: Founders queues `bomb_spend_cherry`
  (`workflows.queue_run`) while it still holds the action lock; the run
  came back "busy" and the manual queue forgot it. Six of seven follow-ups
  on 2026-12-03 (11:41, 16:11, 17:04, 17:58, 18:54, 19:46) never ran.
- Feature-queued runs that find the lock busy are retried after
  `WORKFLOWS_BUSY_RETRY_S`, for up to 10 min (`FEATURE_QUEUE_MAX_AGE_S`);
  dashboard clicks unchanged; master off clears them.
- Verified: unit test (busy -> retry after the delay, ok -> forgotten, too
  old -> dropped). Unverified live: the next Founders claim's follow-up.

### Fix: prestige taken right after a bot restart during a target
- Owner (20:40): it prestiged while it should wait for Obsidian. Log: the
  20:34:51 deploy restart; Auto-Prestige ran at 20:35:55, the target step
  only at 20:36:21 (it restores the hold from temp/targets.json on its first
  tick), so about 10 min of Obsidian on floor 17 was lost.
- `prestige_check` now also holds when temp/targets.json names an armed
  target and an enabled workflow contains that target step (turning the
  workflow off still frees prestige).
- Verified: unit test (held with the saved state before the target step
  runs; free when the workflow is off).

### Bomb rotation: one pass, the plain bombs only above 700
- Owner (20:45): lower workflow/lock time; one pass of the four main bombs
  (the next run handles the residue, no capacity pressure); Basic, Infinity
  and Chain only when above 700 charges.
- `bomb_rotation_fire`: one `bomb_gem_chain` call (was a Battery first and
  three calls); Basic / Infinity / Chain each behind the new if-condition
  `bomb_count_gt` (bomb slot, value; fresh frame, cnt digit font).
- Run time was 47-49 s (19:31-20:17 runs); expected about 13-15 s.
- Verified: condition test on a live panel frame (Basic 169 > 100 true,
  > 700 false), workflow validation. Unverified live: the new run time.

### Targets in sequence: Gild Statue, then the Deepsea veins
- Owner (20:20): go ahead with the Gild (gems 1338/1300 now), then the
  Deepsea vein unlock on Construct Research (early World 2 collection).
- `target_upgrade` page `construct_statues` (anchor: the cost box's gem
  icon; Gild Statue button at (708,1265); costs veins / bar / gems; a
  covered page after the tap is saved, not counted). The Gild bar is
  Obsidian (icon colour matched within 1), farm floor 17.
- Several target steps run in order (later ones log "queued behind");
  a finished target no longer releases another target's hold.
- A target whose farm floor lies past World 1 reads the deepest floor itself
  (the auto-fire step stops after floor 42).
- Verified: 20 target tests on live frames (statues costs veins met / Obsidian
  short / gems met; gems short on the 17:20 frame). Unverified live: whether
  Gild Statue asks for confirmation; the floor 44 move on the World 2 tab.
- While a Statues (gem-cost) target is armed, banked lootbugs are not looted
  (their Buy Checked would spend the gems the Gild needs; 1338 vs 1300).

### Stars worker: catch stars without the action lock (branch `star-catcher-worker`)
- Merged into saturn-autoplay (d282c19) and deployed 20:29. First 12 min:
  1 tap, 0 skipped, 0 failed, no errors; near misses were the Magma lava
  glow and ore rocks (not tapped). Skip rate under load not measured yet.
- Owner (20:00): the 5 s `catch_stars` workflow exposed a timer and could
  not run beside other workflows; a visible star is never behind a button,
  so a star tap needs no action lock. Stars become a worker with a dashboard
  toggle; watchers for everything else are written up in
  [WATCHERS_PROPOSAL.md](WATCHERS_PROPOSAL.md) for later.
- New `features/star_catcher.py` (Controls "Stars", tile "Stars", startup
  default on, `STAR_CATCHER_INTERVAL_S` 2 s, `STAR_CATCHER_SETTLE_S` 0.6 s,
  Settings section "Stars"). One frame per check; two more only on the mine.
- New input gate in `core/tapper.py`: every `adb shell input` goes through
  `send_input` (one command at a time, so a tap never lands inside a hold);
  `passive_tap` drops a tap when other input was sent since shortly before
  its frames. `core/scroll.py` and the `hold_and_wiggle` step use it.
- `catcher.STAR_EXCLUDE` also covers the ore counters, the bomb cauldron
  icon and the bomb panel's tab row (they reach into the mine field while
  the panel is open). `catch_stars` is off by default and kept for manual
  runs; the live bot uses the in-code workflow defaults (no local
  `user_workflows.json`), so no local file change is needed.
- Verified: 17 new tests (`tests/test_star_catcher.py`: no overlap with a
  running hold, stale aims dropped, worker off/paused/not on the mine, pause
  during the frames, settings round trip), 201 Python tests in the touched
  areas and the 28 JavaScript tests; `floors.on_mine` is true on a live frame
  with the bomb panel open. Unverified: live catches beside the bomb
  rotation, the skip rate during busy workflows, and screencap load
  (three frames every 2 s while on the mine).

### Lootbug: loot the bank
- Owner (19:50): lootbug not working, festive skin? The "7" in the left
  column: queued lootbugs? Yes: no lootbug was tapped after 10:17; the game
  banks them (wiki Lootbugs page: "Banked Lootbug Cap ... maximum amount of
  stored lootbugs"). Tapping "All" twice looted 10 (gems 1250 -> 1252); the
  buff dialog was closed without buying (no manual gem spend).
- The scan taps "All" twice when the counter shows on the mine (not with a
  menu or an open dialog), then runs the usual Buy Checked step. Buy
  template is now the "Buy Checked" label without the gem total.
- Festive (Christmas) lootbug skins exist (wiki); crawling lootbugs with
  that skin would not match the old templates. Not seen yet.
- Verified: 451 Python tests (bank counter 1.0 on the mine, ignored on the
  Upgrades page and without a bank). Unverified: the Buy Checked label on a
  bank dialog once the loot summary has faded (0.67 under the summary).

### Targeted upgrades: farm bars for one Workshop / Construct row
- Owner (17:30): hold prestige as long as a target needs; Buy All may be
  suspended for pickaxe-only buying; keep an explicit floor -> ore map
  (80% floor preferred, a shared 50/50 floor when two bars come from one
  pair); World 2 Workshop rows wait for the Deepsea veins.
- New `features/ore_map.py` (wiki Floors pairs 1-72, split rule checked on
  floors 7-9 in game), `features/targets.py` and the `target_upgrade` step /
  workflow (on by default, first target Transmuter Bomb Multi 9x > 10x:
  Beepboopium, Radion-73, Cranium -> floor 40, then 42). Hooks: prestige
  check held, Craft + Buy pickaxe-only while farming (`target_farming`; the
  climb keeps Buy All), floor Auto guard,
  star following and the contract floor tap (`floor_free`) yield, auto-fire
  Transmuter (else Plenty) while farming. Templates: Construct tile, row
  labels for Transmuter Bomb Multi and Unlock Deepsea Zone Veins.
- Verified: 450 Python tests (16 new on live frames: row read, cost colours,
  lit Buy, panel current floor, ore map, arming / climbing / farming / done
  flow), 28 JavaScript tests, schema validation. Live 19:10-19:47: armed,
  page reads, floor 40 -> 39 -> 42 as costs turned white (Radion-73 met
  after 6 min on floor 40). Follow-up: the armed state is kept in
  temp/targets.json ("_armed"), so a bot restart mid-farm keeps holding
  prestige even when the bank is below min_charges.
- Result: Transmuter Bomb Multi 9x > 10x bought 19:53 after 18 min of
  farming (floor 40 19:35, 39 19:42, 42 19:47); the target step now idles
  "done". Bars overshot about 8x, so farming time per target is short.

### Toggle: Plenty/Transmuter off outright
- Owner (17:10): bank Bomb of Plenty and Transmuter charges (target about
  1200) for targeted Workshop/Construct upgrades; everything else unchanged.
- `exp_autofire` step `resource_bombs` (editor "Use Plenty/Transmuter";
  missing = on). Off: the slot is off whenever the Exp rule does not fire;
  the log says "resource bombs disabled". Shipped default for
  `floor_manager` is now off.
- Checked: star following reads only the World 1 tab (`signs on [9, 19,
  29]` at 16:51 after the owner's 4th star landed in World 2), so no change.
- Verified: 434 Python, 28 JavaScript tests. Unverified live: the first
  run without the bombs (contract Prestige Point Gain still 5/5?).

### Exp Bomb by floor and stock (tiers)
- Owner (16:00): Exp timing should follow the floor (it sets the XP per
  charge), not the level; the floor depends on the charge counts.
- `exp_autofire` `exp_floor_tiers` "0:38,300:19,900:1": Exp from floor 38
  with under 300 charges, from 19 (star floors) with 300+, anywhere with
  900+; 200 hysteresis. Floor = parked star floor, else deepest reached.
  Last count is kept when the bomb panel is closed.
- Data used: Exp stock 0 at 15:41 -> 163 at 15:50 (about 20-30/min supply);
  320 charges burnt in about 8 min of auto-fire.
- Verified: 434 Python, 28 JavaScript tests, schema validation.

### Follow star floors after floor 42, auto-fire off while parked, catcher near-miss frames
- Owner (15:45): once floor 42 is reached (clearing optional), follow the
  deepest World 1 star floor for the rest of the run, with or without the
  Auto-catch buff (the bot's catcher taps the stars); World 2 only by
  accident. While parked, Plenty/Transmuter off; Exp on if the level is
  high enough. A star moving bottom-right to top-left was missed twice.
- `star_floor` after floor 42: moves to the deepest sign floor, stays,
  re-picks after two telescope misses (signs move) and every 10 min; the
  floor Auto guard keeps the hold meanwhile. World 1 done = floor 42
  reached (metric `world1_reached_min`); the deepest-floor read runs every
  60 s from floor 36 so floor 42 is caught before World 2.
- `exp_autofire`: "off" while parked unless Exp is due (level >= 126 or
  charges >= 900).
- Catcher: step limit 90 -> 140 px; near misses save frames to
  `temp/catch_debug/`.
- Owner asked whether something taps "down" to the deepest floor: no bot
  step taps the down arrow; the game's floor Auto steps down through
  cleared floors (each takes moments) after a contract-floor jump.
- Verified: 434 Python tests.

### Star parking from floor 19 during the climb, Exp Bomb by level, hidden maxed contracts
- Owner (15:30): park on star floors >= 19 while Auto-catch runs (Virtual
  veins needed, exp and farming coincide); save Exp charges for higher
  levels (they ran out in every run); maxed contract rows may be hidden.
- `star_floor` (`min_sign_floor` 19): during the climb parks on the deepest
  reached star floor >= 19 until the buff ends (floor Auto then resumes the
  climb); a low star floor passed on the climb no longer locks the miner;
  after World 1, parks for the rest of the run as before.
- `exp_autofire` (`exp_from_level` 126): Exp from level 126 or at >= 900
  charges (spent down to 300), otherwise Plenty/Transmuter; parked runs no
  longer force Exp. Records `bombs.exp` whenever the bomb panel is open.
- `buy_rows` `hidden_maxed` (on in `contracts_buy`): a missing row while a
  later row is visible counts as maxed; end of list then finishes the pass.
- The floor panel the owner saw open on a blank World 2 page and close was
  the deepest-floor read (stops once World 1 is cleared); no stargazing was
  attempted because the buff was never up after World 1.
- Verified: 434 Python, 28 JavaScript tests (climb parking from 19, Exp
  level/cap rule, hidden maxed row on a real frame).

### World 1 check without the World 2 tab
- Owner saw the floor check open a blank World 2 page during the climb: the
  separate "World 1 cleared" check opened the World 2 tab every 3 min ("Clear
  Floor 42 To Proceed" until then). Now the auto-fire step's floor panel
  read (every 2 min, opens on the current world) keeps going until a floor
  above 42 is listed and marks World 1 cleared then; no extra tab taps.
- Live 13:56-14:49: Plenty (697 vs 92 charges) and Transmuter (323 vs 169)
  chosen after prestiges, Exp from floor 38 (14:12), World 1 cleared 21.9 and
  23.8 min after the prestige; no star-floor move yet (the Auto-catch buff
  ran 14:33-14:38 during the climb and had ended before World 1 was
  cleared). XP analysis in DEVELOPMENT_NOTES (Floors).
- Verified: 432 Python tests.

### Auto-fire Plenty/Transmuter until floor 38, XP metrics, contract jump vs star floor
- Owner requests: on the climb after a prestige, auto-fire whichever of
  Bomb of Plenty / Transmuter has more charges up to floor 38, then the Exp
  Bomb (more contracts complete while levelling); check the contract /
  prestige / star-floor interaction (seen stuck on a contract floor with
  Auto off); log XP with each level check, with the Exp Bomb state.
- `exp_autofire` now follows `floors.manage_autofire` (`exp_from_floor`
  38): deepest floor reached from the floor panel (`panel_max_floor`),
  Plenty/Transmuter by charge count, Exp from 38 and when parked. New slot
  templates `autofire_slot_{plenty,transmuter}_tpl.png`.
  `floors.final_stretch()` is now "World 1 cleared or parked".
- Stuck floor: the log shows it was the pre-12:02 code (11:43 move to star
  floor 3 after the prestige, 11:48 contract jump with the hold still set,
  guard blocked until the buff ended at 11:50). Reproduced the contract jump
  live 12:25: the guard reads Auto off and restored it 30 s after resume.
  Added: the contract floor jump is skipped while parked on a star floor
  (new if-conditions `star_floor_active` / `star_floor_inactive`).
- Digit reader: bomb counts crop glyphs to the shared digit band, so the
  Plenty and Megabomb art no longer breaks the read (before: 3 and 10 for
  1003 and 1005). New `xp` font (hud digits + k m b t and the decimal point)
  and `read_xp`; `detect_level` records `level`, `xp`, `xp_needed`,
  `autofire_bomb`, `star_floor` per scan and logs `[XP]` every 5 min.
- Verified: 432 Python and 28 JavaScript tests (new: counts beside bomb
  art, XP texts k/m/b/t, panel max floor 17/42/44, bomb policy, slot
  templates, conditions). Not yet seen live: the switches and `[XP]` lines.

### Star floor after World 1, earlier prestige, Lootbug back on
- Owner requests: World 1 time is worth more than World 2 time (veins only
  in World 1), so prestige earlier at up to 10% PP/h cost; an alternative
  flow that clears World 1, then stays on the highest star floor (Auto-catch
  is now nearly permanent); note how long 1 -> end of World 1 takes after a
  prestige; floor Auto must come back on after a prestige; Lootbug on again
  (owner set the ticks; the 2026-12-03 gem drops were the owner's buys).
- `star_floor` gains `mode`: `after_world1` (new default) checks the floor
  panel's World 2 tab every 3 min until it has floor buttons, logs `World 1
  cleared (N min after the prestige)` and metric `world1_clear_min`, then
  parks on the deepest World 1 sign floor while Auto-catch runs, with the
  Exp Bomb on auto-fire there. `immediate` keeps the old behaviour.
- Fix: after the 11:42 prestige the star-floor hold stayed set and kept
  floor Auto off on floor 1 for 8 minutes. `reset_after_prestige()` clears
  it, and the floor Auto guard drops a hold when the HUD shows no zodiac
  telescope on two checks.
- `prestige_check` gains `final_ratio` / `final_min_stall_s` (0.05 / 90 s),
  used once the final stretch runs (Exp Bomb on the deepest floor, or
  parked); 0.08 / 120 s before. Analysis of 24 runs in AUTOPLAY.md
  (Prestige timing). `[RUN]` lines add the hindsight-best level and this
  run's share of its PP/h.
- Lootbug ignores matches while a menu's red X shows: the Tier 4 artifact
  row on the Prestige page scored 0.884 against the lootbug templates.
- Verified: 426 Python and 28 JavaScript tests (new: mode flow with mocked
  screens, World 2 locked/open panel frames, stale-hold drop on a real
  frame, hindsight, artifact-panel false positive). Not yet seen live: the
  World 1 cleared line, the park on floor 22, final-stretch prestige.
- Live 12:03: the World 1 check opens the panel, sees World 2 locked and
  closes it in 3 s. 12:19:37: `World 1 cleared (37.4 min after the
  prestige)` (about 8 min of it lost to the old hold).
- Local, runtime only: Lootbug switched on via `lootbug_toggle`
  (startup default `lootbug_enabled` was already true).

### Live verification (docs only)
- 11:25-11:38: Exp Bomb auto-fire switched ON on the deepest floor (11:25,
  11:29), OFF when a deeper floor opened (11:27) and after the star-floor
  move (11:38); `floor_manager` moved to zodiac floor 22 while Auto-catch
  ran (11:38); bomb and gem metrics written by the rotation (11:20, 11:29:
  `gems_from_bombs` 31 and 8); pickaxe level metric every 5 min.
- Still not seen: an automatic Founders claim, the `[RUN]` line with the new
  metrics (next prestige), a Lootbug popup with only Game Speed ticked.

### Metrics, floors, catcher, contract floor (`31f96ad`, `85760c0`)
- Owner requests: work out when the Exp Bomb is worth it and the best
  prestige level; log useful metrics (Exp bombs over time, gems and gem-bomb
  yield, pickaxe and contract levels before prestige); tap the contract's
  floor button after buying; move to a zodiac floor while Auto-catch runs; a
  background check every ~5 s for moving stars and snowflakes; check more
  often (watcher heartbeat hourly).
- New: `core/digit_reader.py` (+ `images/digits/`), `features/metrics.py`,
  `features/floors.py`, `features/catcher.py`; steps `read_metrics`,
  `exp_autofire`, `star_floor`, `catch_moving`; workflows `floor_manager`
  (60 s) and `catch_stars` (5 s); snowflake taps in `event_collect`;
  contracts end with the floor button; floor Auto guard pauses on a star
  floor; `[RUN]` lines carry the last metrics.
- Exp Bomb rule: auto-fire on only on the run's deepest floor. The first
  version used "no HUD down arrow" and kept auto-fire on after the 11:02
  prestige (floor 1 shows the counter box too); `85760c0` asks the floor
  panel instead.
- Prestige level: the logged curves put the PP/h optimum 2-5 levels below
  where the 8 % rule prestiged; no change (AUTOPLAY.md, Prestige timing).
- Verified: 421 Python and 28 JavaScript tests (digit reads on real frames,
  sign floors, panel "deepest", star/snowflake tracking, no target on
  glowing lava). Live: pickaxe 24/171 and contract.exp_gain=6/7 recorded,
  contract floor tap, `[CATCH] stars: 1 tap`, 2 snowflake taps per event
  visit, auto-fire switched off after the restart. Not yet live: auto-fire
  switching on at floor 44, an automatic star-floor move, bomb metrics.
- Lootbug: the owner confirmed the ticked bonuses cost gems; keep only Game
  Speed. The feature is off at runtime until the popup is set.

| Local file | Change |
| --- | --- |
| `config/user_settings.json` (saturn) | `notices.NOTICES_CHECK_INTERVAL_S` 300 (pet level banners hid the buff column); backup `~/scratch/user_settings.backup-20261203b.json` |

### Contracts priority, Cherry charges (`96c4efd`)
- Owner: Base Game Speed right after Prestige Point Gain; fire Battery first
  in the bomb rotation and after every Founders claim to spend free Cherry
  charges (from Founders, drone procs, freebies; they turn counts green).
- `contracts_buy`: pass 1 buys up Exp Gain, Prestige Point Gain and Base
  Game Speed and only unlocks the vein rows; pass 2 buys up the vein rows
  when pass 1 finished (`buy_rows` last_step_ok now means "every entry
  handled"). Bomb rotation starts with Battery Fire All; Founders queues
  `bomb_spend_cherry` via the new `workflows.queue_run()`.
- Verified: 412 Python and 28 JavaScript tests (pass gating, queue_run,
  Founders follow-up). Not yet live: the owner was playing (automation
  paused), so the new order and the Battery shot run from the next resume.
- Observed: gems fell from 2963 (08:28) to 529 (09:47) while the owner
  played; the bot's only purchases in that window were three lootbug
  "Buy Checked" taps (09:17, 09:32, 09:40). What Buy Checked costs on this
  layout has not been seen.

### Bomb rotation, Contracts, Founders colour detection (`f2090a7`, `f2713ff`)
- Problems (owner questions, then logs and live screenshots with automation
  paused):
  - **Founders** never claimed anything: the stock template is a close-up of
    the crate at about twice its size on this screen and scored 0.65-0.66 on
    real balloons (threshold 0.8); new crops from one balloon reached only
    0.51-0.64 on another (the emblem spins, the straps move).
  - **Bomb rotation**: earlier notes said it failed every run. Wrong: it fired
    on many runs on 2026-12-02; it aborted only when it started while a menu
    hid the panel. It was switched off on 2026-12-02 on the assumption that
    the game's auto-fire covers bombs; the owner corrected that (auto-fire
    fires one bomb on a slow timer, here the Exp Bomb).
  - **Contracts** were never bought by the bot. They reset on prestige; the
    owner bought them by hand in the 06:46 run, which reached level 141
    instead of 128.
  - My restarts had reset the owner's runtime Founders and Notices toggles.
- Changes:
  - `bomb_basic_rotation_all` on by default (600 s): close a leftover menu,
    open the panel only if closed, three passes of Gem -> Cherry -> Battery
    -> D20 with Fire All, then Basic, Infinity, Chain; helpers
    `bomb_rotation_fire` and `bomb_gem_chain`.
  - New step `buy_rows` (validation, editor fields, defaults) and workflow
    `contracts_buy` (300 s): Complete, Buy 1, scroll to the top, unlock and
    buy Exp Gain, Prestige Point Gain, Vein Income Multiplier, Golden Vein
    Chance, Base Game Speed in strict order. 21 new templates under
    `images/workflows/menu/this_prestige/contracts/`.
  - `features/founders.py`: colour detector first (orange emblem ring with a
    blue strap on each side), the configured template as fallback; colour
    frames for the scan; the "not present" log line shows both scores.
  - `craft_and_buy` every 300 s instead of 60 s (owner).
- Verified: 409 Python and 28 JavaScript tests (new: `buy_rows` on five
  Contracts frames, Founders colour on four frames). Colour detector over 258
  saved frames: 1.00 on all 13 with a crate, 0.00 on the rest. Live: bomb
  rotation 08:17 (46 s, every template 0.996-1.000, Gem 166 -> 0 by hand
  before); manual crate tap claimed a Founders reward (20 gems and 10-min
  boosts); `contracts_buy` 08:28 on a fresh run unlocked three rows, bought
  Exp Gain 0 -> 6/6 and stopped at Crit Damage (unaffordable). The first
  `contracts_buy` version (`f2090a7`) read the locked rows as "maxed" and
  bought nothing; fixed in `f2713ff`.
- Not yet verified: an automatic Founders claim (needs a balloon), Notices
  (needs a notice), Prestige Point Gain and the World 2 rows being bought
  once enough points accrue.

| Local file | Change |
| --- | --- |
| `config/user_settings.json` (saturn) | `startup_defaults`: `FOUNDERS_ENABLED`, `NOTICES_ENABLED` true (backup `~/scratch/user_settings.backup-20261203.json`) |

### Owner's fork, safe restarts, automation status list
- Code now lives on the owner's fork
  <https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public>, branch
  `saturn-autoplay` (remote `fork`); `AGENTS.md` points there. Commit
  messages on the branch were rewritten without co-author trailers before the
  first push (AGENTS.md rule); content unchanged.
- `obelisk-bot restart` (infra repo) restarts only the bot, keeps the
  emulator and game running and re-applies an owner pause; `restart-all`
  backgrounds the game before killing the emulator and relaunches it. Verified:
  `restart` live (4 s, emulator uptime unbroken, pause kept). `restart-all`
  not exercised.
- [AUTOPLAY.md](AUTOPLAY.md): "Automation status" (automated and verified /
  intended next / deliberately not automated) and an expanded "Prestige
  timing" (derivation of the 8 % rule, threshold table, observed levelling
  rate over 19 automatic runs: best level 127-129 after 24-29 min).
- A Paseo heartbeat agent checks the bot periodically (see AUTOPLAY.md,
  Monitoring).
- Observed: automation was paused from the dashboard at 06:54 (owner); the
  run tracker counts paused time, so the first check after Resume prestiges.

## 2026-12-02 (saturn deployment, World 2 account)

The bot now runs on saturn against the Android Studio emulator (setup and
operations: [AUTOPLAY.md](AUTOPLAY.md)). These commits live on the local
branch `solid-jellyfish`, fast-forwarded into saturn's checkout; the
AidanP771 fork is not writable from this account.

### Core loop: Craft All + Buy All, timed auto-prestige, event ores (`0405b8a`)
- Problems seen in `bot.log` and in game (user report: "the prestige run
  didn't automate properly", Smart Craft "sold off resources"):
  - The default `prestige` workflow tapped **Sell All** twice and then failed
    on `pins/close_pin_tpl` (0.655), aborting with the Sell page open.
    `auto_prestige` (level >= 127) re-ran it every 10 min from level 127, so
    every ore was sold repeatedly and no prestige ever happened. The run stalled
    at level 133 with PP +68.4m waiting (30x the 2.35m balance).
  - The default bomb rotation failed every run (`gem_bomb_tpl` 0.45-0.50);
    the game's own bomb auto-fire already handles bombs.
  - Freebies left the Store open after every claim (close template 0.655).
  - Level detection read the HUD correctly (133 on screen = 133 read); it was
    not the cause.
- New default workflows: `craft_and_buy` (60 s), `auto_prestige` (60 s,
  `prestige_check`), `prestige` (no selling; margin scrolls; Prestige +
  Confirm; `mark_prestige`; `tap_lit_buttons` for PP upgrades),
  `event_collect` (150 s). `bomb_basic_rotation_all` is off by default.
- New steps `prestige_check`, `mark_prestige`, `tap_lit_buttons`,
  `event_collect` (validation, editor fields and defaults included); new
  modules `features/run_tracker.py`, `features/event_collect.py`; level scans
  feed the run tracker.
- Freebies falls back to `workflows/menu/close_menu_tpl.png` (0.98).
- New templates: `workflows/event/event_button_tpl.png`,
  `workflows/event/event_fight_tab_tpl.png`,
  `workflows/menu/permanent/prestige/prestige_confirm_tpl.png` (1.00 on their
  screen, at most 0.69 elsewhere; the Fight tab scores 0.94 on the obelisk
  page's own Fight tab, hence its narrow ROI).
- Verified: `tests/test_autoplay.py` (run tracker, slot detection on a live
  event frame, lit-button detection on a live Prestige frame) and the existing
  suite (401 tests) on saturn; defaults pass `validate_workflows`; live runs
  are recorded in the next entry.

### Live fixes after the first runs (`f3cd979`, `48fafe3`)
- First automatic prestige 22:52:08: `prestige_check: DUE - level 134, run
  24.7 min, no level-up for 2.1 min (threshold 2.0 min)`; Prestige and
  Confirm hit (0.93 / 1.00), the level dropped as expected. But the six fast
  flings to the bottom overshot into the blank area below the Prestige list,
  so `tap_lit_buttons` saw nothing; now four slow 350 px drags from the top
  with a buy pass after each.
- `event_collect` failed three ways in a row: the first Event template
  included floor pixels (0.79 on another floor; recropped inside the label),
  the label does not react to taps (tap 50 px higher on the icon), and a
  "While you were away..." summary dims the tab bar (new dismiss step). Then
  22:58:04: `collected: 20 hold(s) in 5 pass(es), 12.9s, 0 slot(s) still
  occupied`, back on the mine.
- Bot-only restarts exited with "port 6001 is already in use": the port check
  bound without SO_REUSEADDR, which macOS refuses while TIME_WAIT connections
  remain. Fixed for non-Windows.
- Verified live: `craft_and_buy` completes every minute (all eight template
  steps hit, page closed), Freebies closes the Store (`tap close-menu`),
  Lootbug taps and buys.

### PP buying keeps going while the balance drops (`ed76173`)
- Second automatic prestige (23:16:13, level 129 after 23.9 min) bought 4 PP
  upgrades, but stopped on the first button after three taps ("stays lit"):
  it stays affordable after each purchase (most likely Summon Artifact, PP
  76.5m -> 13.9m). `tap_lit_buttons` got an optional `confirm_roi`; the
  prestige workflow passes the PP balance and allows 30 taps.
- Verified: unit test with synthetic frames; diff of the balance box 7.7
  after a live purchase, 0.0 between frames without one.

### Lit-button shape filter (`789c804`)
- Third automatic prestige (23:48:09, level 132 after 31.7 min): the first
  pass tapped (748,656) twice without the PP balance changing and stopped.
  That "button" was the red Tier 2 artifact card around its green Maxed
  button (component 207 x 183 px, fill 0.59; real buttons 120 x 78, fill
  0.86). The earlier "stays lit" button (748,636) was the same card, not
  Summon Artifact. `_lit_buttons` now accepts only button-sized solid blobs
  (60-180 x 35-120 px, fill >= 0.7); regression frame
  `tests/data/prestige/prestige_tier2_red_card.png`.

### Incident: emulator restart lost the local save (no commit)
- `obelisk-bot restart` (infra) also kills the emulator. After the restart the
  game came back as a fresh level-1 save; the game had not written its local
  save since the session was loaded from the cloud. The Checkbox Account cloud
  save (Cloud Auto-Save on) was intact and was downloaded at 22:44; about 20
  minutes of play were lost (it predated a manual prestige). Safe restart and
  recovery steps are in [AUTOPLAY.md](AUTOPLAY.md).

| Local file | Change |
| --- | --- |
| `config/user_settings.json` (saturn) | `startup_defaults`: `workflows_enabled`, `freebies_enabled`, `lootbug_enabled` true, `SMART_CRAFT_ENABLED` false (backup `~/scratch/user_settings.backup-20261202.json`) |
| `temp/run_tracker.json` (saturn) | seeded with a run start of 22:27 |

## 2026-11-29

### Optional periodic BlueStacks restart (`b74954a`)
- Problem (user): BlueStacks (`HD-Player.exe`) leaks memory over many hours.
  Windows logged 36 low-virtual-memory warnings on 2026-11-29 naming
  HD-Player at about 235 GB (event 2004, System log); the Android VM then shut
  itself down, and Wallpaper Engine crashed during one of those periods.
- New `features/emulator_restart.py` worker, started from `bot_app.run()`,
  armed from `EMULATOR_RESTART_ENABLED` (default off). Every
  `EMULATOR_RESTART_CHECK_S` (300 s), without the action lock, it finds the
  HD-Player that listens on the bot's ADB port (`netstat -ano`; only that
  instance is touched, `taskkill /IM` would end every BlueStacks instance) and
  reads its uptime and private memory with ctypes. When the uptime reaches
  `EMULATOR_RESTART_INTERVAL_H` (6) or private memory reaches
  `EMULATOR_RESTART_MEMORY_GB` (40), it waits for the action lock (listed in
  `state.workflows_waiting`, so Smart Craft yields; at most 15 min, then the
  next check), holds it for the whole restart and runs: adb disconnect ->
  `taskkill /PID <pid> /F` -> wait until gone -> `HD-Player.exe --instance
  <EMULATOR_INSTANCE> --cmd launchApp --package <EMULATOR_GAME_PACKAGE>` ->
  poll `adb connect` + `sys.boot_completed` -> `monkey` launch when the game
  is not in front -> the game must be seen on a fresh screenshot within
  `EMULATOR_BOOT_TIMEOUT_S` (180 s). The first frame is saved to
  `temp/emulator_restart/`. One retry after 60 s; a second failure switches
  the feature off until the next bot start. Pause after current postpones a
  restart (checked before and after waiting for the lock).
- While `state.emulator_restarting` is set, `is_game_running()` returns False
  without a capture, so the features without the lock skip quietly instead
  of retrying ADB.
- Dashboard: new "Emulator" tile (uptime and private memory, restart count,
  "Restarting...", limits and last result in the tooltip) and an "Emulator
  Restart" settings section; validation (instance and package restricted to
  safe characters, path must be an absolute .exe), saved overrides applied at
  startup.
- Checked on this machine (read-only, nothing killed): the bot process is not
  elevated, but OpenProcess with PROCESS_TERMINATE on HD-Player succeeds, so
  taskkill will work; HD-Player's command line is not readable from that
  level, hence the port lookup. Six BlueStacks instances are configured; the
  bot uses Pie64 on `127.0.0.1:5555` (PID matched via netstat). The worker's
  own lookup read uptime 1.2 h and 10.6 GB private memory (10.2 GB 26 min
  earlier). The BlueStacks shortcut confirms `--instance Pie64`; the
  `--cmd launchApp --package` part is not confirmed, the monkey fallback
  covers it.
- Verified: 393 Python tests (21 new in `tests/test_emulator_restart.py`:
  lookup, limits, lock and pause handling, kill/start/boot/launch sequence,
  boot and game timeouts, failed kill, retry then disable, settings) and 28
  JavaScript tests (new emulator tile test). Not run live: no restart has been
  performed (user: not until they say so); the feature is off locally.

## 2026-11-27

### Smart Craft: fewer list walks, reliable list positions, timing experiment (`9cc0781`)
- User request: make the game interactions faster while keeping Smart
  Craft's accuracy, and test how short the gaps between actions can be.
- Measured (log 20:17-21:04): a round took 60-80 s of Smart Craft's own time;
  each round walked each list twice (scan, then buy pass, for Upgrades and
  Workshop), and a 400 px drag moves the list about 790 px. "List position
  unknown" (3 times in 30 min) cut buy passes short: the one-row reference
  band also matched a similar row (0.95 vs 0.93).
- Changes (`features/smart_craft.py`):
  - A buy pass runs only if the scan plus the bars just crafted shows a row
    it could buy (`buy_candidates`; lit free and gold rows count too), and it
    reads no page below the lowest such row. Otherwise the log says "buy pass
    skipped (nothing affordable)".
  - Rounds 2-3 reuse the Workshop scan (bar counts refreshed from the
    Upgrades scan and the bars crafted) unless a Workshop row was bought.
  - `list_shift` tries a two-row band (240 px) first: 18 of the 20 saved
    "unknown" pairs now measure 782-807 px.
  - After a drag the list is read once two frames in a row are equal
    (`SMART_CRAFT_SCROLL_SETTLE_S` 0.2 first) instead of a fixed 0.8 s wait.
  - The first page of each list is kept; a frame matching it counts as the
    top without a confirming drag.
  - Experiment settings (WebUI, `smart_craft`): `SMART_CRAFT_TIMING_LOG`
    (per-action response times and a summary per cycle),
    `SMART_CRAFT_TIMING_SCALE` (multiplies every fixed wait; each wait is
    followed by a screen check), `SMART_CRAFT_CRAFT_TAP_GAP_S` (0.15).
- Not changed: purchase confirmation, double reads, craft checks, yields,
  pickaxe-first order. Larger page steps were dropped from the plan: a page
  is already about two thirds of the list.
- Verified: 372 Python and 27 JavaScript tests (new: live frame pair
  `tests/data/smart_craft/list_shift_similar_rows_*.png`, candidate logic,
  skipped passes, Workshop reuse and rescan, early stop, settle, saved top,
  settings validation). Not yet run live; needs a restart.

### Freebie Pack: the lit Claim button is green (`73b2326`)
- Problem: after the restart every Store visit (19:34-20:51, every 15 min)
  logged "2 banked but Claim is dark -> not claiming". The lit check used the
  mean red of the button, assumed from other red buttons; with packs banked
  the Claim button is green (frame kept by the worker's own slot,
  `temp/freebie_scr.png`, 20:51).
- Change: `read_pack` counts the button lit when at least 40% of its box is
  green (live: 0.76 lit, 0.0 dark). The "Freebie Pack" label threshold drops
  from 0.9 to 0.85 (the new frame matched at 0.92 at a sub-pixel scroll
  offset; best other row 0.74). A visit that sees packs banked but no lit
  Claim now saves the frame to `temp/freebies_debug/`.
- Verified: 364 Python and 27 JavaScript tests, including the new live frame
  `tests/data/freebies/store_banked_lit.png` (banked 2, lit, Claim at
  (747,277)). Live log: the Skill Tree visit opened the tree, read 0 points
  and closed (20:43). Verified live after the restart (20:57): "claimed 2 of
  2 banked (confirmed)", gems 1341 -> 1351 on screen (+5 per pack).

### Skill Bits are combined, the Skill Tree is visited (dry run first), item counts with '4' read again (`52c65e0`)
- User request: combine Skill Bits once 10 are held and spend the Skill
  Points in the Skill Tree, top-down. Only children of owned nodes can be
  bought, and costs are only visible for those (user).
- Items (`features/items.py`): with `ITEMS_COMBINE_SKILL_BITS` (default on)
  the bag pass uses Skill Bit ("Combine 10 into a Skill Point!", the normal
  Use button) while 10 or more are held; checked at most every 10 min.
- New `features/skill_tree.py`, run from the items cycle with
  `ITEMS_SKILL_TREE` (default off; local on) after a combine and every
  `ITEMS_SKILL_TREE_INTERVAL_S` (1800 s): main menu -> Skill-Tree, read the
  Skill Points (0 -> close), scroll to the top and walk the tree downwards.
  Nodes are found by their frames: gold = owned, light stone = buyable
  (children of owned nodes); dark and locked nodes are ignored. Buyable
  nodes are tapped top-down, left to right; a lit cost button is pressed and
  the purchase counts only when the node turns gold or the points drop
  (otherwise the visit stops and the frame goes to
  `temp/skill_tree_debug/`). `ITEMS_SKILL_TREE_DRY_RUN` (default on, local
  on) only selects nodes and logs which are affordable.
- Item counts: the user had seen many bag counts as "?". The single '4'
  reference scored 0.53-0.64 on the 4s of a new bag frame (the counts render
  at sub-pixel offsets) and one '2' 0.69 (limit 0.7), so counts with a 4,
  including Skill Bits, were unreadable and those items skipped. Digits may
  now have variants (`4_2.png`, `4_3.png`, `2_2.png`); every count on the new
  frame reads correctly, the older frames read as before.
- Verified: 363 Python and 27 JavaScript tests, with live frames
  (`tests/data/skill_tree/`, `tests/data/items/bag_skill_bit_selected.png`)
  and scripted buy/dry-run sequences. Not yet run live: combining (4 bits
  held), a lit cost button, a purchase, scrolling the tree. Needs a restart.

### Freebies claims the Freebie Pack through the Store (`d5d420f`)
- User report: the Freebie Pack was not being claimed. The pack adds one
  claim every 10 min and banks two ("Banked: N/2"), but after a detection
  the bot visited only every 45 min (`FREEBIES_CHECK_INTERVAL_S_SLOW` 2700)
  and claimed one pack per visit, so most packs were lost (log 2026-11-27:
  one claim every 45 min). It also started from the bottom-right shop icon,
  which sometimes turns into a promotional sale shortcut, and never checked
  the reward.
- Now each visit opens the main menu and the Store tile, finds the
  "Freebie Pack" row by its label (new templates
  `freebie/freebie_pack_label.png`, `freebie/store_loot_tables.png`), reads
  "Banked N/2" and taps Claim for every banked pack. A claim counts only when
  a fresh frame shows a lower banked count (or the Claim button went dark);
  unconfirmed claims are not counted and their frame goes to
  `temp/freebies_debug/`. Next visit: `FREEBIES_CHECK_INTERVAL_S_SLOW`
  (default now 900 s) after a completed visit, `..._FIRST` (300 s) after a
  failed one. `FREEBIES_DETECT_ROI` is no longer used.
  `FREEBIES_DIAMONDS_PER_CLAIM` default 5 (the pack shows 5 gems).
- Verified: 348 Python and 27 JavaScript tests, including the live Store
  frame (`tests/data/freebies/store_freebie_pack.png`: banked 0/2, dark
  Claim). Not yet run live: a lit Claim button, the banked count after a
  claim, and whether a reward popup appears. Needs a restart.

### Smart Craft finds Workshop rows below maxed rows (`dbc56b0`)
- User report: the first six Workshop upgrades are maxed and a new one
  unlocked, but Smart Craft never looked at it ("Workshop: 0 buyable row(s)"
  every cycle). Two causes, both seen on a live frame (2026-11-27 18:16):
  - Scans and buying stopped on the first page without a Buy button. Maxed
    rows have none, so the list was never scrolled to "Unlock Cherry Bomb".
    The same stop was in the Upgrades scan and buying. Now only `list_pages`
    ends a scan: at the locked section ("Unlock At ..." below every Buy),
    at the list end, or at the page limit.
  - The new row costs amethyst 4/600, topaz 0/500, obsidian 0/400. The topaz
    icon matched 2 px to the right, the "have" text box (icon x + 54) cut
    the "0", the cost read as "/" and the whole row was dropped as
    unreadable. The text boxes start at x + 49 now (47-51 read every saved
    Workshop frame).
- Verified: 347 Python tests, including the live frame
  (`tests/data/smart_craft/workshop_cherry.png`) and a scan whose first page
  has no Buy button. Needs a restart; not yet seen live.

## 2026-11-25

### Smart Craft buys free upgrade rows (`a814e7d`)
- User report: a prestige upgrade lowers pickaxe costs and can make the first
  (and further) levels free; Smart Craft did not press Buy then. Captured
  live at 22:08: "Upgrade Pickaxe - 1 > 3 / Free!" with a lit Buy button, not
  bought since the 21:51 prestige. The row has no cost icon, so
  `read_upgrade_rows` never listed it. Costs themselves are read from the
  screen (not hard-coded), so lowered prices were already handled.
- New template `smart_craft/free.png` and `read_free_rows`; `buy_upgrades`
  buys lit free rows together with the met bar rows, top-down (the pickaxe
  first), confirmed by the level box like other purchases.
- The pickaxe priority (below) worked live: after the 20:49 prestige the
  pickaxe went from level 0 to 14 in 55 min.
- Verified: 345 Python tests (reader on the live frame and on frames with
  locked "Free Bomb Chance" rows, free row bought first). Needs a restart.

### Upgrade Pickaxe gets priority in Smart Craft (`2cf9c8c`)
- User report: the pickaxe is upgraded slowly, and pickaxe damage drives
  almost everything else. Log since the 07:35 prestige: level 2 -> 3 (copper
  15) waited 17-30 min with 500-900 copper ore in stock, because `next` mode
  crafted copper only for the cheaper rows (2, 4, 8, 10, 12, 14), one purchase
  per round or cycle, and rows were bought in icon order, not top-down.
  Level 9 -> 10 (runite 50) waited 55 min: runite ore was short and the floor
  trips went for the larger citrine and adamant shortages.
- Now the Upgrade Pickaxe row (top of the Upgrades list) sets its bar's craft
  target to its own need, that bar is crafted first, Upgrades rows are bought
  top-down (pickaxe first), and while the pickaxe lacks ore a floor trip mines
  only that ore.
- Verified: 343 Python tests (new: pickaxe target, crafting order and floor-trip
  ore, top-down buying). Needs a restart; not yet seen live.

### Infinity Bomb in the bomb rotation (local workflow only)
- User report: a new bomb in the bomb panel was never used. It is the purple
  Infinity Bomb in slot 5 (Workshop unlock, full at 5 charges). The existing
  template `bomb_interface/infinity_bomb_tpl` matches it at 0.998.
- Wiki (Bombs, re-read): each Infinity Bomb fired adds a damage multiplier;
  base recharge 160 s. `bomb_rotation_early_game` now fires it after Exp and
  Plenty (rocks marked first) and before Basic and Chain, and drains it like
  Basic (until slot 5 shows "0", at most 5 shots).
- Verified: workflow validation, engine dry run with mocked screens (1, 3, 5
  and 9 charges; Basic/Chain unchanged), the slot-5 count ROI on a live frame
  (zeros in slots 1, 3, 4 score 1.0 on the same 90 px pitch); reloaded live
  (`reload_cfg`). Live: 09:49 five shots from a full slot, 09:51 the slot read "0" and the drain steps skipped. The multiplier itself is not visible to the bot.

### item_cooldown blocks only after a real item use (`28cbb85`)
- Live after the restart (06:46): `ITEMS_ENABLED` was saved at 06:47, after the
  start, so items stayed off (settings need a restart). The obelisk showed the
  damage warning at 06:47 and 07:03, and `item_cooldown obelisk 7200` blocked
  the pickaxe items for 2 h although none had been used.
- `items.block` now blocks only when a `use_items` step with that cooldown key
  used an item in the last 5 min; otherwise it logs "no recent use, not
  blocked". Verified: 340 Python tests. Needs a restart.

### Items feature: bag rules, chests and relics, use_items step (`f896e5b`)
- User request: the automation never used items; also open chests and relics
  and keep a record of items. Wiki (Items, Chests) and live frames (captured
  with the user) are in the development notes.
- New `features/items.py` (Settings section "Items", `ITEMS_ENABLED` off by
  default, restart): keep-running items with reserve, Strawberries while not
  Level Capped, Blue Cow at once, item chests (Open All + Confirm) and relic
  chests (Open All; Reroll is never tapped) every 30 min, `item_record.json`
  with bag snapshots, chest yields (bag difference) and use counts. New
  templates `images/items/` (page checks, relic buttons, Skill Bit, count
  digits 0-8).
- New workflow steps `use_items` and `item_cooldown` (engine, validation,
  editor). Local workflows: pickaxe items before each obelisk fight, a 2 h
  item block after a damage warning, Chaos Totem in the bomb rotation.
- Verified: 340 Python and 27 JS tests (bag counts and active timer on live
  frames, chest/relic flows replayed on captured frames, Reroll never tapped,
  reserve/cooldown rules, step and settings validation); workflow validation
  and engine dry run. Not verified live (needs `ITEMS_ENABLED` and a restart).

### Items research (docs only, `c6b20d2`)
- User: the automation does not use items. Read the wiki (Items, Chests,
  Store) and captured the Chests, Relics and item bag screens with the user
  (they opened 146 item chests and 71 relic chests by hand; two Bread uses
  showed that uses add time). Facts and the user's usage policy are in the
  development notes; reference frames in `tests/data/items/`. No code yet.

### Bomb rotation drains the Basic bomb (`f0faca7`)
- Bug (user report: the first bomb in the line is not used up): the rotation
  fired Basic once per run; Basic gains about one charge per 30 s, so it sat
  at 4-5 of 5 and its recharge time was wasted.
- New template `bomb_interface/count_zero_tpl` (the white "0" under a bomb
  icon; zeros 0.98-1.0, everything else <= 0.53 on 94 saved frames). The local
  `bomb_rotation_early_game` fires Basic again 2.7 s apart (past the 2.6 s
  floor turnover) while its count is not 0, at most 5 shots per run.
- Verified: validation, engine dry run (1/2/5 shots, cap 5), live after a
  workflow reload: 06:01 five shots, 06:02 two shots then stop at "0".

### Pickaxe upgrade never crafted for; faster scroll to the list top (`ddabfac`)
- Bug (user report: the pickaxe is not upgraded): live frame of the Upgrades
  top showed Upgrade Pickaxe copper 10/15 and Pickaxe Crit Chance tin 0/2 +
  copper 10/2. Two faults together: the tin icon (x=158) was left of the cost
  search area (x from 180), so Crit Chance looked like "copper 10/2"; and
  `next` mode targeted the cheapest copper need (2, already met), so copper was
  never crafted for the pickaxe's 15. Crit Chance's Buy stayed dark (tin), and
  the buy step skipped it without a log line.
- `compute_shortfalls` `next`: per bar the cheapest need that is not met yet.
  Cost area from x=150. The buy step logs a met row whose Buy is dark.
- Navigation: the game keeps each list's scroll position, so every page
  opening needed 3-5 slow drags to the top (about 50-60 s per cycle). The first
  drag to the top is now one fast 1100 px drag; normal drags only confirm.
- Workshop checked: buying works live (levels 0 -> 1 -> 2, confirmed by the
  level box).
- Verified: 328 Python and 27 JS tests (real frame of the two-cost row; met
  needs ignored; fling first). 251 saved frames: no other read changed. Not
  verified live (needs a restart); the fling's effect on the game's list is
  unobserved.

## 2026-11-24

### Smart Craft purchase check by level counter; buy step no longer stops at one row (`0a6d592`)
- Bug (user report: affordable upgrades not bought): since 12:51 every buy
  step ended at its first tap, "gold Buy ... had no visible effect -> stop
  buying". The check averaged the cost-text pixels, so one changed digit looked
  like no change, and any unconfirmed tap ended the whole buy step.
- Purchases are now confirmed by the row's level box (`read_level`: level up,
  or the box appears 0 -> 1), polling fresh frames every 0.3 s (up to 5)
  instead of one frame after 0.8 s. Without a readable level the row check
  decides (gold: Buy no longer lit or >1% of the cost pixels clearly changed).
  An unconfirmed row is skipped for that page; the other rows are still bought
  (Upgrades bar rows, gold rows and Workshop rows).
- Workshop "3" in the third cost column: new glyph `digits/3_4.png` (amethyst
  "263/", topaz "39/" were unreadable); no read changed on 239 saved frames.
- Verified: 325 Python and 27 JS tests (real-frame level reads 5/5/4 and
  2/0/0; regression test: an unconfirmed row no longer blocks the next one).
  Not verified live (needs a restart).


### Drone point check, floor Auto guard, 5 min skip (`4e7ac55`)
- Bars without a Craft row are skipped for 5 min instead of 30 (user: new
  ores unlock often).
- New workflow step `read_number` (validation, editor, tests): read digits in
  a ROI with the Smart Craft glyph reader, store them, or check they
  increased/changed within the run. `buy_drone_points` reads the drone point
  counter before Max and after Exchange; unreadable or unchanged -> close the
  Drones menu and abort the prestige. Engine dry run: 6 -> 7 ok; 6 -> 6 and
  unreadable close the menu and abort. Behaviour change: with gold below one
  point's price (about 302) the prestige now waits until enough gold accrues.
- New feature `features/floor_auto.py` (`FLOOR_AUTO_GUARD`, default on;
  `FLOOR_AUTO_CHECK_INTERVAL_S` 30 s; WebUI): switches floor Auto back on when
  the toggle is dark red; reads the cached screenshot without the lock, confirms
  under the lock on a fresh frame, verifies green. Never during Smart Craft floor
  trips, while paused, or when the button is not visible. Real frames: off /
  on / menu read as False / True / None.
- Verified: 322 Python and 27 JS tests. Needs a restart.


### Audit phase 3: fewer pauses, fewer screenshots, safe key file (`9f0724d`)
- Smart Craft yield policy: pause at once only for
  `SMART_CRAFT_YIELD_PRIORITY` (`obelisk_fight,auto_prestige,lootbug`); other
  waiting workflows (bombs every 30 s) only after
  `SMART_CRAFT_YIELD_MIN_WAIT_S` (45 s). Before, every bomb run interrupted a
  cycle (close menu, reopen page, reselect 5x: 3-5 s each). New
  `state.workflows_waiting_since` (workflows and Lootbug). WebUI hints.
- Workflow conditions accept `use_prev_screenshot`; the bomb rotation's
  Plenty/Basic/Chain checks reuse the frame of the previous Fire step.
- `web/secret_key.py` retries the key file rename on `PermissionError`
  (same Windows pattern as the JSON saves; flaky test).
- Not built: drone point check (audit item 12, open item).
- Verified: 315 Python and 27 JS tests (three clean runs); engine dry run of
  the bomb rotation. Needs a restart (the running bot does not know the new
  condition field).


### Audit phase 2: reliability and logs (`1f89f2f`)
- `_craft_ready` needs a 1x/5x quantity button and no Workshop header; it
  accepted Workshop frames before (the Workshop's third cost column has bar
  icons in the Craft icon column), a risk with the new page polling. Saved
  frames: only the 4 Workshop frames change, all 15 Craft frames still pass.
- A Smart Craft cycle that only sold ore reports `sold_only` instead of `ok`.
- Every Smart Craft tap is logged to the file (TXT).
- JSON saves retry `os.replace` on Windows `PermissionError` (cause of the
  intermittent gem-statistics/secret-key test errors; a real risk for settings,
  workflows, statistics and the trip file).
- Screenshot log: one line per successful capture instead of two; log
  rotation 2 -> 5 MB, so the four files hold several times more history.
- Verified: 313 Python and 27 JS tests. Needs a restart.


### Audit phase 1: obelisk back-off, skip missing Craft rows, stop at locked rows (`3e8590b`)
- Audit (after the 11:19 restart): the obelisk was opened every minute only to
  find the damage warning; Smart Craft spent 9-14 s per round searching the
  Craft list for each bar not unlocked yet; every Workshop scan scrolled once
  into the locked rows ("list position unknown").
- New workflow step `defer` (validation, editor, tests): the next automatic
  run of the top-level workflow is not before now + seconds. Local workflow:
  `obelisk_fight_attack` damage-warning branch defers 900 s.
- Smart Craft remembers bars whose icon is on no Craft page for 30 min and
  skips them ("no Craft row yet (skipped): ...").
- `list_pages` stops once "Unlock At" (`images/smart_craft/unlock_at.png`) is
  visible below every Buy button; checked on all saved list frames (11 stop,
  33 continue, the "Unlocked" label case included).
- Verified: 310 Python and 27 JS tests; engine dry run of the obelisk defer
  (next check +900 s). Needs a restart (the running bot rejects the new step
  type until then).


### Branch history rewritten (messages only)
- At the user's request, the `Co-Authored-By` trailers were removed from all
  branch commits with `git filter-branch --msg-filter` and the branch was
  force-pushed. Files, authors and dates are unchanged; every commit since
  `main` got a new hash, and the hashes in this log and the development notes
  were remapped. Clones of the old branch need a reset to the fork.


### Docs and working rules (`d93c033`)
- AGENTS.md: lock-taking features must check the global pause; detect
  without the lock; workflow edits are validated and dry-run before reload;
  live checks only by log and screenshots; all JS tests via
  `node --test tests/*.cjs`; no co-author trailers on fork commits.
- Lootbug help text in the settings page describes the new flow.
- Development notes: restart checklist and the obelisk timer analysis (not
  built: needs its own digit references and a workflow step; the gain is at
  most about 60 s per 20 min cooldown).


### Workshop costs with a '4' readable; misread diagnostics (`565cd02`)
- Problem: Workshop rows were skipped 248 times ("cost ... unreadable"): the
  third cost column draws the '4' one sub-pixel shifted, which matched no
  glyph reference clearly. New reference `images/smart_craft/digits/4_3.png`
  from a live frame. Offline on 239 saved frames, only the failing frame's
  reads changed (two Workshop rows now read).
- Problem: "list position unknown after scrolling" stopped 101 scans early;
  no saved frames show it. The before/after frames (and frames with an
  unreadable Workshop cost) are now saved to `temp/smart_craft_debug/`
  (newest 40, git-ignored) for the next analysis.
- Verified: 305 Python tests (real-crop regression test fails without the new
  glyph). Not verified live.


### Faster screenshots with exec-out (`0ee6f38`)
- Each capture used three ADB calls (screencap to the device, pull, rm);
  Smart Craft and workflows take thousands of screenshots per day.
- New setting `SCREENSHOT_CAPTURE_METHOD` (`exec_out` default, `pull` = old
  pipeline; WebUI). `exec_out` streams the PNG in one call
  (`adb(..., binary=True)`); staging file, validation, device binding, atomic
  publish and the no-stale-fallback rule are unchanged. After an exec-out
  failure the process switches to `pull`.
- Benchmark (read-only, 10 each, median): exec_out 0.22 s, pull 0.35 s, raw
  0.27 s.
- Verified: 302 Python tests (screen cache: exec-out path, fallback to pull,
  invalid PNG never replaces the cache; existing tests pinned to `pull`).
  Not verified in the running bot (needs a restart).
- Follow-up commit: Smart Craft opens the main menu and its pages by polling
  every 0.25 s until the page is ready (up to 3 x `SMART_CRAFT_UI_DELAY_S`)
  instead of one fixed delay: earlier when the game is fast, more tolerant
  when it is slow. Other fixed delays are unchanged.


### Smart Craft crafts for the next purchase (`e9689c9`)
- Problem: each cycle turned all ore into bars (target = sum of every visible
  upgrade's need), switching 1x/5x per bar; cycles held the game 250-360 s and
  crafted 2179 bars for 38 purchases.
- New setting `SMART_CRAFT_CRAFT_TARGET` (`next` default, `all` = old
  behaviour; WebUI). `next`: per bar the target is the cheapest row's need;
  the round buys it and the next round crafts for the following one (up to
  `SMART_CRAFT_MAX_ROUNDS`). Leftover ore is crafted in 1x only if those
  presses can reach the target. Behaviour change: ore is kept as ore instead
  of being crafted ahead.
- Verified: 299 Python tests. Not verified live (needs a restart); watch cycle
  length and purchases per cycle.


### Lootbug is taken within seconds (`68c4361`)
- Problem: a lootbug stayed on screen for minutes although the run needs three
  taps. Scans ran every 180 s; a seen lootbug needed the action lock and only
  retried every 15 s, losing to bombs and Smart Craft (255 postpones in one
  log).
- Lootbug now scans without the action lock (screenshot only) and takes the
  lock only when a lootbug or an open Buy box is visible. If the lock is busy
  it waits up to the new `LOOTBUG_LOCK_WAIT_S` (45 s, WebUI), listed in
  `state.workflows_waiting` so Smart Craft pauses for it, then re-detects on a
  fresh frame. Default `LOOTBUG_CHECK_INTERVAL_S` 180 -> 15 s. The tap / Buy /
  close sequence is unchanged (fixed waits not replaced by polling: the saving
  would be 2-3 s and the existing checks depend on them).
- Verified: 297 Python tests (40 lootbug: no lock without a lootbug, waiting
  for and re-detecting after the lock, pause while waiting, zero wait). Not
  verified live (needs a restart).


### Floor trip timing in the log; drone purchase confirmed live (`33339b0`)
- Floor trips (request: "the last trip was very short"): no real trip had
  ever run - every attempt returned within 7 s because the Auto toggle was
  unreadable (fixed in `267d269`). Trips now log their planned return time and
  the Auto state at the start, and the real duration at the end
  (`started` is stored in `smart_craft_trip.json`; older files still load).
- Drone purchase: confirmed live at 10:50 with the swipe area
  [80,420,820,1350] - Drone Upgrades tab shown, Max and Exchange hit, prestige
  done.
- Verified: 294 Python tests. Floor trips still need a restart and a live trip.


### Pause after current (`1cfc7ee`)
- Request: a WebUI option to pause the automation queue after the current
  automation has finished.
- New dashboard button **Pause after current** (command
  `automation_pause_toggle`, runtime flag `state.automation_paused`). All
  lock-taking features (Workflows, Smart Craft, Lootbug, Freebies, Founders,
  Notices) check it before taking the action lock; the running action
  finishes. Queued manual workflow runs wait for Resume. Level detection keeps
  running. Not persisted.
- Verified: 294 Python and 27 JS tests (all `tests/*.cjs`; scheduler, every feature, button
  states). Not verified live (needs a restart).


### Smart Craft: optional gold upgrades (`e1744e8`)
- Request: an option to enable or disable upgrades that cost gold.
- In game each upgrade costs either bars or gold; Smart Craft only ever bought
  bar rows. New setting `SMART_CRAFT_BUY_GOLD_UPGRADES` (default off = never
  spend gold, as before; WebUI hint). On: after the bar rows of each page, buy
  every gold row whose Buy button is lit; a purchase counts only when a fresh
  frame shows the row unaffordable or its cost text changed. Off also skips a
  row that would cost bars and gold (none seen; before, such a row would have
  been bought).
- Verified: 287 Python and 14 JS tests; offline the gold reader finds the gold
  rows on four real frames (all unaffordable). Not verified live.


### Floor Auto restored after floor trips; bombs, drones and menus (`267d269`)
- Problem: floor auto-descend was off. Every Smart Craft floor trip since at
  least 08:00 moved 19 -> 11 and straight back (6-7 s) with "floor Auto toggle
  not recognised": the off state is dark maroon, the reader only knew bright
  red. Auto was also read after the move, when picking a floor had already
  switched it off (inferred), so it would never have been switched back on.
- Smart Craft: `_auto_kind` reads dark red as off; `floor_auto_on()` reads Auto
  before the move; an undone trip switches Auto back on.
- Problem: auto prestige failed in all 30 runs since 05:00 (Drones page on the
  Drone Suits tab) and left the Drones menu open, so bombs and obelisk checks
  matched nothing until Smart Craft closed it. The bomb rotation (5 rounds,
  57 s every 90 s) held the action lock 63% of the time.
- Local workflows: see the table below (bombs every 30 s with a leftover-menu
  close, drone tab/swipe/cleanup).
- Verified: 282 Python and 14 JS tests; real frames classify Auto on/off/menu
  correctly; offline engine dry run of the drone and bomb workflows; live: bomb
  runs take 10-11 s, a failed drone step closes the menu (10:29). Not yet
  verified: a live floor trip (needs a restart), a successful drone purchase.

## 2026-11-23

### Smart Craft pauses for waiting workflows (`431e6ab`)
- Problem: Smart Craft held the action lock for 5-8 min per cycle; the
  obelisk check ran only every 8-14 min (interval 250 s) and the bomb
  rotation had ~10 min gaps.
- Busy auto workflows are recorded in `state.workflows_waiting`; Smart Craft
  pauses before each page and between bars, closes the menu, lets them run
  (`workflows.retry_waiting_now()`), takes the lock back and continues with
  its scan. New setting `SMART_CRAFT_YIELD` (default on, WebUI).
- Verified: unit tests (280 Python, 14 JS). Not yet observed live (needs a
  process restart).

### Safe drone-point purchase before prestige (`f68f2ee`)
- Problem: the 23:12 prestige ran with unspent gold. The Drones page keeps its
  scroll position; one swipe did not reach the top and the fixed-coordinate
  Max/exchange taps missed.
- New templates `menu/permanent/drones/drone_max_tpl.png` and
  `drone_exchange_tpl.png` (1.0 on the reference frame, <= 0.69 elsewhere).
- Verified: offline template scoring only.

### Prestige page scroll position, Drone Points (`9014f3d`)
- Documented that the Prestige page keeps its scroll position (the Prestige
  box is at the top) and that Drone Points survive prestige (wiki).

### Freebies close template (`e85132e`)
- Problem: the shop stayed open after a claim; the shipped `close_menu.png`
  scores 0.655-0.71 on this layout.
- `FREEBIES_CLOSE_TEMPLATE` is configurable (validation, overrides, API,
  WebUI hint); default unchanged (`close_menu.png`).
- Verified: unit tests; offline, `workflows/menu/close_menu_tpl.png` scores
  1.0 on the stuck frame. Live claim after a restart not yet observed.

### Bomb rotation and obelisk button (`0f17022`, `7daae08`)
- Documented the single 5-round bomb rotation and the fixed-position obelisk
  HUD tap (the button icon changes with every obelisk level).

### Workshop, Lootbug popup, Claim Victory, single instance (`3174698`)
- Smart Craft reads and buys permanent Workshop upgrades (Upgrades first).
- Lootbug: optional `LOOTBUG_CLOSE_POPUP` taps the popup X after a verified
  Buy; templates `Lootbug/lootbug_free.png`, `lootbug_popup_close.png`.
- Obelisk: `obelisk/claim_victory_tpl.png` for the post-victory screen.
- `run_server` refuses to start a second bot when port 6001 is taken.

### Development notes (`e46aed6`)
- Added [DEVELOPMENT_NOTES.md](DEVELOPMENT_NOTES.md) with verified game facts,
  wiki references, the local workflow setup and verification methods.

### Smart Craft and early-game support (`40f212d`)
- New feature Smart Craft: reads bar-cost upgrades, crafts missing bars
  (5x with 1x fallback), buys upgrades; optional floor trips and surplus-ore
  selling. Bar, ore, digit and page templates under `images/smart_craft/`.
- Obelisk, prestige and HUD workflow templates under `images/workflows/`.

## Local Configuration Changes (not versioned)

Backups of each step are kept in the session scratchpad, not in the repo.

| Date | File | Change |
| --- | --- | --- |
| 2026-11-23 | `user_workflows.json` | `auto_prestige` triggers on the "Level Capped" HUD template; unconditional floor-Auto tap removed. |
| 2026-11-23 | `user_workflows.json` | `prestige` opens the page, scrolls to the top, and only then calls the new helper `prestige_execute` (Sell All, drone points, Prestige). |
| 2026-11-23 | `user_workflows.json` | `buy_drone_points`: three fast swipes to the top, Max and exchange by template (a miss aborts the prestige). |
| 2026-11-23 | `user_workflows.json` | `obelisk_fight_attack`: fixed tap (843,440), Claim Victory branch. |
| 2026-11-23 | `user_workflows.json` | `bomb_rotation_early_game`: single 5-round rotation; other bomb rotation inactive. |
| 2026-11-23 | `user_workflows.json` | Intervals: `obelisk_fight` 60 s (user had set 250 s), `bomb_rotation_early_game` 90 s. |
| 2026-11-23 | `user_settings.json` | Lootbug Free/close templates and `LOOTBUG_CLOSE_POPUP`; `FREEBIES_CLOSE_TEMPLATE = workflows/menu/close_menu_tpl.png`. |
| 2026-11-23 | `user_settings.json` | Set by the user: `SMART_CRAFT_FLOOR_TRIPS`, `SMART_CRAFT_SELL_SURPLUS_ORE` on, `SMART_CRAFT_INTERVAL_S` 300. |
| 2026-11-24 | `user_workflows.json` | `bomb_rotation_early_game`: close a leftover menu first, then one round per run, interval 30 s (was 5 rounds every 90 s). |
| 2026-11-24 | `user_workflows.json` | `buy_drone_points`: tap the "Drone Upgrades" top tab; swipe area [80,420,820,1350]; Max/Exchange optional, each followed by `if last_step_failed` -> close menu and abort. |
| 2026-11-24 | `user_workflows.json` | `buy_drone_points` swipe area [80,420,820,1350] (the default area started the finger on the Drone Suits tab); confirmed live 10:50. |
| 2026-11-24 | `user_settings.json` | `LOOTBUG_CHECK_INTERVAL_S` 180 -> 15 (scans no longer take the action lock). |
| 2026-11-24 | `user_workflows.json` | `obelisk_fight_attack`: `defer` 900 s in the damage-warning branch (needs the restart that brings the new step type). |
| 2026-11-24 | `user_workflows.json` | `bomb_rotation_early_game`: Plenty/Basic/Chain conditions `use_prev_screenshot` (needs the restart). |
| 2026-11-24 | `user_settings.json` | `startup_defaults.freebies_enabled` and `lootbug_enabled` true (both stayed off after every restart). |
| 2026-11-24 | `user_settings.json` | `FREEBIES_DIAMONDS_PER_CLAIM` 28 -> 5 (the pack gives 5; earlier gem statistics are overcounted). |
| 2026-11-24 | `user_workflows.json` | `buy_drone_points`: `read_number` of the drone point counter before Max and after Exchange; unreadable or not increased -> close menu, abort (needs the restart). |
| 2026-11-24 | `user_settings.json` | `SMART_CRAFT_BUY_GOLD_UPGRADES` true (set by the user in the WebUI; gold rows are bought with the bar upgrades). |
| 2026-11-25 | `user_workflows.json` | `bomb_rotation_early_game`: four `if template_not_visible(count_zero_tpl)` drain steps after Basic (wait 2.4 s + Fire); reloaded live 06:00. Backup before the edit in the session scratchpad. |
| 2026-11-25 | `user_workflows.json` | `obelisk_fight`: `use_items` pickaxe items (cooldown key `obelisk`) before the fight; `obelisk_fight_attack` damage-warning branch: `item_cooldown obelisk 7200`; `bomb_rotation_early_game`: `use_items chaos_totem` (reserve 2). Inactive until `ITEMS_ENABLED`; needs the restart that brings the new step types. Backup in the session scratchpad. |
| 2026-11-27 | `user_settings.json` | `SMART_CRAFT_TIMING_LOG` true (timing experiment, step 1; switch off afterwards). Backup in the session scratchpad. |
| 2026-11-27 | `user_settings.json` | `ITEMS_COMBINE_SKILL_BITS` true, `ITEMS_SKILL_TREE` true, `ITEMS_SKILL_TREE_INTERVAL_S` 1800, `ITEMS_SKILL_TREE_DRY_RUN` true (no node is bought until dry run is switched off). Backup in the session scratchpad. |
| 2026-11-27 | `user_settings.json` | `FREEBIES_CHECK_INTERVAL_S_SLOW` 2700 -> 900 (Store visits every 15 min; the pack banks two 10-min claims). Backup in the session scratchpad. |
| 2026-11-25 | `user_workflows.json` | `bomb_rotation_early_game`: Infinity Bomb (select + Fire) after Plenty, plus four drain steps on the slot-5 count (ROI [510,1245,550,1285]); reloaded live. Backup in the session scratchpad. |
