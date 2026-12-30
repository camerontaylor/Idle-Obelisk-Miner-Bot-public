# Standing rules

The rules that outlived the plans they were written in. The plans are finished
and sit in [archive/](archive/README.md); these parts of them are still binding
for every change, so they live here (moved 2026-12-31,
[SIMPLIFY_PLAN.md](SIMPLIFY_PLAN.md) S7). Working instructions for a session
are in [AGENTS.md](../AGENTS.md); this file is what a change must keep.

Sources: sections 2.2 to 2.4 of
[archive/ARCHITECTURE_IMPLEMENTATION_PLAN.md](archive/ARCHITECTURE_IMPLEMENTATION_PLAN.md)
(section 1 below, text unchanged apart from the section numbers; phase numbers
in it refer to that plan), section 0 of
[archive/ARCHITECTURE_REMAINING_PLAN.md](archive/ARCHITECTURE_REMAINING_PLAN.md)
(section 2) and section 11 of
[archive/ARCHITECTURE_PROPOSAL.md](archive/ARCHITECTURE_PROPOSAL.md) (section 3).

## 1. Prestige safety

A prestige is irreversible: it resets the run (floors, upgrades, ore, gold). On
2026-12-04 a restart switched `auto_prestige` back on from its default and
prestiged the owner's deep run. The only taps that prestige are in the
`prestige` workflow (`config/config_workflows.py`): the prestige button
template, then the confirm template, followed by the `mark_prestige` step.
Since 2026-12-30 ([SIMPLIFY_PLAN.md](SIMPLIFY_PLAN.md) S2) one mechanism decides
it: `features/policy/prestige.py` behind `features/prestige_gate.py`, from the
strategy's prestige fields; the names `FLOOR_PRIORITY` and the old decision
table in the rows below are history, the cases are not.

### 1.1 Layers (built in phase 0, kept by every change since)

1. **No device in development.** The implementer works on hosts with no
   emulator and never runs `adb`. In addition `core/adb_helper.adb()` raises
   `RuntimeError("OBELISK_NO_DEVICE is set")` when the environment variable
   `OBELISK_NO_DEVICE=1` is set, and `tools/run_tests.sh` exports it. A
   test that reaches a real ADB call fails instead of tapping.
2. **One interlock in code: `prestige_allowed()`.** A single pure function
   (phase 0: `features/prestige_gate.py`; from phase 5b it delegates to
   `features/policy/prestige.py`) returns `(allowed: bool, why: str)`.
   - Phase 0 to 1: allowed only if the `auto_prestige` runtime entry exists
     **and** its `enabled` is `True`.
   - From phase 1: allowed only if `strategy.current().prestige.rule !=
     "never"`.
   It is checked in **two** places in the workflow engine, so a user-edited
   copy of the workflow in `config/user_workflows.json` cannot get past it:
   - at the start of `_run_workflow` and `_step_call_workflow` when the
     slug is `prestige` (manual "Run now" included): refused -> log
     `[PRESTIGE] refused: <why>`, the run ends as failed, nothing is tapped;
   - in `_step_click_template` before tapping either prestige template:
     refused -> the step fails without a tap (a non-optional step, so the
     workflow aborts).
3. **Triggers cannot start a prestige** (the prestige part of inv. 5.7):
   `queue_run("auto_prestige")` is refused and logged unless
   `prestige_allowed()`, and the `prestige_level` watcher's detect returns
   `None` unless `prestige_allowed()`. Only `auto_prestige` changes here:
   the other triggered workflows that run while their Auto is off
   (`floor_manager` from the buff watchers, `grainbow_fire` from the stars
   worker while a drone pause mode is set) keep today's behaviour; the
   owner decided both on 2026-12-12 (phase 2, item 5).
4. **Missing means never.** Every place that derives "this run prestiges"
   treats a missing, unreadable or unknown value as *never*. This holds for
   the phase 1 adapter, the phase 2 migration and the phase 5/5b policy.
5. **Shadow before control.** No new code decides a prestige until it has
   run in shadow (logged, not acting) for at least one full run and the
   coordinator has compared it with the old check (phase 5 shadow, phase
   5b control).
6. **Operations (coordinator).** Deploy only when the live run's strategy
   is a never-prestige one, or when the owner explicitly accepts the
   risk for that deploy. After each restart check, read-only:
   `[STRATEGY]` startup line (from phase 1) says `prestige never`; no
   `[PRESTIGE]` line other than refusals; the `prestige` workflow did not
   run (`[WF]` lines). Never press "Run now" on `prestige` or
   `auto_prestige` to test. The design's stage 5 check "one prestige per
   preset" means **observing the next prestige the owner's chosen strategy
   makes on its own**, never inducing one.

### 1.2 Prestige safety tests

`tests/test_prestige_safety.py`, created in phase 0 and extended by phases
1, 2 and 5. Every phase runs it. Each test drives the real engine
functions with `find_template` / screen mocked to always match and the tap
function mocked, then asserts the prestige taps were **not** sent.

| # | Phase | Case | Expect |
|---|---|---|---|
| 1 | 0 | `_step_click_template` with `prestige_btn_tpl` and `prestige_confirm_tpl`, `auto_prestige` off | step returns False, no tap |
| 2 | 0 | same with the `auto_prestige` runtime entry missing | no tap |
| 3 | 0 | `_run_workflow("prestige", ..., manual=True)` with `auto_prestige` off | refused, no tap, no `mark_prestige` |
| 4 | 0 | `auto_prestige` on, `prestige_check` due, prestige workflow runs | both taps sent (the interlock does not block a wanted prestige) |
| 5 | 0 | `queue_run("auto_prestige")` with its Auto off | returns False, nothing queued |
| 6 | 0 | `prestige_level_detect` with `FLOOR_PRIORITY` happybot, level above `HAPPYBOT_PRESTIGE_LEVEL`, `auto_prestige` off | `None` |
| 7 | 0 | `OBELISK_NO_DEVICE=1`, call `core.adb_helper.adb("shell", "input", "tap", "1", "1")` | raises before any subprocess |
| 8 | 1 | adapter on the live-config fixture (below) | `prestige.rule == "never"`, name `deep` |
| 9 | 1 | adapter grid: every `FLOOR_PRIORITY` x `auto_prestige` in {on, off, missing} | rule is never unless `auto_prestige` is on |
| 10 | 2 | migration of the live-config fixture | active preset `deep`, rule never, old keys left in place |
| 11 | 2 | migration of an empty, a missing and a corrupt `user_settings.json` | a never-prestige preset, logged |
| 12 | 2 | every preset in `config/strategies.py` | rule never unless the name is in `PRESTIGING_PRESETS` (a literal tuple in the test file, so a new preset prestiges only by an explicit test change) |
| 13 | 2 review | switching to a preset whose effective rule prestiges | asks first; nothing changes without confirm |
| 14 | 2 review | a store file setting `prestige.rule` or an unknown rule | rule never, logged |
| 15 | 2 review | `reset_all` that would arm prestige | asks first; nothing changes without confirm |
| 16 | 2 review | a store removed after `ensure_store` | deep, never (not the legacy adapter) |
| 17 | 5 | `prestige_level` watcher detect and fire | detect queues nothing; fire queues `auto_prestige` only, never `prestige` |
| 18 | 5 | `prestige.decide` for every never preset, over a grid of level, run time, XP stall, Exp stock and target hold | `never`, never `due`. Since 2026-12-30 (table deleted, docs/SIMPLIFY_PLAN.md S2) the same grid on the live path, also with both limits set: the interlock refuses, the watcher is silent, no limit is due, the real `auto_prestige` steps tap nothing |
| 19 | S2 | every preset and the conservative record; unset or non-numeric limits on every fact | both limits 0; never due |
| 20 | S2 | `prestige.after_minutes` set | due only with a known run age at or past the limit and a level reading of this run no older than 30 s |
| 21 | S2 | `prestige.at_floor` set | due only with a deepest floor at or past the limit, an exact current floor, a run at least `min_run_s` old and the same level reading |
| 22 | S2 | both limits set with rule never or unknown; missing record; unreadable facts | never due |
| 23 | S2 | `prestige_gate.limit_facts` on the real modules | a level reading older than 30 s, a stale or missing floor and an unread deepest floor are unknown; one failing part leaves the others |
| 23a | S2 review | a manual prestige the tracker has not confirmed yet (real run tracker, old run past both limits) | neither limit due on the old run's age or deepest floor; due again only on the new run's own numbers |
| 23b | S2 review | a preset switch between the check's read and the limit check | the limit check gets the record the decision read |
| 23c | S2 review | an old run at its "at the latest" level, then a manual prestige: low fresh readings before the tracker confirms the drop | the watcher returns nothing and the check step is not due until the new run has started |
| 24 | S2 | the real `prestige_check` step, level and XP rule and the stall path | due by a limit only when set and fresh; the target hold comes first, the buff hold still postpones, a failing limit reader is not a prestige |

**Live-config fixture** `tests/data/strategy/live_2026-12-11.json`: only
these values, copied by the coordinator from saturn into the phase 1
issue (no other keys, no LAN data): `floors.FLOOR_PRIORITY` "veinmorph",
`floors.PETS_PRESTIGE_LEVEL` 163, `floors.HAPPYBOT_PRESTIGE_LEVEL` 137,
`floors.CONTRACT_PLAN` "deep", `floors.BUY_ALL_PASSES` 0,
`arbiter.ARBITER_AUTOFIRE` "on", and the workflow toggles `auto_prestige`
false, `prestige` false, `floor_manager` true, `contracts_delve` false,
`grainbow_fire` false, `target_upgrade` true, `contracts_buy` false,
`exp_gain_rush` false.

### 1.3 Checklist in every PR

- [ ] `tests/test_prestige_safety.py` passes; no case removed or weakened.
- [ ] No new caller of the `prestige` workflow, `mark_prestige` or the
      prestige templates.
- [ ] Every new "does this run prestige?" derivation defaults to never.
- [ ] No code path added that sets a workflow's `enabled` or a strategy's
      prestige rule except the owner's dashboard controls.
- [ ] Nothing run against a device; `OBELISK_NO_DEVICE=1` on every test
      command.

## 2. Rules every change keeps

- **Prestige safety.** `tests/test_prestige_safety.py` passes with no case
  removed or weakened. No new caller of `prestige`, `mark_prestige` or the
  prestige templates. Every "does this run prestige?" defaults to never.
  `OBELISK_NO_DEVICE=1` on every test command. Deploy only while the live
  strategy never prestiges, or with the owner's explicit acceptance. Turning
  the Prestige switch on keeps its confirm step.
- **Shadow before control.** A change that can alter what the bot taps first
  ships its new path as a journaled shadow beside the live one
  (`temp/decisions.jsonl`). It cuts over in a second, small PR after the
  differences have been reviewed, and the owner has agreed any difference that
  is a behaviour change. A parity grid whose golden answers the old code wrote
  (as `tests/test_floor_mode_parity.py`) serves the same purpose for a pure
  function.
- **Cold-start and transition review.** Each cutover PR states what a fresh
  process, the old state file, a workflow in the middle of a run, and a restart
  during the boot wait each see. It has at least one test that builds the
  post-restart state, with `floor_auto._started_ts` set (a cold-start path was
  lost twice, in PR #8 and PR #22, because the harness left it at None).
- **Tests pin behaviour, not module variables.** New tests assert on the
  Decision, the claim, the journal record or the taps sent, not on module
  globals.

## 3. Where new things go

From the accepted design. "Bomb row" and "the strategy's bomb order" are the
combo rows now ([COMBO_ROWS_PLAN.md](COMBO_ROWS_PLAN.md)): one editable row per
situation is the only decision for a bomb, the pulse and the suits.

| Adding | Put it in |
|---|---|
| A new thing to detect on screen | a watcher, and a belief key for what it saw |
| A new thing the miner can be doing (an event floor, an obelisk fight, a dig) | an activity: its claim, its place in the order, its bomb row |
| A bomb that goes to waste because nothing takes the miner where it is useful | a spend activity like `vein_spend` or `delve` |
| A new owner preference between bombs | the strategy's bomb order |
| A new condition for Chain, a drone or a suit | a row in that table; a new fact if no existing one says it |
| A new goal | a preset composed from existing fields; a new field only when no existing one fits |
| A new purchase | a buy plan row or a target |
| A new menu routine | a workflow (taps and checks only) |
| A new "never do X when Y" | a guard |
| A new game fact, zone or bomb | the Game tier |
| A new progress milestone | the Account tier |
| A reaction that must beat the 30 s tick | a watcher event that wakes the arbiter; a reflex only if a tick is too slow |

A change that fits none of these is a sign the model is missing a concept,
and is worth raising before it is coded.

A change that fits none of these is a sign the model is missing a concept,
and is worth raising before it is coded.
