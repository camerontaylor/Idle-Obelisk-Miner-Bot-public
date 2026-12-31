# Architecture Implementation Plan (2026-12-11)

> **Archived 2026-12-31** ([README.md](README.md)): The phased build of the proposal (phases 0-6), all merged, and section 11 with the owner requests of 2026-12-12/13. Its prestige safety layers, test table and PR checklist are in [STANDING_RULES.md](../STANDING_RULES.md) section 1. This file is history and is no longer kept current.

How [ARCHITECTURE_PROPOSAL.md](ARCHITECTURE_PROPOSAL.md) ("the design")
gets built. The design is accepted as written (owner, 2026-12-11); this
plan does not change it. Where this plan says *how* and the design says
*what*, the design wins: raise a conflict instead of resolving it.

- **Implementer:** DeepSeek in jcode (Paseo profile "DeepSeek · high
  (jcode)"), one phase at a time.
- **Coordinator:** the Claude session or the owner. Reviews each phase PR,
  merges it, deploys it and talks to the automator session that runs the
  live bot.
- **Base:** fork branch `saturn-autoplay` at `e00d543` (owner rules c and e
  built in `3c148e6`; g and h in `24e4ac2`).

Section 1 lists the rules for every phase. Section 2 is prestige safety and
applies throughout. Sections 3 to 9 are the phases. Section 10 says what the
owner sees change and when.

---

## 1. Rules for every phase

### Read first

1. `AGENTS.md` (working rules; the "Architecture Rules" and "Verification"
   sections apply in full).
2. The design, sections 1, 3, 5 to 9, and section 10 (owner decisions).
3. [DECISION_INVENTORY.md](DECISION_INVENTORY.md): only the sections the
   phase names. It describes today's code (file:line at `f11ca57`; line
   numbers have drifted, so find the symbol with `rg`).
4. This section, section 2, and your phase.

### Where and how to work

- **Host:** triton or dysnomia, in a git worktree of
  `~/repos/Idle-Obelisk-Miner-Bot` (or a fresh clone of the fork). **Never
  saturn.** Saturn runs the live bot and its emulator; nothing in this
  plan needs it.
- **Branch:** `arch/p<N>-<slug>` (for example `arch/p0-safety`), created
  from the latest `fork/main` (`fork/saturn-autoplay` until 2026-12-13, now
  merged into `main`). One branch and one PR per phase, with `main` as the
  base. Phases with letters (3a, 3b) get one
  PR each.
- **Push** the branch to `fork`. Open the PR. **Do not merge, deploy,
  restart the bot or message the automator.** The coordinator does those.
- **Commits:** English, small, one concern each. No co-author trailers.
  Never commit `config/*.json`, `temp/`, secrets, LAN addresses or account
  names.
- **Tests:** run named test files with
  `OBELISK_NO_DEVICE=1 nice python -B -m unittest tests.test_x tests.test_y`
  (after phase 0 `tools/run_tests.sh` sets the variable itself). Phase PRs
  list every command run and its last line (`OK` / `FAILED`). CI on the
  exact head decides.
- **Never:** start `main.py`, `tray_runner.py` or the bot; import
  `bot_app` (importing it can connect ADB); run `adb`; run a tool that
  needs a device; press anything on a live dashboard. Dashboard work is
  checked in `tools/dashboard_preview.py` and `tools/dashboard_shots.mjs`
  only.

### Scope discipline

- A phase marked "behaviour: none" must pass the **existing** tests
  **unchanged**. If an existing test fails, stop. Do not edit the test to
  match: a failing old test means behaviour changed. Report it in the PR
  and ask.
- A phase that changes behaviour does so **only** in the rows listed in its
  "Behaviour" line. Each such change gets its own commit, its own test, and
  a line in the PR body citing the owner decision (design section 10
  letter).
- No drive-by refactors, renames or formatting outside the files the phase
  touches. Move existing code only where the phase says so.
- If the design and the code disagree in a way the phase does not cover,
  stop and write the question in the PR. Do not guess.

### Hand-back (PR body)

```
Phase: P<N> <name>
Design sections: ...
Behaviour change: none | list (decision letter, commit)
Prestige safety: checklist of section 2.4, each item ticked or explained
Tests run: <command> -> <last line>, one per line
Open questions: ...
Docs updated: CHANGELOG, DEVELOPMENT_NOTES, PROJECT_CONTEXT, design status line
```

Every phase updates `docs/CHANGELOG.md` (dated entry: problem, change,
commit, verification, still unverified) and appends one line to the
"Implementation status" table at the end of this file.

---

## 2. Prestige safety

A prestige is irreversible: it resets the run (floors, upgrades, ore,
gold). On 2026-12-04 a restart switched `auto_prestige` back on from its
default and prestiged the owner's deep run (`workflows._saved_auto`
docstring). As this plan is written the live bot is in a deep run again
(`auto_prestige` off, `FLOOR_PRIORITY` veinmorph, `CONTRACT_PLAN` deep). An
accidental prestige at any point in this project throws that run away.

### 2.1 How a prestige happens today

The only taps that prestige are in the `prestige` workflow
(`config/config_workflows.py`): `menu/permanent/prestige/prestige_btn_tpl`
(arms) and then `menu/permanent/prestige/prestige_confirm_tpl` (confirms),
followed by the `mark_prestige` step. Before those taps the same workflow
also does Sell All and spends gold on drone points, which a deep run does
not want either.

Three paths reach the `prestige` workflow:

| Path | Gate today | Gap |
|---|---|---|
| `auto_prestige` workflow -> `prestige_check` step -> `call_workflow prestige` | the scheduler runs `auto_prestige` only while its Auto switch is on | none while the switch is honoured |
| `prestige_level` watcher (`features/detect_level.py`) -> `queue_run("auto_prestige")` | `mode_prestige_level()` is non-zero only in `pets` / `happybot` | `queue_run` and `_run_workflow` never check `enabled` (inv. 5.7): with `FLOOR_PRIORITY` happybot and `auto_prestige` **off**, the watcher still prestiges |
| Dashboard "Run now" on `prestige` or `auto_prestige` (`manual_trigger`) | master switch only | runs regardless of strategy |

The defaults also disagree about a missing `auto_prestige` runtime entry:
`floors.prestige_runs()` reads it as off, while `floors.deep_run()`,
`beliefs.py` (`enabled` default `name == "auto_prestige"`) and the
workflow's `enabled_default: True` read it as on.

### 2.2 Layers (built in phase 0, kept by every later phase)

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

### 2.3 Prestige safety tests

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

### 2.4 Checklist in every PR

- [ ] `tests/test_prestige_safety.py` passes; no case removed or weakened.
- [ ] No new caller of the `prestige` workflow, `mark_prestige` or the
      prestige templates.
- [ ] Every new "does this run prestige?" derivation defaults to never.
- [ ] No code path added that sets a workflow's `enabled` or a strategy's
      prestige rule except the owner's dashboard controls.
- [ ] Nothing run against a device; `OBELISK_NO_DEVICE=1` on every test
      command.

---

## 3. Phase 0: safety and journal (design stage 0)

**Goal.** The prestige layers of 2.2 (1 to 3), the journal fields stage 3
needs, and setting changes in `bot.log`.

**Behaviour.** Bug fix only: nothing can start a prestige while
`auto_prestige` is off: not the level watcher (inv. 5.7), not a trigger,
not "Run now" on `prestige` (new; see section 10, question 1). Other
workflows' triggers are unchanged.

**Tasks.**

1. `core/adb_helper.py`: the `OBELISK_NO_DEVICE` check at the top of
   `adb()`. `tools/run_tests.sh`: `export OBELISK_NO_DEVICE=1`. Mention it
   in the test commands of `AGENTS.md` and `docs/DEVELOPMENT_NOTES.md`.
2. `features/prestige_gate.py`: `prestige_allowed()` as in 2.2 item 2,
   phase-0 rule. Pure apart from reading `state.workflows`.
3. `features/workflows.py`: the two checks of 2.2 item 2 and the
   `queue_run` check of item 3 (for `auto_prestige` only). Log lines
   `[PRESTIGE] refused: ...` and
   `[WORKFLOWS] 'auto_prestige' trigger by <source> refused: <why>`.
4. `features/detect_level.py`: `prestige_level_detect` returns `None`
   unless `prestige_allowed()`.
5. Unify the missing-entry default: `floors.deep_run()` and
   `beliefs.py` read a missing `auto_prestige` entry as off (not
   prestiging), like `prestige_runs()`. In the live bot the entry always
   exists (`temp/workflow_auto.json`), so nothing changes there; say so in
   the PR.
6. Journal (design section 9, "What the journal must hold"): extend the
   record written by `arbiter._finish` / `write_journal` with
   `actuated` (the bomb `manage_autofire` switched to or kept),
   `forced` (the bomb a prestige or workflow step forced, else null),
   `exp_gain_level`, `exp_gate_open`, `world2`, `deepest_floor`,
   `parked_floor`, `parked_is_climb_floor`, and `settings` with
   `PRESTIGE_TRANSMUTER`, `FLOOR_PRIORITY`, `STAR_CHASE_FROM_FLOOR`. Read
   them where `manage_autofire` already has them; do not add screen reads.
   `tools/arbiter_journal.py` prints the new fields and its `--ready`
   report counts records that have them.
7. Setting changes in `bot.log` (inv. 5.16): the settings patch API and the
   workflow Auto toggle log `[SETTINGS] <key>: <old> -> <new> (dashboard)`
   and `[WORKFLOWS] '<slug>' Auto <on|off> (dashboard)`.
8. `tests/test_prestige_safety.py` cases 1 to 7.

**Tests.** `test_prestige_safety`, `test_workflow_engine`,
`test_workflow_safety`, `test_triggers`, `test_watchers`, `test_arbiter`,
`test_arbiter_cutover`, `test_autoplay`, `test_settings_patch_api`,
`test_prestige_hold`, `test_verified_taps`.

**Done when.** All listed tests pass. Existing tests pass unchanged
except where a test relied on a trigger or "Run now" starting a prestige
with `auto_prestige` off; list any such test in the PR with the reason.

**Deploy (coordinator).** Live run is deep, so the interlock refuses every
prestige; expected. After the restart: no `[PRESTIGE]` lines except
refusals, journal records carry the new fields.

---

## 4. Phase 1: strategy adapter (design stage 1)

**Goal.** One object answers every "which mode are we in?" question. It is
built from today's settings and toggles; nothing reads a mode anywhere
else.

**Behaviour.** None.

**Tasks.**

1. New package `features/policy/` with `__init__.py` and `strategy.py`.
   Frozen dataclasses, field names from design section 5 where they exist.
   The adapter needs these fields (the minimum; add a field only when a
   call site needs it, and list it in the PR):

   | Field | Built from (today) |
   |---|---|
   | `name` | `auto_prestige` on: `happybot` / `pets` by `FLOOR_PRIORITY`, else `prestige`. Off or missing: `leveling` if `FLOOR_PRIORITY` leveling, `farm` if `grainbow_fire` on, else `deep` |
   | `prestige.rule` | `never` unless `auto_prestige` is on; then `level` if a level applies, else `xp` |
   | `prestige.at_level`, `prestige.latest_level`, `prestige.source` | the logic in `workflows._prestige_check_xp` (happybot, pets, `PRESTIGE_TARGET_LEVEL`, `PRESTIGE_MAX_LEVEL`) and `floors.mode_prestige_level()` |
   | `floor_mode` | `floors.floor_priority()` (raw value). Transitional: removed in phase 4 |
   | `activities` | frozenset: `target_farm` (`target_upgrade` on), `rainbow` (`grainbow_fire` on), `delve` (`contracts_delve` on) |
   | `bombs.exp.rule` | `tiers_happybot` in happybot, else `exp_gain_gate` |
   | `bombs.exp.floor_estimate_ok` | happybot |
   | `bombs.exp.first` | prestige rule is not never (today `exp_first=prestige_runs()`) |
   | `chain.always_running` | `floors.chain_kept_running()` |
   | `buy.upgrades` | `CRAFT_BUY_UPGRADES` |
   | `buy.buy_all_unlimited`, `buy.craft_buy_before_prestige` | `floors.pets_mode()` |
   | `buy.buy_all_passes`, `buy.contracts`, `buy.sell_surplus`, `buy.before_prestige` | `BUY_ALL_PASSES`, `CONTRACT_PLAN` (`off` when `contracts_buy` is off), `SELL_SURPLUS`, `("transmuter",)` if `PRESTIGE_TRANSMUTER` |

   `current()` builds the record on each call from the settings module
   (`getattr(s, KEY)` at call time, so live keys keep working) and
   `state.workflows`. Cheap enough per tick; no cache.

   `deep_run()` is not a strategy field: it is
   `current().prestige.rule == "never" and world1_done`, with
   `world1_done` from the run state in `floors.py`. Keep it as a function
   in `floors.py` that reads the strategy.

2. Replace each mode read with the strategy field that says what the call
   site means. Today's call sites (re-check with `rg` before starting):

   | Function | Call sites |
   |---|---|
   | `prestige_runs()` | `floors.py` 9 sites |
   | `deep_run()` | `beliefs.py`, `floors.py` |
   | `pets_mode()` | `econ.py`, `floors.py`, `workflows.py` (2, one is the `pets_mode` condition) |
   | `happybot_mode()` | `floors.py` 5, `workflows.py` 2 |
   | `mode_prestige_level()` | `detect_level.py` |
   | `chain_kept_running()` | `floors.py` |
   | `floor_priority()` / `active_priority()` | `floors.py`, `workflows.py`, `web/config_api.py` |
   | toggle reads used as modes | `floors.py` (`auto_prestige`), `targets.py` (`target_upgrade`), `arbiter.py` (`wf.*` beliefs) |

   Order: first make each old function a one-line delegate to the
   strategy; run the tests; then replace the call sites one module per
   commit; then delete the delegates. `active_priority()` keeps its
   Veinmorpher hysteresis (it is run state); it reads `floor_mode` from
   the strategy.

3. The arbiter is pure on beliefs: add a `strategy` belief (the record as
   a dict) in `beliefs.snapshot()` and make `arbiter.decide` read it
   instead of `wf.auto_prestige`, `wf.contracts_delve`, `wf.grainbow_fire`.
   Keep the `wf.*` beliefs for the dashboard.
4. Journal: each record carries `strategy` (the dict). `bot.log` gets
   `[STRATEGY] <name>: prestige <rule> (<source>)` at start and whenever
   the derived record changes.
5. `prestige_allowed()` switches to the phase-1 rule (2.2 item 2).
6. Prestige safety cases 8 and 9, and the fixture of 2.3.
7. `tests/test_strategy_adapter.py`: a parity grid. For every combination
   of `FLOOR_PRIORITY` (7 values), `auto_prestige` (on, off, missing),
   `contracts_delve`, `grainbow_fire`, `target_upgrade`,
   `CRAFT_BUY_UPGRADES`, the old functions (kept as private copies inside
   the test for this purpose) and the strategy fields give the same
   answers.

**Tests.** The whole Python suite (`python -B -m unittest discover -s
tests`) on triton or dysnomia, under `nice`, `OBELISK_NO_DEVICE=1`,
after checking `free -m` (CLAUDE.md "Hosts").

**Done when.** The suite passes with no existing test edited; `rg` finds
no call of the replaced functions outside `features/policy/` and the
adapter; journal records written by a mocked tick in a test carry
`strategy`.

**Deploy (coordinator).** Shadow comparison for one day: the journal's
`actuated` bomb should not change in character, and the `[STRATEGY]` line
must say `deep: prestige never`.

---

## 5. Phase 2: the strategy is the source (design stage 2)

**Goal.** Presets in code, per-preset overrides saved in
`user_settings.json`, a strategy selector on the dashboard; the policy
switches become views of strategy fields.

**Behaviour.** None intended. The owner switches one control (the
strategy) instead of several.

**Tasks.**

1. `config/strategies.py`: presets `prestige`, `pets` (extends prestige),
   `happybot` (extends pets), `deep`, `farm`, `leveling`, with the values
   of the design's "Today's modes as strategies" table and an owner
   rationale comment per preset. Every preset has a full `Prestige`
   record; only `prestige`, `pets` and `happybot` have a rule other than
   `never`. `challenge` is not built (design: reconstructed, "extends
   any"); deferred by the owner 2026-12-12, not built. Until phase 4 each preset also
   carries the transitional `floor_mode` (`deep`: `veinmorph`; `farm`:
   `stars`; `leveling`: `leveling`; prestige presets: as today's setting).
2. Storage: section `strategy` in `user_settings.json`:
   `{"active": "<preset>", "overrides": {"<preset>": {"<dotted.field>": value}}}`.
   Written atomically with the existing JSON store. Validation in the
   registry style (one declared schema; the dashboard form is generated
   from it).
3. Migration, run once at start when the `strategy` section is missing,
   from the old settings and `temp/workflow_auto.json` using the phase 1
   adapter mapping. Values that differ from the chosen preset's defaults
   (for example `PETS_PRESTIGE_LEVEL` 163) become overrides on that preset.
   Anything unreadable gives `deep` (prestige never) and a
   `[STRATEGY] migration: ...` warning. **The old keys are left in place
   and no longer read**, so reverting the phase restores the old
   behaviour. Phase 6 removes them.
4. `features/policy/strategy.current()` reads the store (active preset +
   overrides) instead of the old settings.
5. Policy switches (design section 5, "The strategy owns the policy
   switches"): `auto_prestige`, `contracts_delve`, `grainbow_fire`,
   `target_upgrade`, `contracts_buy`, `exp_gain_rush`. Their scheduling
   state comes from the strategy; their dashboard switch writes an
   override on the active preset; `temp/workflow_auto.json` keeps only
   the plain switches (event ores, bomb rotation, freebies and the rest).
   Coordinator decision 2026-12-11: the mirror stays for the six as well.
   Every change writes their derived on/off through the existing
   `_save_auto` into `temp/workflow_auto.json` (and the runtime entry), so a
   revert to the phase 1 code sees the same switches; scheduling never
   reads those entries. A short note in the PR and the changelog says so.
   The Auto-Prestige switch on a never preset sets
   `prestige.rule` to `level` with that preset's `at_level`; this is an
   owner action and is logged. Review follow-up 2 (2026-12-11) stores it
   as the internal marker `prestige.armed_by_owner`, because a raw
   `prestige.rule` other than `never` is not accepted from the file: every
   write goes through `strategy._commit()` under one lock, and a change
   that would take a preset from `never` to `level`/`xp` needs the owner's
   `confirm` (the API answers 409). That is a limit on *raw rule edits*
   only: a hand-edited file can still arm through the marker, and
   selecting `prestige`, `pets` or `happybot` as `active` prestiges at that
   preset's level (DEVELOPMENT_NOTES, "Strategy store"). Triggered runs (the rest of inv. 5.7): a
   trigger for a workflow that serves a strategy field runs only when the
   strategy enables it. Owner decisions 2026-12-12 on the two cases that
   run today with the switch off:
   - `floor_manager`: the buff watchers keep triggering it whatever the
     switch says; the strategy decides the response (which floor, whether
     to park, when to leave), not whether the trigger fires.
   - `grainbow_fire`: fires when the Grainbow auto-pause is detected, that
     is the drone-pause mode button (`drone_pause.MODES` golden / rainbow /
     grainbow, about (493,1073)) is set and a rainbow floor is paused.
     The rightmost drone pause button (`drone_pause.TOGGLES["right"]`,
     "all drones paused", about (681,1073)) never triggers anything: no
     workflow, watcher or strategy decision may read it as a trigger.
     Today's trigger (`star_catcher.grainbow_detect`, `star_stream`)
     already reads only the mode button.
   - The `challenge` preset is deferred.
6. Dashboard: a Strategy selector and a Run settings card generated from
   the active preset's fields, each with "changed from preset" and reset
   (design section 5). Phone first (owner preference). Changing strategy
   asks for confirmation when the new strategy prestiges and the old one
   did not ("This strategy prestiges at level N. Switch?"). Verify only in
   `tools/dashboard_preview.py` and `tools/dashboard_shots.mjs`.
7. Prestige safety cases 10 to 12 (13 to 16 added by review follow-up 2:
   a dashboard arming asks first, a raw `prestige.rule` in a file cannot
   arm, Reset all that would arm asks, a store removed after init stays
   never).

**Tests.** `test_prestige_safety`, `test_strategy_adapter` (now against
presets), new `test_strategy_store` (overrides survive preset switches,
reset, atomic write, validation), `test_registry`,
`test_settings_patch_api`, `test_floor_priority_api` (adapt only the
parts that move; list them), the `.cjs` dashboard tests touched.

**Done when.** Migration of the fixture gives `deep` with no override
that changes prestige; switching presets and back keeps overrides;
dashboard screenshots at phone size attached to the PR.

**Deploy (coordinator).** Back up `config/user_settings.json` and
`temp/workflow_auto.json` on saturn first. After the restart the
`[STRATEGY]` line must read `deep: prestige never` before anything else is
checked; if it does not, pause the bot ("Pause after current") and roll
back.

---

## 6. Phase 3: the bomb table (design stage 3)

Waits on data: journal records written after phase 1 that cover a prestige
run, a deep run, a contract jump, a star park, a 3x Experience buff and
target farming (`tools/arbiter_journal.py --ready`). **Never induce a
prestige to get the prestige-run coverage**; wait for the owner's next
prestige strategy, or the owner waives that coverage in writing.

### Phase 3a: table in shadow

**Behaviour.** None (shadow only).

1. `features/policy/facts.py`: the named facts of design 7 (`exp_buff`,
   `hunting`, `crit_floor`, active activity, stock level, chosen bomb).
   Pure functions of beliefs and strategy.
2. Stock levels (design section 4): `unknown`, `empty`, `available`,
   `excess`, with `stocks.start`, `stocks.excess`, `stocks.band` read from
   today's `BOMB_EXCESS` and `BOMB_EXCESS_RANGE` (split comes in phase 6).
   Hysteresis memory lives in the run state with the bomb that is firing
   as its start (guard 4), not in module globals.
3. `features/policy/autofire.py`: eligibility, the situation rows 1 to 6,
   the value rows from `strategy.bombs.order` / `park`, and `off`
   (design 7.1). Each row returns `(bomb, reason)`.
4. `features/policy/guards.py`: guards 1 to 4 and 6 of design 7.8 for the
   bomb (5 is for drones, phase 4).
5. Presets gain `bombs.order`, `bombs.park`, `bombs.exp` per the design's
   table, including owner decisions a and b (they are the table's rows,
   applied only at the cutover).
6. `arbiter.decide` computes the table's answer and journals it as
   `table` next to `actuated`; nothing actuates from it.
7. `tools/strategy_replay.py`: reads journal records (only those with a
   `strategy` field), recomputes the table, prints every record where
   `table != actuated`, grouped by reason pair, with counts and one
   example timestamp each.
8. Tests: one table test per row and per guard; a test per owner decision
   a, b, c, g, h that pins the decided result.

### Phase 3b: difference review (coordinator and owner)

The coordinator runs the replay on a copy of saturn's journal (copied
read-only to a dev host) and writes each difference group into the PR:
expected (owner decision a or b, design 7.1), a bug in the table, or a
legacy behaviour nobody decided. The owner agrees the list. Fixes go into
phase 3a's branch before 3c starts.

**Status 2026-12-12.** Done on the 3a branch: `docs/archive/ARCH_PHASE3B_DIFFERENCES.md`
(the 2026-12-11 21:44 to 2026-12-12 09:09 journal, 955 replayed checks, the
table matches the actuated bomb on 954). Three table bugs found and fixed
(excess resource bombs above the destruct floor; the 3x buff cancelled by
guard 1 on a guessed floor; the transmute hold missing on a farm row), four
replay-tool fixes for the pre-3a journal shape. One owner question is open
(C1, the contract-hold bomb choice) and six coverage gaps stay INCOMPLETE
(prestige row, hunting row, non-empty park orders, the off row, guards 2/3/6,
the hold claim); they wait for real data, and a prestige is never induced.

### Phase 3c: cutover

**Behaviour.** The agreed differences only, including decisions a and b.

1. `manage_autofire` keeps its first part (read the panel) and last part
   (switch and confirm), and actuates `decision.bomb`. `ARBITER_AUTOFIRE`
   goes. **Amended 2026-12-12 (missing data):** the legacy chain and the
   post-arbiter overrides (inv. 1.2 rows 12 to 19) are not deleted yet;
   they run as a pure reverse shadow (`features/policy/legacy_autofire.py`,
   journaled `legacy_bomb` next to `actuated`) until one prestige run's
   journal has been compared, then a follow-up deletes them.
   (switch and confirm), and actuates `decision.bomb`. Delete the legacy
   chain, the post-arbiter overrides (inv. 1.2 rows 12 to 19) and
   `ARBITER_AUTOFIRE` (setting, registry row, validation, dashboard).
   (switch and confirm), and actuates `decision.bomb`. Delete the
   post-arbiter overrides (inv. 1.2 rows 12 to 19) and `ARBITER_AUTOFIRE`
   (setting, registry row, validation, dashboard). The legacy chain is kept
   as a pure reverse shadow and deleted only after one prestige run's
   journal (coordinator 2026-12-12; see Status below).
1a. `Decision.hand` (added 2026-12-12): the background hand-fire input
   beside the slot, `{"bomb", "style": "hold" | "press"}` or none. The
   transmute-hold worker fires only what the decision names, only on a
   fresh decision (90 s) and a fresh frame showing the decision's slot bomb
   on auto, the hand bomb selected and slow mode.
2. One caller of the slot: `floor_manager`, `contracts_delve` and the
   `exp_autofire` step stop setting it; they ask for a tick. The
   `prestige` workflow's Transmuter step becomes an input ("prestige
   forcing Transmuter") that row 1 reads, until phase 5 makes `prestige`
   an activity.
3. One `[DECIDE]` log line per changed decision (design section 8 format).
4. Delete the tests that only test deleted code, listing each in the PR;
   keep or port every test that pins an owner rule.

**Deploy (coordinator).** Watch the journal and `[DECIDE]` lines for one
deep-run hour and one star park before calling it done. Rollback is a
revert of 3c alone.

**Status 2026-12-12.** Built on `arch/p3c-bomb-cutover` (PR open against
`arch/p3a-bomb-table-shadow`, base merged at `f9a7240`). The table actuates
and the legacy chain is **not** deleted: the coordinator rejected the first
cutover and asked for a pure reverse shadow until one prestige run's journal
shows the two agreeing. `features/policy/legacy_autofire.py` holds the chain
as a pure function (frozen `Obs` + `decide()`, no taps, no logging, no
state), `manage_autofire` journals its answer as `legacy_bomb` /
`legacy_because` beside the actuated bomb, and the observation trace stays
the "what was actuated" column. Deleting it is INCOMPLETE and waits for that
journal. The 3b open decisions a, b and the ownership of the hand are live;
3b group C1 is decided (owner 2026-12-12): during a contract hold the table
switches to the most valuable resource bomb in excess (the legacy deep pick),
built as the table's own rule (`autofire._contract_row`, owner rule i), so
the reverse shadow agrees with the table on the five 3b journal checks. The
owner's follow-up - an excess Veinmorpher should pre-empt contracts from
taking the hold at all - is the phase 4a activity order, not 3c.
Item 2 is already the fork's shape: `_step_exp_autofire` is the one caller
and the prestige's Transmuter arrives as `force` (row 1). Item 3: `[DECIDE]`.
Item 4: the legacy-only tests are deleted and listed in the PR and in
`docs/DEVELOPMENT_NOTES.md`. Three defects found while porting them, all
fixed with tests: the belief cfg did not carry
`TRANSMUTE_HOLD`/`TRANSMUTE_HOLD_FORCE` (the adopted hold would have
stopped firing after the cutover); the farm row had used the star-park
eligibility for a vein target (owner rule 2026-12-07: the Veinmorpher fires
from its charge buffer on any floor, outside the star preference); and the
forced hold required the top activity to be `hold`, so a contract claim
(#7 above #8, the live configuration) made `TRANSMUTE_HOLD_FORCE=hold_floor`
inert (`_forced_hold` now mirrors the legacy `transmute_force_here`, with
owner decision c still winning). The decision also carries `hand`
(`{"bomb", "style"}`) so `features/transmute_hold.py` fires what the
decision names instead of re-deciding the bomb. Prestige-dependent
behaviour stays INCOMPLETE (missing data): no prestige is induced.

---

## 7. Phase 4: activities, floor, Chain, drones (design stage 4)

### Phase 4a: activities in shadow

**Behaviour.** None.

1. `features/policy/activities.py`: the nine activities of design
   section 6 in their fixed order, each a pure function
   `(beliefs, params) -> Claim | None`. `prestige` claims only while the
   prestige workflow runs (read from state; this phase does not start
   it). `vein_spend` and the `delve` gate on the Veinmorpher (owner c, i)
   are built here. Owner note 2026-12-12 (C1 follow-up): a Veinmorpher in
   excess is supposed to pre-empt contracts from taking the hold at all,
   i.e. `vein_spend` must claim the tick before `delve`; today owner
   decision c only changes the bomb inside the hold.
2. Claim memory with expiry (contract hold seconds, stock hysteresis) in
   the run state, updated once per tick.
3. Presets gain `activities` (design table); the transitional
   `floor_mode` maps to activities as in design section 5 ("The floor
   modes ... dissolve") and is then removed from presets. The migration
   of phase 2 is extended: a saved `floor_mode` override becomes the
   matching `activities` override.
4. The journal records the winning claim next to today's floor owner
   (`arbiter.legacy_owner`); the replay tool reports differences.

### Phase 4b: floor cutover

**Behaviour.** Owner decisions d (`contracts_buy` jumps only through
`delve`) and i (`vein_spend`), and the differences agreed from 4a.

1. `features/actuators/floor.py`: one reconciler for the claim (move,
   hold, floor Auto on). The star step, the Deep Delve jump, the target
   move and the floor Auto guard become calls from it.
2. Remove `star_floor_active`, `_parked_final`, `_buff_parked`,
   `floor_hold_until`, `target_floor` as decision inputs,
   `floor_auto._blocked`, the conditions `floor_free` and `delve_active`,
   and the `hold_floor_s` side effect in `click_template` (inv. 5.6, 5.12).
   Keep any that the dashboard shows as read-only views of the claim.
3. `contracts_buy` no longer moves the miner (d).
4. **Amended 2026-12-12 (missing data):** the legacy floor owner keeps
   running as a reverse shadow (`legacy_floor_owner` in the journal); the
   prestige-only decision inputs (prestige claim, climb floor before a
   prestige, Transmuter forcing) are not deleted until one prestige run is
   compared. The actuator refuses moves on a guessed floor, taps nothing
   during the owner's pause, and binds the
   Deep Delve hold token to the run its claim queued. 4b is not deployed
   before the coordinator has reviewed 4a's live shadow journal.

### Phase 4c: Chain and drone tables

**Behaviour.** Owner decision f (Chain running by default, always on
crit floors) and the drone rows (pause below `DRONE_PAUSE_BELOW_FLOOR`
unless Grainbow is on or the Transmuter is on auto-fire, running before
any tap that leaves the mine, the inert inverted-hold exception slot).
Decision j's suit rows are built but **suit actuation is off by default**
(`SUIT_ACTUATE`, 2026-12-12: the swapper reads only the first row of the
Suits grid, where Elixir is not); the owner's new suit protocol replaces j
in phase 4d. The Cherry toggle is a constant (always paused).

1. `features/policy/chain.py` and `features/policy/drones.py` (design 7.3,
   7.4) with strategy rows as data; guard 2 for Chain, guard 5 for the
   fixed toggles.
2. Suit actuator with a minimum time between changes (a setting under
   Tuning, default 120 s; the owner may change it).
3. `CHAIN_RUN_FLOOR`, `chain_kept_running`, `GRAINBOW_CHAIN_SUIT`,
   `GRAINBOW_CHAIN_SUIT_RESTORE` become strategy rows (migrated as
   overrides).
4. Mine holds read one decision field, `mine_holds` (design 7.5).

**Tests.** Per phase: one test per activity and per row, the parity and
replay checks for 4a, the existing `test_floor_auto`, `test_veinmorph`,
`test_drone_pause`, `test_drone_suits`, `test_mine_holds`,
`test_targets`, `test_star_catcher` and `test_prestige_safety`.

---

**Added after the plan was written (coordinator, 2026-12-11).** `DEEP_HOLD_FLOOR` (commit `6115084`, owner: 65) holds one floor in runs without prestige; `floors.manage_star_floor` reads it with `not prestige_runs()`. In phase 4 it becomes a field of the never-prestige presets (deep: hold floor 65) and the hold an activity claiming the miner, next to the veinmorph star follow and the buff star park, which phase 1 leaves to the transitional `floor_mode`.

## 8. Phase 5: prestige and buying read the strategy (design stage 5)

**Behaviour.** None intended.

1. `features/policy/prestige.py`: `decide(beliefs, strategy) -> (due |
   wait | never, why)` in the design's order (7.6). It reuses
   `run_tracker` and `prestige_hold`; it does not copy them.
2. **Shadow first.** The `prestige_check` step keeps deciding; it also
   calls `decide` and logs `[PRESTIGE] shadow: <result> (<why>); check:
   <result>`. The coordinator compares both over at least one complete
   prestige run (when the owner runs a prestige strategy) and one never
   run. Only then, in a second PR: the step returns `decide`'s answer, the
   `prestige` activity claims while the sequence runs, and
   `prestige_allowed()` delegates to the strategy rule in
   `policy/prestige.py`.
3. The `prestige_level` watcher only asks for an earlier check (design
   7.6); it never queues the `prestige` workflow directly.
4. `features/policy/buy.py`: `upgrades_action(beliefs, strategy)` replaces
   the five tests in `craft_and_buy` and the floor-mode test in
   `econ.buy_all_spent` (design 7.7). The gem policy is written in
   `docs/DEVELOPMENT_NOTES.md` (what is automated, what never is; lootbug
   bank not blocked, owner e).
5. Prestige safety cases 17 and 18.

**Status (2026-12-30).** The prestige half of this phase is closed without
5b (owner decision 4 of [SIMPLIFY_PLAN.md](../SIMPLIFY_PLAN.md), built as its
S2): `features/policy/prestige.py`, the `[PRESTIGE] shadow` log line and the
journal stage `prestige` are deleted, the `prestige_check` step stays the one
decision and `prestige_allowed()` keeps reading the strategy rule. The 5a
status below is history.

**Status (2026-12-13).** 5a built in `arch/p5-prestige-buy`: the prestige
table runs in shadow (`[PRESTIGE] shadow: ...`, journal stage `prestige`),
the buy table actuates the four `craft_and_buy` condition kinds with the
legacy expression as a reverse shadow (journal stage `buy`, `legacy_buy`),
and `econ.buy_all_spent` delegates. 5b is **INCOMPLETE**: the step still
returns the live check's answer, `prestige_allowed()` still reads the
strategy rule, and the coordinator has no journal comparison yet because
the owner has not run a prestige strategy (never induce one). Case 17 is
the `prestige_level` watcher path, case 18 the never-preset grid. The
shadow journals and logs on a change of answer (shadow result, `why_kind`,
live result) plus one heartbeat record per 30 min, logs a disagreement on
every check while it lasts, and never captures a screen for the hold rules
(`capture=False`: a fresh star stream frame, else the reasons the live check
just used in the same step via `prestige_hold.last_reasons`, else an unknown
hold), so the shadow cannot postpone a prestige on a fact it cannot see and
records no false disagreement when the live check held on the XP bar or a
buff.

**Tests.** `test_prestige_safety`, `test_prestige_hold`, `test_econ`,
`test_lootbug`, `test_targets`, `test_workflow_engine`.

---

**Added after the plan was written (coordinator, 2026-12-12).** Live buying rules the phase 5 buy table must keep: upgrade buying is skipped while a target collects its resources, including while it has yielded its floor to a star buff or an excess Veinmorpher (`c6b654e`, `878cf90`); the pickaxe-only Buy in Craft + Buy taps only while the Buy button is lit, at most 20 taps (`d266701`, step type `tap_while_lit`). Live floor rules phase 4 mirrors: a star buff outranks target farming in every floor mode (`2d21469`); a yielded target stays armed and keeps holding the prestige (`878cf90`, `8779d1b`); a Veinmorpher in excess pre-empts Deep Delve in `delve_stars`, `veinmorph` and `contracts` (`305fa2a`, owner 2026-12-12); drones run before any tap that leaves the mine and while the Transmuter is on auto-fire (`1a492fc`, `da87107`), except on a floor whose hold band is `inverted`, where the hand-fired Plenty clears and drones stay paused (docs/archive/INVERTED_HOLD.md section 6; the drone row takes the floor hold mode as an input). The Cherry toggle is always paused, a constant, never a setting (owner 2026-12-12).

---

## 9. Phase 6: settings tiers (design stage 6)

**Behaviour.** None.

1. `game/` package: zones, `zone_of`, `world_of`, `crit_floor`, bombs,
   contract rows; the bare constants (`WORLD1_LAST`, `MIN_SIGN_FLOOR`,
   `EXP_GAIN_FIRST_FLOOR`, 19 / 42 / 43 / 49 / 55) point to it.
2. Account section: `veins_unlocked_to` replaces `STAR_MAX_FLOOR`.
3. Tuning: `stocks.excess` (with optional per-bomb values), `stocks.start`
   and `stocks.band` replace `BOMB_EXCESS` and `BOMB_EXCESS_RANGE`;
   `BOMB_DESTRUCT_FLOOR` and `MINE_HOLDS_*` under their components; the
   "floors" section split by owner.
4. One floor belief (`floor.exact`, `floor.estimate`, `floor.deepest`).
5. Migration of every moved key, with a backup of the old file. The old keys
   leave the settings model and the in-memory load but stay in the file for
   one release, so the previous commit can start on the migrated file
   (immediate rollback). Tests on a copy of the fixture and on an empty file.

**Built (branch `arch/p6-settings-tiers`, [`#17`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/17), not merged).** Every
registered section now carries a `tier` (`Account`, `Strategy`, `Tuning`,
`System`) and the dashboard groups the page by it. The new sections are
`account`, `stocks`, `mine_holds`, `transmute_hold`, `stars`, `prestige`,
`contracts`, `operation`; `bombs`, `tuning`, `star_stream`, `buff_zone` and
`resource_panel` stay. `config/settings.py` keeps the old attribute names
for one release (`STAR_MAX_FLOOR`, `BOMB_EXCESS`, `BOMB_EXCESS_START`,
`BOMB_EXCESS_RANGE`, `BOMB_EXCESS_OVERRIDES`), so every reader is unchanged.
The in-memory loader migration is in `config/user_overrides.
normalize_user_settings`; the one-time file rewrite with a timestamped
backup is `config/settings_migration.migrate_file`, called by
`strategy.ensure_store` *after* the strategy store has read the retired
values. The rewrite adds the new names and keeps the old keys in the file
for one release (the loader drops them in memory), so the previous commit
starts on the migrated file and reads the same values. `features/beliefs.floor_beliefs` publishes one floor belief with
`exact`, `estimate` and `deepest`.

**Migration table (old JSON -> new JSON; values unchanged).**

| Old | New |
|---|---|
| `floors.AUTO_RESUME_PAUSE_MIN` | `operation.AUTO_RESUME_PAUSE_MIN` |
| `floors.HAPPYBOT_EXP_FLOOR` | `prestige.HAPPYBOT_EXP_FLOOR` |
| `floors.HAPPYBOT_EXP_EXCESS_FLOOR` | `prestige.HAPPYBOT_EXP_EXCESS_FLOOR` |
| `floors.PRESTIGE_HOLD_MAX_MIN` | `prestige.PRESTIGE_HOLD_MAX_MIN` |
| `floors.PRESTIGE_HOLD_XP_FRACTION` | `prestige.PRESTIGE_HOLD_XP_FRACTION` |
| `floors.EXP_BUFF_AUTOFIRE` | `prestige.EXP_BUFF_AUTOFIRE` |
| `floors.EXP_GAIN_TARGET` | `prestige.EXP_GAIN_TARGET` |
| `floors.CONTRACT_FLOOR_FOLLOW` | `contracts.CONTRACT_FLOOR_FOLLOW` |
| `floors.FLOOR_PANEL_READ` | `operation.FLOOR_PANEL_READ` |
| `floors.STAR_CHASE_FROM_FLOOR` | `stars.STAR_CHASE_FROM_FLOOR` |
| `floors.STAR_MAX_FLOOR` | `account.veins_unlocked_to` |
| `floors.VEINMORPH_MIN_FLOOR` | `stars.VEINMORPH_MIN_FLOOR` |
| `floors.STAR_EXP_MIN_FLOOR` | `stars.STAR_EXP_MIN_FLOOR` |
| `floors.SUIT_SWITCH` | `tuning.SUIT_SWITCH` |
| `floors.DEEP_RESOURCE_BOMBS` | `bombs.DEEP_RESOURCE_BOMBS` |
| `floors.EXP_MIN_FLOOR` | `bombs.EXP_MIN_FLOOR` |
| `floors.STAR_PREFER_ZONE` | `stars.STAR_PREFER_ZONE` |
| `floors.STAR_SIGN` | `stars.STAR_SIGN` |
| `floors.MINE_HOLDS` | `mine_holds.MINE_HOLDS` |
| `floors.DEEP_HOLD_FLOOR` | `mine_holds.DEEP_HOLD_FLOOR` |
| `floors.MINE_HOLDS_MIN_FLOOR` | `mine_holds.MINE_HOLDS_MIN_FLOOR` |
| `floors.MINE_HOLDS_MS` | `mine_holds.MINE_HOLDS_MS` |
| `floors.MINE_HOLDS_BOMB_MIN` | `mine_holds.MINE_HOLDS_BOMB_MIN` |
| `floors.TRANSMUTE_HOLD` | `transmute_hold.TRANSMUTE_HOLD` |
| `floors.TRANSMUTE_HOLD_BANDS` | `transmute_hold.TRANSMUTE_HOLD_BANDS` |
| `floors.TRANSMUTE_HOLD_HAND_BOMB` | `transmute_hold.TRANSMUTE_HOLD_HAND_BOMB` |
| `floors.TRANSMUTE_HOLD_HAND_TIMING` | `transmute_hold.TRANSMUTE_HOLD_HAND_TIMING` |
| `floors.TRANSMUTE_HOLD_HAND_EVERY_MS` | `transmute_hold.TRANSMUTE_HOLD_HAND_EVERY_MS` |
| `floors.TRANSMUTE_HOLD_HAND_PRESS_MS` | `transmute_hold.TRANSMUTE_HOLD_HAND_PRESS_MS` |
| `floors.TRANSMUTE_HOLD_PHASE_OFFSET_MS` | `transmute_hold.TRANSMUTE_HOLD_PHASE_OFFSET_MS` |
| `floors.TRANSMUTE_HOLD_PHASE_LATENCY_MS` | `transmute_hold.TRANSMUTE_HOLD_PHASE_LATENCY_MS` |
| `floors.TRANSMUTE_HOLD_PHASE_PERIOD_MS` | `transmute_hold.TRANSMUTE_HOLD_PHASE_PERIOD_MS` |
| `floors.OVERLAY_GUARD` | `tuning.OVERLAY_GUARD` |
| `floors.TRANSMUTE_HOLD_FORCE` | `transmute_hold.TRANSMUTE_HOLD_FORCE` |
| `floors.TRANSMUTE_HOLD_MIN_FLOOR` | `transmute_hold.TRANSMUTE_HOLD_MIN_FLOOR` |
| `floors.TRANSMUTE_HOLD_MAX_S` | `transmute_hold.TRANSMUTE_HOLD_MAX_S` |
| `floors.TRANSMUTE_HOLD_TAP_EVERY_MS` | `transmute_hold.TRANSMUTE_HOLD_TAP_EVERY_MS` |
| `floors.TRANSMUTE_HOLD_CYCLE_MS` | `transmute_hold.TRANSMUTE_HOLD_CYCLE_MS` |
| `floors.TRANSMUTE_HOLD_MINE_MS` | `transmute_hold.TRANSMUTE_HOLD_MINE_MS` |
| `bombs.BOMB_EXCESS` | `stocks.excess` |
| `bombs.BOMB_EXCESS_RANGE` | `stocks.band` |

Retired (no longer registered or applied; the store reads them once, then
the loader drops them in memory): `floors.FLOOR_PRIORITY`,
`PETS_PRESTIGE_LEVEL`, `HAPPYBOT_PRESTIGE_LEVEL`, `PRESTIGE_TARGET_LEVEL`,
`PRESTIGE_MAX_LEVEL`, `CRAFT_BUY_UPGRADES`, `BUY_ALL_PASSES`,
`SELL_SURPLUS`, `CONTRACT_PLAN`, `PRESTIGE_TRANSMUTER`,
`GRAINBOW_CHAIN_SUIT`, `GRAINBOW_CHAIN_SUIT_RESTORE`, `CHAIN_RUN_FLOOR`,
`DRONE_PAUSE_BELOW_FLOOR`, and `tuning.SUIT_SWAP_MIN_INTERVAL_S`.
`bombs.BOMB_EXCESS_RANGE` also becomes `stocks.start` when that key is
absent, because the old model started a bomb at the band; a fresh file
takes the 100 default. A present new key wins over its old name. A second
start is a no-op (no backup, no rewrite).

The file rewrite keeps the moved and retired keys in place for one release.
The previous commit therefore starts on the migrated file without a crash and
reads every old value; this was checked on a copy of the live settings (67 of
67 registered values equal, strategy equal). The new loader drops the old keys
in memory and reads only the new sections. A save from the new WebUI writes the
new names only, so a rollback after a settings change still restores the
timestamped backup.

**Checks.** `tests/test_settings_migration` (realistic fixture, empty and
odd documents, idempotence, backup bytes, cold-start equality over every
moved key, retired keys seeding the store from the raw document),
`tests/test_stocks_settings`, `test_registry`, `test_config_safety`,
`test_strategy_store`, `test_settings_patch_api`, `test_floor_priority_api`
the policy/arbiter/floor and drone suites, `test_game`, `test_autoplay`,
`test_workflow_engine`, `test_star_parity`, `test_targets` and
`test_veinmorph` (950 tests OK, 1 skipped); dashboard
`test_dashboard_editors.cjs` (tier order, legacy sections as System; 76
JavaScript tests) and a 390x844 screenshot through
`tools/dashboard_preview.py`.

**Deploy note (coordinator / automator; not run by the phase 6 branch).**
After the PR merges into `saturn-autoplay` (now `main`), on saturn:

```sh
cd ~/repos/Idle-Obelisk-Miner-Bot
git status --short                        # must be clean
cp -p config/user_settings.json config/user_settings.json.pre-phase6
git fetch fork
git merge --ff-only fork/main               # fork/saturn-autoplay before 2026-12-13
obelisk-bot restart
```

After the first restart, confirm exactly one
`config/user_settings.json.phase6-<stamp>.bak` exists. Restart a second time
and confirm no additional backup appears. Check the restart log for
`[STRATEGY] settings migration: moved and retired keys rewritten (backup: ...)`
and the usual `[STRATEGY] deep: ...` line, and confirm the dashboard Settings
page still shows the same values (the migration is value-preserving). The dry
run recorded under "Checks" used a private live-copy and reported only counts
and key names, no values.

Rollback: stop the bot, restore the timestamped backup over
`config/user_settings.json`, check out the previous release and start. Starting
the previous commit directly on the migrated file was verified (67 of 67
registered values and the strategy equal); restore the timestamped backup after
any settings save from the new WebUI, because a save writes only the new names.

---

## 10. What the owner sees, and when

| Phase | Owner-visible change |
|---|---|
| 0 | Prestige is refused (and logged) while Auto-Prestige is off, whatever asks for it: the level watcher, a trigger or "Run now". Setting and switch changes appear in `bot.log` |
| 1 | `[STRATEGY]` line in the log; nothing else |
| 2 | Strategy selector and generated Run settings card; the six policy switches become strategy controls; a confirmation when switching to a strategy that prestiges |
| 3c | Auto-fire follows one table: decisions a and b go live; `[DECIDE]` lines; `ARBITER_AUTOFIRE` gone |
| 4b | `vein_spend` moves the miner to spend a Veinmorpher in excess (i); `contracts_buy` stops jumping floors (d); after a resume floor actions wait for the panel read, and five failed reads log one warning (#15) |
| 4c | Chain runs by default (f), including crit floors 43-44 and 49-52; drones paused below floor 55 unless Grainbow or the Transmuter is on auto, and running before leaving the mine; suit swapping stays off, and `drones.switching` now stops every suit change while the owner has suits suspended (no fuel) |
| 4d | Suit protocol built but shadow only (`SUIT_PROTOCOL_ACTUATE` off): Chain Bomber while Plenty is in use, otherwise Veinseeker, Elixir kept (section 11) |
| Preset `platinize` | A new strategy for platinization resource collection, off until the owner selects it (section 11) |
| Inverted hold | `TRANSMUTE_HOLD_BANDS` and the `inverted` mode, off by default; phase timing from the auto-fire timer bar (section 11) |
| Live follow-ups | `STAR_SIGN` chases one zodiac sign (Scorpio first); Floor Auto waits for the first floor claim after a start (max 180 s); the post-resume floor warning (#15) |
| 5 | None intended; prestige reasons read from the strategy |
| 6 | Settings regrouped on the dashboard |

**Question for the owner before phase 0 merges.** 1. Should "Run now" on
the Prestige workflow be refused while Auto-Prestige is off? The plan
says yes: it closes the last path to an accidental prestige, and a manual
prestige then means switching Auto-Prestige (from phase 2: the strategy)
first.

---

## 11. Additions since the plan was accepted (2026-12-12, live records to 2026-12-13)

Owner requests and decisions after 2026-12-11, in the order they arrived.
Each names where it is built. The live-rule note at the end of section 8
lists the live commits phases 4 and 5 must keep.

### 11.1 Owner decisions that change the phases

| Decision | Effect | Where |
|---|---|---|
| No prestige until the owner's upgrade tasks are done (Triple Contract Chance, the zone unlocks) | Prestige-run data stays missing: every part that needs it ships marked INCOMPLETE and finishes after the owner's first prestige run (3b prestige rows, deleting the reverse shadows of 3c and 4b, phase 5). Never induce a prestige. | all |
| `floor_manager` keeps triggering from the buff watchers; the strategy guides the response | Triggered-run gating keeps this exception | phase 2 item 5 |
| `grainbow_fire` fires only on the Grainbow auto-pause (drone-pause mode button); the rightmost drone pause toggle never triggers anything, the bot may set and reset it | Drone table, triggers | 4c |
| `challenge` preset deferred | Not built | phase 2 |
| 3b C1: during a contract hold, switch to the most valuable excess resource bomb | Table rule | 3c |
| 3b B1-B3 confirmed (excess resource bomb above the destruct floor; 3x buff Exp on a guessed floor; the hold on a farm pick) | Table rules | 3a |
| A Veinmorpher in excess pre-empts Deep Delve in every floor mode | Activity order; live `305fa2a`, `5772cee` | 4a |
| A star buff outranks target farming in every mode; a yielded target stays armed and holds the prestige | Activity order; live `2d21469`, `878cf90`, `8779d1b` | 4a/4b |
| 4a C1: contract holds (45 s) are not cut; a contract jump is not granted the next hold while a target, star park or Veinmorpher spend waits for the floor | Delve claim; live `ac3c24c` (`floors.floor_waiter`) | 4a/4b |
| `EXP_MIN_FLOOR` 60: no Exp Bomb below it, guessed floors included; the prestige's forced bomb exempt | Guard 7; live `68ce27a`, `2988c5c` | 3c |
| Transmute hold only from `TRANSMUTE_HOLD_MIN_FLOOR` (60), swap and hold together | Table; live `da87107` | 3c |
| Drones: paused below `DRONE_PAUSE_BELOW_FLOOR` (55) unless Grainbow is on or the Transmuter is on auto; running before any tap that leaves the mine | Drone rows; live `5aebca6`, `1a492fc`, `da87107` | 4c |
| Cherry toggle always paused, never a setting | Constant | 4c |
| Item bag: Use only at a confirmed 1x (plain "Use", no 10x/100x), at most 2 switch taps | Live `75bc54a`, `1a492fc` | live only |
| Upgrade buying skipped while a target collects; pickaxe Buy only while lit | Buy table | phase 5 |
| `STAR_PREFER_ZONE` choices `valley+stone` and `stone`; `auto` falls back to the deepest star floor; `STAR_MAX_FLOOR` 66 after the Jungle unlock | Activities read the live picker | 4a |
| Suits suspended while the owner has no fuel (2026-12-13) | `drones.switching` off stops every interim and protocol suit change; flip `SUIT_PROTOCOL_ACTUATE` only after suits resume | 4d; live `a8fd24e` |
| `STAR_SIGN` chases one zodiac sign (owner: Scorpio) | The floor panel's sign glyphs are read; no floor-mode change | live `d928bbd`, `b0bf0f5` |

### 11.2 Phase 4d: the drone suit protocol

Design: `docs/DRONE_SUIT_PROTOCOL.md` (PR #9, Opus, base
`arch/p4c-chain-drones`). Owner protocol to start: while Plenty is in use
(on auto-fire, the long hold, the inverted hold's hand fire or the farm
pulse) wear the Chain Bomber skin, otherwise the vein skin (Veinseeker),
and keep the Elixir in the other slot. Configured like the bomb order: each
preset names a protocol, an ordered list of condition -> suit rows plus a
kept suit; fixed rows first (owner pause, Grainbow hunting, guessed floor,
golden clear). It supersedes decision j (`plenty_midas` stays as a
rollback protocol). The swapper reads the whole Suits grid and the "Drone
Slots Available" header, never taps the Elixir, waits for an answer to
hold 75 s on top of the 120 s minimum, backs off after failures and never
swaps during the owner's pause. Built by DeepSeek after the owner answers
the design's questions (section 6 of the design), shadow first behind
`SUIT_PROTOCOL_ACTUATE`.

Built (2026-12-12) with these amendments, written up in the design's
section 8: the header digits and the pane names are not read (the padlock /
"Capped!" accounting answers the same question); the guessed-floor guard is
in the table (`facts.live` keeps a guessed floor's number with
`floor_exact` False); `plenty_in_use` is the slot read plus the farm pulse
until the inverted hold brings the hand-fire fact; the workflow step settles
in place (immediate flow, the interim's queued `floor_manager` run is gone);
there is no put-back row after a golden clear; and `drones.chain_clear` is
only the urgency switch.

### 11.3 Preset `platinize`

Owner: a variant activity for platinization resource collection, used after
contract hunting finishes. Never prestiges. Permanent star tracking; Stone
zone priority with the lowest Stone floor preferred (more time on floor 2,
less on 5: far more of those resources are needed); no Exp below
`EXP_MIN_FLOOR` (guard 7) and the Exp-buff park off; bomb order Veinmorpher,
then the resource bombs; compatible with the transmute hold bands and the
inverted hold without fixing a mode. Built on `arch/preset-platinize`
(from 4b); not switched on until the owner chooses it.

### 11.4 Inverted transmute hold, floor bands and tick recorder

Design: `docs/archive/INVERTED_HOLD.md`. The Transmuter (its damage turned off by
the owner's game setting) stays on auto-fire and Plenty is pressed by hand
on a fresh-frame slow-mode check; with drones paused the hand Plenty is the
only clear, so the press interval is the clear pace. One setting picks the
mode per floor: `TRANSMUTE_HOLD_BANDS` (e.g. `60:long,1:inverted`),
`TRANSMUTE_HOLD` stays the master switch, `TRANSMUTE_HOLD_MIN_FLOOR`
migrates into the bands. Veinmorpher hand fire: not for now (owner, revisit
after testing). The worker acts on `Decision.hand`
(`{plenty, press}`), built on `arch/p3c-bomb-cutover`.

Measurement: `tools/tick_recorder.py` (branch `feat/tick-recorder`) reads
the resource panel about 5 times a second and classifies each tick (both
applied, Transmuter missed, Plenty missed). Owner test protocol: W1 floors,
craft everything first, a floor with few bars, timing measured as the total
time between fires, about 1.0 to 1.25 s, looking for double application
with few misses and whether a bad beat can pre-empt the auto-fire for long.
Fast tests may pre-empt the bot (owner); each run has an exact floor gate at
setup and before every press, an explicit move to the test floor, a pause
check before every press, no self-resume after a failed setup, and a
restart freeze agreed with the automator.

### 11.5 Process notes

- Every live change that adds or renames a floor mode, a preset-like switch
  or a `FLOOR_PRIORITY` choice is messaged to the coordinator, so the
  phase branches mirror it.
- Manual taps (any agent) go out only after a fresh screenshot confirms the
  expected screen; an unexpected menu aborts the step.
- Restarts check for another session's active pause first.

### 11.6 Live follow-ups (2026-12-13)

After the phases merged, the automator landed these directly on
`saturn-autoplay`:

- `1364c36`, `0a29c50`: suit-grid reads.
- `0d58b78`, `dbcab11`: Exp-floor fallback.
- `4604169`: settings salvage.
- `6899b13`: minimum press.
- `1a8b564`: a resume marks the floor stale and has `floor_confirm` read the
  panel at once.
- `a8fd24e`: `drones.switching` stops every suit change; the owner has no
  fuel and suits are suspended.
- `d928bbd`, `b0bf0f5`: `STAR_SIGN` chases one zodiac sign (Scorpio first);
  the panel's sign glyphs are read and labelled.
- `d56af7b`: after a start, Floor Auto waits for the first floor claim (max
  180 s) before switching Auto on (cold-start climb).

- `1a519ee`: `DEEP_HOLD_FLOOR` decides on its own switch in "stars" mode
  (the first hold trial climbed off floor 2).
- `856e234`: the `vein_spend` claim follows its switch (the bomb decision
  still named it while the switch was off).
- `b99f55a`: resume transition for the inverted hold (owner).
- `eedf3a9`: `ActionLock.set_release_hook`; on an inverted-hold floor a lock
  release queues one urgent floor check that re-pauses the drones at once
  (the leave-mine resume had cost about half the hand-pressing time).
- `c95b576` (deployed 10:54:17): fixed phase model, fixed latency and the
  `TRANSMUTE_HOLD_PHASE_PERIOD_MS` tick length in place of the rolling fit.
- `edec96e` (deployed 11:11:57): yellow (capped) digit variants for the bomb
  count font; a capped Transmuter read as None had kept the inverted hold off.
- `SUIT_PROTOCOL_ACTUATE` switched on ~07:50. Nothing changes in game while
  `drones.switching` is off (owner: no fuel); when it is turned back on, the
  protocol runs instead of the interim pairs.
- [`#18`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/18)
  `2af1ec5` (deployed 11:39:14 with phase 6): star detector blob hue from a
  table over blob pixels only, 12.7 -> 2 ms per frame, parity test.
- `fix/audit-bugs` (PR pending, base `c9d9d02`): the independent architecture
  audit's B1, B2, B3, B4, B5, B7 and B8, one commit each with a test that
  fails on `c9d9d02`. B1 removes the Exp-floor tail after the guards (on an
  unknown floor the table's own rule stands); B2 leaves one suit decision per
  step; B3 remembers a claim only when it was applied; B4 makes guard 7 hold
  before the transmute-hold and buff rows; B5 gives `facts.live` the
  `build` definition of Plenty in use (slot plus farm pulse); B7 makes
  `floor_auto._blocked` a pure read with one restore from `check_once`; B8
  puts the delve hold on `Claim.hold_s` and the prestige test on
  `facts.is_prestige`. B6 (dead reverse shadows, legacy star code) is the
  separate cleanup PR. Details in `docs/CHANGELOG.md`.
- `fix/audit-bugs` review follow-ups (Opus review of `5201801`, ITERATE):
  N1 `arbiter.shadow_check` no longer writes the claim memory (the third
  writer of B3); N2 the restart restore runs at the top of the star step, so
  a fresh process still holds the saved target before its first claim (B7
  had moved the restore behind the 180 s boot wait); N3 guard 7's substitute
  is the owner's rule again (Veinmorpher, else the resource bomb, else off)
  and only its position moved, before the transmute hold rows, with a parity
  test over every preset; N4 the PR body states the B3/B4/cold-start
  changes exactly. Also the B8 `f`-rebinding nit and the D11 docstrings.

**Live trials (2026-12-13, floor 2, held by the hold claim, 10 min each,
settings restored and checked against the backup after each):**

- Hold modes: normal long hold (Plenty on auto, Transmuter held) 1.43
  clears/s; inverted hold on the mark (Transmuter on auto, Veinmorpher by
  hand) 0.97 clears/s with about 3.2e8 copper bars/min (the normal hold made
  none) and about half the raw ore. Not like for like (Veinmorpher by hand);
  the long hold held only 91 of 600 s and the inverted run lost about half its
  pressing time to the drone re-pause (fixed in `eedf3a9`).
- Phase timing (part b, hand Plenty, `OBELISK_PHASE_TRACE`): clock-timed
  presses 1.20 clears/s, landings median +59 ms against a +60 ms target, 83%
  inside the 0-133 ms window; press-on-mark 1.03 clears/s, median +289 ms;
  both 100% marked; the resume transition fired on every interruption. Trace
  on triton `~/obelisk-video/2026-12-13/phase-live/`.

**Open:** the landing-observation logging defect (frames ~0.4 s apart never
see a clear, so the per-press bracket fields stay empty; logging only) and an
offset sweep (+30/+60/+90/+120 ms) to choose the default, both with
3f9bee80; a like-for-like inverted hold with Plenty after `eedf3a9`; a second
restart with no new phase 6 backup (with PR #19); suit actuation waits for
the owner to turn `drones.switching` back on; phase 5b and every other
prestige-dependent item stays INCOMPLETE until the owner's first prestige run.

### 11.7 Lessons from the cutovers

A cutover needs a fresh-process (cold-start) test and a transition review:
what the old state file, a running workflow and a restart each see. #8 merged
without a sign read after a restart and was rolled back 17 minutes later; the
automator's live window caught that gap and the later Floor Auto cold-start
gap (`d56af7b`). #14 passed the cold-start check.

### 11.8 Audit cleanup (2026-12-13/14)

The 2026-12-13 architecture audit (triton
`~/scratch/obelisk-arch-audit-20261213.md`) found dead code and reverse
shadows that can never agree. One behaviour-neutral PR (branch
`chore/audit-cleanup`, no merge or deploy by its author) deletes them.

- **B6, the reverse shadows that cannot agree.** The 4c Chain and drone
  mirrors (`floors.drones_wanted`, `chain_wanted`, the `legacy_right` shadow)
  read a retired setting (`DRONE_PAUSE_BELOW_FLOOR`) or predate owner decision
  f, so they journaled a difference on every check. Deleted with the matching
  arbiter fields and `compare` branches; the tables are the only answer.
  One exception keeps its pre-cutover answer: when a decision table raises,
  `floors._table_fallback` still returns the Chain run-floor rule
  (`chain.run_floor`, 0 = the destruct floor) and the rainbow pause mode, so a
  malformed strategy or belief cannot freeze the Chain or the pause mode
  (`test_arbiter_cutover.test_a_table_error_keeps_the_chain_run_floor_and_pause_off`).
  `chain.always_running` wins first, exact or guessed floor, as at base; the
  test walks the same 16 rows (run_floor {0, 55} x always_running x floor
  {40, 70} x exact/guessed) plus the three Grainbow ones.
  The deleted Grainbow intent's 120 s deadline survives as
  `arbiter.GRAINBOW_HOLD_S`, applied to the pause-mode override.
- **D5, the old star step.** `floors.manage_star_floor` and its helpers
  (`_star_buff_park`, `_hold_floor`, `_move_to_deepest_sign`, `_off_park`,
  `deep_run`, `pets_mode`, `happybot_mode`, `chain_kept_running`,
  `_resource_rest`) had no production caller since 4b. Deleted with the tests
  that only drove them; the owner rules they pinned stay in
  `test_policy_activities` (park from floor 19, the buff park, the star cap
  and pick, the mode parity) and `test_star_parity` (cold start, sign refresh,
  resume after an external move).
- **D6, the arbiter's legacy floor-owner model.** `intents_from`,
  `priority()`, `PRIORITY`, `CONTRACT_HOLD_BEATS_STAR`, `GUARD_SUSPENDERS`,
  `STAR_BLOCKERS`, `compare_star`, `STAR_HELD`,
  `Decision.floor_owner/desired_floor/floor_guard/star_move`, and
  `legacy_owner`/`_CLAIM_OWNER`. The journal keeps `claim`/`claims`/
  `claim_error` and the tables' own answers; the "why" panel shows the claim
  instead of a floor owner. `tools/strategy_replay.py` keeps a private
  `_owner_from_guard` for old journals, and `tools/arbiter_journal.py` reads
  the new `claims` list as well as the old `intents`.
- **D11, module docstrings and the status table.** `activities.py`,
  `facts.py`, `actuators/floor.py` and `arbiter.py` describe the actuated
  tables; the status table carries the real merge dates for phases 5 and 6.

**The split rule for a reverse shadow** (it governs every remaining one):

- A shadow that only tests a post-prestige behaviour (judging it needs a
  prestige run's journal) stays, but as a small pure function beside the
  table, journaled next to the answer, never as a second live decision path:
  today `features/policy/legacy_autofire.py` (`legacy_bomb`,
  `legacy_because`), `buy.legacy_buy` and the prestige shadow.
- A shadow whose difference is knowable without a prestige run (a retired
  setting, an owner decision that already changed the rule) is dead weight:
  review its journal, then delete it in the same way as this PR, with the
  tests that only drove it.
- Backstop: review the kept prestige shadows on **2027-01-15**. If no
  prestige run has happened by then, delete what still cannot be judged, or
  record why it has to wait.

**Dated phase 6b (audit D9):** once the phase 6 release is accepted (the
owner has run it for one release cycle and wants no rollback), drop the MOVED
and RETIRED keys that `config/user_settings.json` still carries. Back up the
file first, keep the migration's read path, and do not combine it with a
behaviour change.

### 11.9 The audit's seams (2026-12-13, PR #22)

The 2026-12-13 audit of the merged phases found that per-decision review tests
missed the seams between decisions: two Exp-floor rules (B1), two writers of
the suit settle (B2), a claim written before it was applied (B3), a guard
applied after the rows it should precede (B4), two fact builders that had
drifted (B5), a predicate with a side effect (B7) and a constant written three
times (B8). Each was reachable only where two owners met, so a phase test that
checked one decision inside its own module could not see it. When a phase adds
a second writer or a second copy of a rule, the parity test between them belongs
in the same PR.

---

## Implementation status

Current after phases 5 and 6 (2026-12-13, local time, saturn). Every phase is live; only 5b and the prestige-dependent items wait for the owner's first prestige run. The earlier
detailed status table is kept below in a collapsed block.

| Phase | PR / branch | Merged | Deployed | Notes |
|---|---|---|---|---|
| 0 | [`#1`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/1) `arch/p0-prestige-safety` | 2026-12-11 `5150385` | 2026-12-11 ~21:33 | Prestige safety, journal fields, setting logs; cases 1-7. |
| 1 | [`#2`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/2) `arch/p1-strategy-adapter` | 2026-12-11 `04215d6` | 2026-12-11 ~22:56 | Strategy adapter and `[STRATEGY]` line; parity grid, cases 8-9. |
| 2 | [`#3`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/3) `arch/p2-strategy-source` | 2026-12-13 00:34 `d0c4e5c` | live | Strategy store and migration; Home card; policy switches as views. |
| 3a | [`#4`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/4) `arch/p3a-bomb-table-shadow` | 2026-12-13 01:17 `20da259` | live (shadow) | Bomb table shadow; no actuation. |
| 3b | #4/#7 review | - | - | Differences in `docs/archive/ARCH_PHASE3B_DIFFERENCES.md`; C1 decided in 3c; prestige-gated coverage INCOMPLETE. |
| 3c | [`#7`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/7) `arch/p3c-bomb-cutover` | 2026-12-13 02:24 `ae7291e` | live | Bomb table actuates; legacy chain reverse shadow; `[DECIDE]`, guard 7. |
| 4a | [`#5`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/5) `arch/p4a-activities-shadow` | 2026-12-13 03:34 `eea501c` | live (shadow) | Activity claims journal only; 790/1190 replay agree; prestige paths unchanged. |
| 4b | [`#8`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/8) `arch/p4b-floor-cutover`, then [`#14`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/14) `arch/p4b-floor-cutover-v2` | #8 05:22 `8497580`, rolled back 05:39 `dc63c2a`; #14 06:57 `e522162` | #14 2026-12-13 06:57; #8 rolled back | Floor cutover; cold-start star read fixed in #14; #10 landed here; resume hold and #15 warning. |
| 4c | [`#6`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/6) `arch/p4c-chain-drones` | 2026-12-13 04:19 `8e8e904` | live | Chain/drone tables; Chain on crit floors 43-44/49-52 (f); suit actuation off. |
| 4d | [`#9`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/9) design, [`#13`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/13) build | 2026-12-13 04:50 `de3c2d9` | live; actuation on, suits suspended | `SUIT_PROTOCOL_ACTUATE` on since ~07:50; idle while `drones.switching` is off (owner: no fuel); #9 closed, doc in #13. |
| 5 | [`#16`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/16) `arch/p5-prestige-buy` | 2026-12-13 09:58 `0e47967` | 2026-12-13 09:59:02 | 5a: prestige table shadow (`[PRESTIGE] shadow` on change plus a 30 min heartbeat, journal `prestige`, never captures, reuses the live check's hold reasons), buy table actuates with the legacy reverse shadow (journal `buy`, `legacy_buy`); first live `craft_and_buy` 10:37 agreed (buy_all, no difference). **5b INCOMPLETE**: needs one prestige run's journal (owner-gated; never induce a prestige). |
| platinize | [`#10`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/10) `arch/preset-platinize` | 2026-12-12 into 4b; landed via #8/#14 | live, off until selected | Lowest Stone floor, no Exp, never prestiges. |
| inverted hold | [`#11`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/11), [`#12`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/12) | #11 05:42 `72eebfc`; #12 06:17 `f959597` | live, off by default | Bands and phase timing; live trials 2026-12-13 (section 11.6): phase timing 1.20 vs 1.03 clears/s; fixes `1a519ee`, `856e234`, `eedf3a9`, `c95b576`, `edec96e`. |
| floor warning | [`#15`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/15) `fix/floor-recheck-warning` | 2026-12-13 07:13 `d390353` | live | One-shot after 5 failed post-resume reads; no timeout. |
| star detector | [`#18`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/18) `perf/blob-list-lut` | 2026-12-13 11:30 `2af1ec5` | 2026-12-13 11:39:14 | Blob hue from a table, 12.7 -> 2 ms per frame; parity test. |
| 6 | [`#17`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/17) `arch/p6-settings-tiers` | 2026-12-13 11:15 `017049d` | 2026-12-13 11:39:14 | Settings tiers (Account, Strategy, Tuning, System), `game/`, one floor belief, migration of 41 moved and 15 retired keys with one `phase6` backup; live attribute diff: only the 15 retired gone and `BOMB_EXCESS_START`/`BOMB_EXCESS_OVERRIDES` added, strategy identical. Old keys stay in the file for one release (rollback). |
| audit cleanup | [`#23`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/23) `chore/audit-cleanup` | - | - | Open, not merged, not deployed alone. Behaviour-neutral: deletes the B6 reverse shadows, the D5 old star step, the D6 legacy floor owner and the D11 stale docstrings (section 11.8). No live path changes; the kept prestige shadows are unchanged, with a 2027-01-15 review. |

<details>
<summary>Earlier detailed status table (superseded)</summary>

| Phase | Branch / PR | Merged | Deployed | Notes |
|---|---|---|---|---|
| 0 | [`#1`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/1) `arch/p0-prestige-safety` | 2026-12-11, `5150385` | 2026-12-11 ~21:33 (automator; journal fields confirmed, no prestige attempted yet) | Tasks 1-8 and safety cases 1-7. |
| 1 | [`#2`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/2) `arch/p1-strategy-adapter` | 2026-12-11, `04215d6` | 2026-12-11 ~22:56 (`[STRATEGY] deep: prestige never`, journal `strategy` confirmed; one-day shadow comparison running) | `features/policy/strategy.py` adapter, one-line delegates in `floors.py`, call sites replaced, arbiter `strategy` belief, journal `strategy` field, `[STRATEGY]` line, phase 1 gate rule, parity grid and safety cases 8-9; review follow-up fails closed on invalid prestige levels and unknown rule strings and keeps `CONTRACT_PLAN` exact. Full suite 1280 tests, all pass on triton after merging fork base `28f578c`; CI `tests` passed on 3.10, 3.13 and 3.14 at `c838d3a` (later commits are docs-only). |
| 2 | [`#3`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/3) `arch/p2-strategy-source` | | | `config/strategies.py` presets and schema, the `strategy` store section (merged under `document_lock`), the one-time migration (old keys kept), `current()` reads the store, the six policy switches as views with a `workflow_auto.json` rollback mirror, the Home Strategy card, retired settings hidden from the form, safety cases 10-12 and `test_strategy_store`; fixture migration parity with the phase 1 record. Full suite 1310 tests, all pass on triton; CI `tests` passed on 3.10, 3.13 and 3.14 at `8eed20c` (two runs hit the known `test_secret_key` concurrent-starts flake, on 3.10 once and 3.13 once; both reruns passed; later commits are docs-only). Review follow-ups 2-4 (same branch): one `_commit()` choke point; the store cannot arm through a raw non-never `prestige.rule` (the `prestige.armed_by_owner` marker can, and a hand-edited file can therefore arm, as the docs now say); fail-closed load for malformed overrides and an unknown preset; the conservative no-store fallback shown on the card with a note and a switch mirror that does not write `temp/workflow_auto.json`; the confirmation bound to the candidate the owner saw (`expect`); a mirror failure no longer reports the committed change as failed; `prestige.mode_level` keeps a generic target out of the pets/Happy-Bot watcher; the card keeps a focused control and discards stale GETs. |
| 3a | [`#4`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/4) `arch/p3a-bomb-table-shadow` | | | Phase 3a, shadow only. `features/policy/facts.py` (named facts, stock levels with hysteresis from the firing bomb), `autofire.py` (eligibility, rows 1-6, value rows, `off`, the adopted `TRANSMUTE_HOLD=long` input), `guards.py` (guards 1-4 and 6); preset internal data `bombs.order`/`bombs.park`/`bombs.exp` (`config.strategies.bomb_data`, not stored fields, no dashboard editor before phase 6); `arbiter.decide` journals `table`/`table_because` next to `actuated`; `_journal_state` records `TRANSMUTE_HOLD`/`TRANSMUTE_HOLD_FORCE`; `tools/strategy_replay.py` recomputes and groups differences and skips trial records; `tools/arbiter_journal.py --ready` explains the deep-run, buff and contract-hold reasons. Tests `test_policy_facts`, `test_policy_autofire` (one per row, guard and owner decision a/b/c/g/h), `test_policy_journal`, `test_strategy_replay`; existing tests unchanged; full suite 1457 tests OK on triton. Nothing actuates from the table. |
| 3c | [`#7`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/7) `arch/p3c-bomb-cutover` | | | Reviewed (PASS at `649706b`); legacy chain in reverse shadow, `Decision.hand`, guard 7. |
| 4a | [`#5`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/5) `arch/p4a-activities-shadow` | | | Reviewed (PASS at `40da386`); replay 790 of 1190 agree, groups in `docs/archive/ARCH_PHASE4A_DIFFERENCES.md`. |
| 4b | [`#8`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/8) `arch/p4b-floor-cutover` | | | Reviewed (PASS at `2de6c9a`); contract-hold precedence (4a C1) in progress; deploy only after 4a's live shadow review. |
| 4c | [`#6`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/6) `arch/p4c-chain-drones` | | | Phase 4c, cutover with a reverse shadow. Pure tables `features/policy/chain.py`, `drones.py`, `mine_holds.py`; strategy rows `chain.run_floor`/`chain.default`/`chain.always_running`/`drones.suit`/`drones.plenty_suit`/`drones.chain_clear`/`drones.chain_restore`/`drones.pause_below_floor` and store version 3 (the five old keys migrate as per-preset overrides, retired and hidden until phase 6); `features/arbiter.py` journals `chain_table`/`drone_table`/`suit_table`/`right_table`/`toggles`/`mine_holds` next to `legacy_chain`/`legacy_drone`/`legacy_suit`/`legacy_right` (the floor check alone publishes `state.mine_holds_allowed` and `state.mine_holds_floor`); `floors.manage_autofire` and `floors.grainbow_mark` actuate the answers through `drone_suits.ensure`/`unequip` with `SUIT_SWAP_MIN_INTERVAL_S` (Tuning, default 120 s, live), urgent for the golden clear. Owner decisions f and j, plus the 2026-12-12 right-toggle row. Tests `test_policy_chain_drones` (one per row and guard, the actuator interval) plus updates to `test_arbiter`, `test_arbiter_cutover`, `test_autoplay`, `test_drone_pause`, `test_drone_suits`, `test_mine_holds`, `test_replay`, `test_strategy_store`, `test_transmute_hold`; review follow-up 1 (`3399885`) fixed M1-M5 and F1-F8 with one test each (guarded table calls with a `last_trace` error, v2 seed filter and migration bounds, vein-target Plenty exclusion, floor-check-only mine-hold permission plus a floor guard, remembered-suit fallback and failed-swap memory, Cherry as a constant); full suite 1527 tests OK on triton, node 74/74. A later merge (`8fd4f9c`) brings the automator's leave-mine hook and makes the right toggle's top row run the drones while a workflow leaves the mine (the hook asks the table with `away=True`). The right toggle also runs while the Transmuter is on auto (`facts.applied`), above the setting/Grainbow/floor rows, with the planned inverted-hold row above it (`facts.hold_mode` from `floors.transmute_hold_mode`, inert today); `floors._UNSET` is copy-safe for the test harness. The merged full suite is 1564 tests OK after the delta review's suit-facts fix (`d3c5c84`). Safety follow-up (2026-12-12, suit-protocol review): suit actuation is off by default behind the live Tuning setting `SUIT_ACTUATE` - the table runs in shadow (`suit_table`/`suit_actuate`), nothing opens the Drones menu (the golden clear included), and a failed swap starts `SUIT_SWAP_MIN_INTERVAL_S`; phase 4d builds the full protocol from PR #9. Live Chain/right-toggle actuation and prestige-run rows are unverified (suit actuation stays off). |
| 4d | [`#9`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/9) `arch/drone-suit-protocol` (design), `arch/p4d-suit-protocol` (build, PR against `arch/p4c-chain-drones`) | | | Built, shadow by default. `config/strategies.py`: protocols `stars_gold` (Plenty -> Chain Bomber + Midas, Veinmorpher -> Void + Elixir; owner 2026-12-12 ~22:15, live `a4052c1`) and `off`, `SUIT_PROTOCOLS`/`suit_rows()`, the field `drones.protocol` replacing `drones.suit`/`drones.plenty_suit`/`drones.chain_restore`, store version 4 (`map_retired_suit_rows` maps them on the read with a warning); `features/policy/drones.suit()` returns the pair, its urgency and the row, with guards pause, protocol off, guessed floor and the rainbow activity, and facts `veinmorph_in_use`/`transmuter_in_use` (`facts.live` keeps a guessed floor's number with `floor_exact` False); `features/drone_suits.settle()` replaces `ensure`/`unequip` (75 s hold, 120 s per attempt, back-off to 30 min, 30 min recheck, one slot at a time, put-back on a failed equip, locked tile skipped) and the whole-grid reader replaces the first-row one; the floor check, the golden clear (urgent) and the workflow's `_step_exp_autofire` (immediate flow once `settle` acts) call it; the arbiter journals `suit_table` (pair) / `suit_urgent` / `suit_because`; live Tuning `SUIT_PROTOCOL_ACTUATE` (default off) is the shadow switch (`SUIT_SWAP_MIN_INTERVAL_S`, the 4c `ensure()` interval, retired); the live interim pair switcher `SUIT_SWITCH` is restored from `79ae57f` and stays the only actuator while the switch is off, the two mutually exclusive with separate clocks (`manage_pair`/`queue_when_due` vs `settle`), the protocol's decision logged beside the interim's action; `blocked` beats `urgent` and a visit that raises is stamped as a failed attempt. Tests: `test_drone_suits` (grid + protocol actuator), `test_policy_chain_drones` (one per row, guard, hold, interval, back-off), updates to `test_autoplay`, `test_drone_pause`, `test_replay`, `test_arbiter_cutover`, `test_strategy_store` (v3 -> v4), `test_strategy_adapter`; full suite 1587 tests OK and node 74/74. Unverified live: no swap has run under this actuator (shadow only). |
| 2 | [`#3`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/3) `arch/p2-strategy-source` | | | `config/strategies.py` presets and schema, the `strategy` store section (merged under `document_lock`), the one-time migration (old keys kept), `current()` reads the store, the six policy switches as views with a `workflow_auto.json` rollback mirror, the Home Strategy card, retired settings hidden from the form, safety cases 10-12 and `test_strategy_store`; fixture migration parity with the phase 1 record. Full suite 1310 tests, all pass on triton; CI `tests` passed on 3.10, 3.13 and 3.14 at `8eed20c` (two runs hit the known `test_secret_key` concurrent-starts flake, on 3.10 once and 3.13 once; both reruns passed; later commits are docs-only). Review follow-ups 2-4 (same branch): one `_commit()` choke point; the store cannot arm through a raw non-never `prestige.rule` (the `prestige.armed_by_owner` marker can, and a hand-edited file can therefore arm, as the docs now say); fail-closed load for malformed overrides and an unknown preset; the conservative no-store fallback shown on the card with a note and a switch mirror that does not write `temp/workflow_auto.json`; the confirmation bound to the candidate the owner saw (`expect`); a mirror failure no longer reports the committed change as failed; `prestige.mode_level` keeps a generic target out of the pets/Happy-Bot watcher; the card keeps a focused control and discards stale GETs. Reviewed (PASS at `8aff5ec`, `delve_stars` added); merges after the phase 1 shadow verdict, then backup, migration dry run and deploy. Live base merged again at `dbcab11` (`10a7dfb`, 51 commits); dry run on the 00:09 saturn copies: no drops, active deep with `floor_mode` stars and prestige never, first `[STRATEGY]` record line `[STRATEGY] deep: prestige never (PRESTIGE_TARGET_LEVEL)`; the 2026-12-12 settings (`DEEP_RESOURCE_BOMBS`, `SUIT_SWITCH`, the pairs) stay plain settings until phases 3 and 4 (new fixture test). |
| 3a | [`#4`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/4) `arch/p3a-bomb-table-shadow` | | | Phase 3a, shadow only. `features/policy/facts.py` (named facts, stock levels with hysteresis from the firing bomb), `autofire.py` (eligibility, rows 1-6, value rows, `off`, the adopted `TRANSMUTE_HOLD=long` input), `guards.py` (guards 1-4 and 6); preset internal data `bombs.order`/`bombs.park`/`bombs.exp` (`config.strategies.bomb_data`, not stored fields, no dashboard editor before phase 6); `arbiter.decide` journals `table`/`table_because` next to `actuated`; `_journal_state` records `TRANSMUTE_HOLD`/`TRANSMUTE_HOLD_FORCE`; `tools/strategy_replay.py` recomputes and groups differences and skips trial records; `tools/arbiter_journal.py --ready` explains the deep-run, buff and contract-hold reasons. Tests `test_policy_facts`, `test_policy_autofire` (one per row, guard and owner decision a/b/c/g/h), `test_policy_journal`, `test_strategy_replay`; existing tests unchanged; full suite 1457 tests OK on triton. Nothing actuates from the table. Live base merged at `d0c4e5c` (52 commits, the phase 2 merge; conflicts only in this table and `docs/CHANGELOG.md`): `DEEP_RESOURCE_BOMBS` and the `EXP_MIN_FLOOR` fallback (`0d58b78`, live `dbcab11`) are mirrored into the table, shadow only - `facts.value_order` reranks the resource rows (`bp.deep_order`, a prestige order untouched) and drops Exp below the limit, guard 7 substitutes the Veinmorpher, else the resource bomb where live's `exp_floor_early_ok` allows it, else off, and `autofire._buff_row` skips the buff row below the limit as live now does; `test_policy_autofire` 71 with a parity check against live's `bp.exp_floor_block`; the 2026-12-12 journal replay reproduces 954 of 955 and its three groups. |
| 3b | same branch (`arch/p3a-bomb-table-shadow`) | | | Difference review on the 2026-12-12 journal: `docs/archive/ARCH_PHASE3B_DIFFERENCES.md`; three table bugs fixed (`_resource_eligible` excess rows above the destruct floor, guard 1 and the 3x buff row, the hold on a farm row) and four replay fixes for the pre-3a journal shape; owner question C1 open (contract-hold bomb choice); coverage gaps recorded as INCOMPLETE. Nothing actuates. Reviewed (PASS at `865e445`). |
| 3c | [`#7`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/7) `arch/p3c-bomb-cutover` (base `arch/p3a-bomb-table-shadow`) | | | Reviewed (PASS at `649706b`). The bomb table actuates; the legacy chain stays as a **reverse shadow** (`features/policy/legacy_autofire.py`, journaled as `legacy_bomb`/`legacy_because` every check), deleted only after one prestige run's journal (coordinator 2026-12-12). `manage_autofire` keeps its panel read, slot read and taps, asks `arbiter.decide` (table `judge`, guards last) and switches to `decision.bomb`; one `[DECIDE]` line per changed decision (strategy, activity, floor, bomb and reason). `ARBITER_AUTOFIRE` (setting, registry, validation) deleted as a switch, the module-level legacy helpers (`wanted_bomb`, `star_park_bomb`, `early_swap`, `econ_override`, `transmute_force_here`, `_arbiter_want`) deleted, their rules kept in the shadow module; the post-arbiter overrides are gone (the 3b C1 contract-hold choice is the table's own rule now, owner 2026-12-12); the floor/drone shadow stays for phase 4. `config_belief()` now carries `TRANSMUTE_HOLD`/`TRANSMUTE_HOLD_FORCE` (without them the adopted hold would have fired nothing); the farm row fires the Veinmorpher from its buffer again (owner rule 2026-12-07, it had used the star-park eligibility); and the forced hold no longer requires the top activity to be `hold`, so a contract claim no longer makes `TRANSMUTE_HOLD_FORCE=hold_floor` inert (legacy `transmute_force_here` semantics, decision c still wins). `Decision.hand` (`{"bomb", "style"}`) is journaled and `features/transmute_hold.py` fires what it names instead of re-deciding the bomb. Test moves listed in `docs/DEVELOPMENT_NOTES.md`; legacy-only tests deleted, owner rules stay in `test_policy_autofire`/`test_policy_facts`; `test_arbiter_cutover.CutoverTest` pins the cutover. Behaviour differences: decision a and b live, decision c keeps an excess Veinmorpher ahead of a forced hold. `fork/saturn-autoplay` merged again at `5bd9c50` (`770f33b`, `floors.floor_waiter` restored) and `DEEP_RESOURCE_BOMBS` mirrored on both sides (`f9c05e2`): the deep order's resource rank and the Exp exclusion below `EXP_MIN_FLOOR` are `bomb_policy.deep_order` + `facts.value_order` in the table, `Obs.deep_choice` in the shadow, guard 7's substitute is `bp.resource_fallback`; `test_arbiter_cutover.DeepResourceBombsCutoverTest` pins table == shadow for the three values. Not deployed. The phase 2 base `d0c4e5c` was then merged into phase 3a (`25c2d4f`) and 3a into 3c; the table's buff row now skips below `EXP_MIN_FLOOR` like live (`4c9ee98`), and the reverse shadow mirrors live's buff gate and `exp_floor_early_ok` fallback. Phase 3a was then merged into `saturn-autoplay` (`20da259`, also carrying live `1364c36`, the drone suit grid re-read) and merged into 3c again; PR #7 retargeted to `saturn-autoplay`. |
| 4a | [`#5`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/5) `arch/p4a-activities-shadow` | | | Phase 4a, shadow only. Rebased on live `ae7291e` (including `1364c36` and `0a29c50`): the phase 2 strategy and phase 3a/3c bomb table remain the only actuation path; the activity claim runs on the same beliefs and strategy and is journaled as `claim`/`claims`/`claim_error`, and `remember()` writes only `app_state.policy_claims`. No claim reaches a tap, workflow or floor action. Conflicts kept both sides: the arbiter retains the cutover bomb decision and adds the claim journal (the old `table` shadow field is gone), replay counts table/arbiter/legacy plus the claim comparison, and the tests keep both the row 6/latch cases and the star reverse shadow. Star park/follow still hold only on the exact remembered floor (`activities._on_park()`). Full suite 1682 tests file-by-file under the 3 GB cap, JS 74 pass. Prestige paths are unchanged. |
| 4b | [`#8`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/8) `arch/p4b-floor-cutover` (base 4a) | | | Phase 4b, floor cutover. `features/actuators/floor.py` (`plan`/`reconcile`; Auto on/off, move, hold, one Deep Delve queue per hold with a run-bound gate token; publishes `floor_claim`/`floor_claim_activity`/`floor_claim_hold`); `star_floor` is one claim + actuator call; targets request a floor and `targets.note_farmed` records the reached mark; `contracts_buy` no longer taps the contract floor button (d); `hold_floor_s` side effect removed, the hold is set after the Deep Delve run is queued; `floor_auto` reads the claim and checks trip/pause first. Legacy flags stay as claim-synced views; `floor_free`/`delve_active` stay registered for saved user workflows but read the claim (deviation from the plan wording). Review follow-up 1 (Muse/CodeRabbit): B1 queue/hold deadlock and one-shot token, B2 reverse-shadow owner map, B3 parked-floor MOVE, B4 guessed-floor/trip guards, M1 pause before publish, M2 target claim guard, M3 `compare_star` vocabulary, M4 guard order, F4 watch hit, F7 snapshot failure; F1/F3/F5/F6 are base-code findings (saturn `1a492fc`/`d266701`) for the automator. Review follow-up 2 (Muse): B1-cycle binds the delve gate token to the trigger entry/run (`queue_run(claim_token=...)`, `state.delve_claim_run`) with requeue when a live hold has no landed jump; M5 queues before touching floor Auto; B2-residual aligns `_CLAIM_OWNER` with the replay map. Merges saturn `01995ed`, `4604169` and `6899b13`; the star park/follow hold only while the exact read floor equals `parked_floor` (`activities._on_park()`), the actuator's off-park move is `test_floor_actuator.OffParkTest`, and the reverse shadow recognises both follower hold strings. Tests `test_floor_actuator` (25) plus `test_autoplay.QueueRunTest`, `test_targets`, `test_workflow_engine`, `test_veinmorph`, `test_econ`, `test_prestige_safety`; full suite 1644 tests OK (file-by-file), JS 74 pass. Review follow-up 3 pins the no-known-star-floor difference: `star_park` holds on the exact remembered park and returns to it otherwise, while `star_follow` holds on the exact park and releases to Auto otherwise. Rebased on live `39fd7b2` through PR #5's `a740e7f`; conflicts kept the cutover bomb decision and restored the platinize floor picker/preset Exp minimum, and the arbiter tests read `Decision.bomb`. Full suite and JS counts in the PR body. Parity fix: the claim path refreshes `floors._sign_floors` through `floors.refresh_sign_floors()` (one verified `_open_panel` visit, `SIGN_RECHECK_S`) before deciding again, and `star_park` carries `Claim.buff_park` so `_buff_only` modes keep a buff park while `stars`/`platinize` follow; the actuator uses it for the legacy view. Not deployable before the coordinator reviews 4a's shadow journal. Missing data: no prestige run, so the shifted prestige claim, climb-floor hold and forced Transmuter are INCOMPLETE; Deep Delve/contracts_buy changes are simulated only. |
| 4c | [`#6`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/6) `arch/p4c-chain-drones` | | | Reviewed (PASS at `6afaae2`); suit actuation being switched off by default. |
| 4d | [`#9`](https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public/pull/9) `arch/drone-suit-protocol` | | | Design only (section 11.2); waits for owner answers. |
| platinize | `arch/preset-platinize` | | | In progress (section 11.3). |
| inverted hold | `feat/tick-recorder`, then a branch from `arch/p3c-bomb-cutover` | | | Recorder pushed (`b9c484d`); live fast tests in progress (section 11.4). |

</details>
