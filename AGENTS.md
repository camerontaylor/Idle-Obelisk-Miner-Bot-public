# Working Instructions for Codex

These instructions apply to the entire project and our ongoing collaboration.

## Language Policy

- Use English throughout the project directory and all project content, including file and directory names, source code, comments, log messages, UI text, tests, documentation, and working instructions such as this file.
- Write and update project files in English unless the user explicitly requests an exception.
- Before completing a change, check added or edited project content for compliance with this language policy.

## Orientation and Documentation

- Before making changes, read the relevant sections of [docs/PROJECT_CONTEXT.md](docs/PROJECT_CONTEXT.md). They describe the architecture, feature scope, module dependencies, limitations, and verification guidance.
- Inspect affected source files and local configurations where needed. Compare documentation with the current code; identify discrepancies, assumptions, and unverified behavior.
- Additional documentation:
  - [README.md](README.md): setup and operation; known inconsistencies are recorded in the project context.
  - [docs/RELIABILITY.md](docs/RELIABILITY.md): action results, configuration validation, workflow reloads, and LAN access.
  - [docs/SCREENSHOTS.md](docs/SCREENSHOTS.md): screenshot pipeline and cache.
  - [docs/STATISTICS.md](docs/STATISTICS.md): statistics, uptime, and migration.
  - [docs/DEVELOPMENT_NOTES.md](docs/DEVELOPMENT_NOTES.md): game facts verified in game, game wiki references, the local early-game workflow setup, verification methods, and open items. Read it before game-facing work.
  - [docs/AUTOPLAY.md](docs/AUTOPLAY.md): the saturn deployment (Android Studio emulator), safe restarts, cloud-save recovery, the core-loop workflows, prestige timing and a map of the game screens.
  - [docs/WATCHERS_PROPOSAL.md](docs/WATCHERS_PROPOSAL.md): accepted design and build plan (owner 2026-12-22): one frame loop, one watch list, workers as workflows with `triggers`, one dashboard list, no Workflows master switch. Read it before touching a watcher, a worker thread or the trigger queue; its build plan table says what is built.
  - [docs/AGENT_JOBS.md](docs/AGENT_JOBS.md): agent jobs (owner 2026-12-25): an agent queues a short page visit with captures (`tools/agent_job.py look PAGE`, skill `skills/obelisk-agent-jobs/`) and it runs in the normal workflow queue and lock, instead of pausing the bot. Read it, and `config/screens.py`, before adding a page, a tap or a job step. PR 1 is built; its build plan says what is not.
  - [docs/CONTRACTS.md](docs/CONTRACTS.md): contract upgrade costs and values, the resource build for a long World 2 run (veins and bars first, respec at the end), and the proposed bot change (not built).
  - [docs/BUILD_TARGETS.md](docs/BUILD_TARGETS.md): the build targets: which upgrades the bot collects for and buys, in what order and to what level. Read it to change a target (`config/build_targets.json` or `/api/targets`; no code change, no restart).
  - [docs/UPGRADE_TARGETS.md](docs/UPGRADE_TARGETS.md): costs and calibration of the run-upgrade targets (Triple Contract Chance 0 -> 20, Rainbow Vein Chance) and how the Upgrades page is read.
  - [docs/OBELISK_PLAN.md](docs/OBELISK_PLAN.md): research plan from Obelisk 33 to 37 (unlocks, fight thresholds, ranked gem purchases, proposed bot changes; nothing built).
  - [docs/DRONE_SUIT_PROTOCOL.md](docs/DRONE_SUIT_PROTOCOL.md): the drone suit protocol (design, then phase 4d: Plenty -> Chain Bomber + Midas, Veinmorpher -> Void + Elixir, owner 2026-12-12 ~22:15; the whole-grid reader, the hold/interval/back-off, the strategy row `drones.protocol` and its store version 4; built shadow-behind `SUIT_PROTOCOL_ACTUATE`).
  - [docs/COMBO_ROWS_PLAN.md](docs/COMBO_ROWS_PLAN.md): plan (2026-12-27; PR 1, which removes Grainbow hunting and the farm pulse, is built and the rest is not) to replace the suit protocols and bomb priority rules with one editable row per situation (star, target ore, target veins, everything else), and to remove the other hold modes. Read it before changing a suit protocol, a bomb rule or a hold mode.
  - [docs/GRPC_MODE.md](docs/GRPC_MODE.md): opt-in emulator gRPC backend for screenshots and input (`SCREENSHOT_CAPTURE_METHOD=grpc`, `INPUT_METHOD=grpc`; measured 7 ms capture / 0.2 ms touch vs ~205 ms / ~216 ms over adb), adb stays default and fallback; built 2026-12-13 in `core/emu_grpc.py`, not enabled live, in-game checks open. Read its "Implementation" and "Verified Emulator Facts" (token and loopback, discovery file, gray and color parity, touch semantics) before changing it.
  - [docs/PULSE_CLICKS.md](docs/PULSE_CLICKS.md): manual mine presses after each phase-pulse auto landing (owner 2026-12-20; gRPC only, off by default in the repo; live with 4 clicks from floor 77; trial tool `tools/click_trial.py`; floor-84 trial results, then the fast-click and hold comparison).
  - [docs/TRANSMUTE_STATS.md](docs/TRANSMUTE_STATS.md): do the Transmuter pulses mark the rocks? The live setting `TRANSMUTE_STATS` (off by default) and `tools/transmute_stats.py run/report`, what each result means, and the first numbers. Use it before and after any change to the pulse timing or the clicks.
  - [docs/TRANSMUTE_REACT_PLAN.md](docs/TRANSMUTE_REACT_PLAN.md): plan (owner 2026-12-29, not built) for a frame-driven Transmuter pulse and clicks on the gRPC frame stream, and its tests (`tools/transmute_stats.py`, `tools/pulse_sim.py`). Read it before changing the pulse timing.
  - [docs/BUFF_ZONE_DETECTOR.md](docs/BUFF_ZONE_DETECTOR.md): design for a buff/star detector on the left HUD column (watchers on the star stream frames, Chaos Totem on the bomb-recharge buff; built 2026-12-10, recharge template still missing).
  - [docs/ARCH_PLAN.md](docs/ARCH_PLAN.md): the Archaeology plan (`config/arch_plan.json`): how the bot sets the stat split and buys upgrade rows from a plan an agent or the owner writes, the `arch_apply` workflow and its accrual tick, `/api/arch/plan`, `tools/arch_plan.py`, and why a wrong assumption costs at most one tap. Read it before changing anything that taps on the Archaeology screens.
  - [docs/ARCHAEOLOGY.md](docs/ARCHAEOLOGY.md): Archaeology research (wiki, not automated): Minos idol path, Strength vs Luck for early fragment farming, pausing banked seconds; "How to Re-run the Optimization" with `tools/arch_optimizer.py`.
  - [docs/NIGHT_2026-12-05.md](docs/NIGHT_2026-12-05.md): briefing of the 2026-12-04/05 overnight improvement session (what is live, decisions pending).
  - [docs/DECISION_INVENTORY.md](docs/DECISION_INVENTORY.md): every decision the bot makes (floor owner, auto-fire bomb rule order, prestige, buying, selling, drones, stars, pause), the mode-like switches and where code branches on them, workflows and the owner's toggle sets, owner intents with status, smells and candidate seams (2026-12-11, basis for the redesign).
  - [docs/ARCHITECTURE_PROPOSAL.md](docs/ARCHITECTURE_PROPOSAL.md): target shape built on the decision inventory, accepted by the owner 2026-12-11 with every behaviour question answered in its section 10 (not built): an explicit Strategy in place of FLOOR_PRIORITY and the workflow toggles read as modes, one Activity that owns the miner, one ordered table per decision with guards last, settings in five tiers, a staged migration, and the table "Where new things go". Read it before adding a mode, a mode check or an auto-fire override.
  - [docs/ARCHITECTURE_IMPLEMENTATION_PLAN.md](docs/ARCHITECTURE_IMPLEMENTATION_PLAN.md): the phased build of the accepted proposal (phases 0-6, one PR each, implemented by DeepSeek in jcode, reviewed and deployed by the coordinator), the prestige-safety rules every phase keeps (interlock, `OBELISK_NO_DEVICE`, missing means never, shadow before control) the implementation status, and section 11 with every owner request and decision added since 2026-12-12 (the drone suit protocol as phase 4d, the `platinize` preset, the inverted transmute hold with floor bands and the tick recorder). Read sections 1, 2 and 11 before any work on the redesign.
  - [docs/ARCHITECTURE_AUDIT_2026-12-13.md](docs/ARCHITECTURE_AUDIT_2026-12-13.md): independent (Opus) audit of the built redesign against the proposal and plan: bugs B1-B8, architectural issues A1-A9, negative deviations, inelegant code, which reverse shadows are dead weight, prestige safety, and a dated "Status after PR #22" section (N1-N4).
  - [docs/ARCHITECTURE_REMAINING_PLAN.md](docs/ARCHITECTURE_REMAINING_PLAN.md): draft plan for the remaining architecture work (phases R0-R13: finish the audit fixes, cleanup with shadow end conditions, one Decision and one fact builder, one activity, floor_mode dissolution, workflows and hooks stop deciding, floors.py split, old settings keys, prestige-gated work) and the owner decisions it needs. Read it before starting any of that work.
  - [docs/CHANGELOG.md](docs/CHANGELOG.md): dated change notes for the fork branch, including local configuration changes that git does not track.
- Keep relevant documentation current when behavior or architecture changes. This file contains working instructions; technical details belong in `docs/`.

## Approach and Change Scope

- Preserve existing features and saved user settings. Behavior changes must belong to the task and be explicitly identified.
- Before larger changes, prepare a concrete plan covering affected components, intended behavior, and checks. Agree fundamental architecture changes with the user.
- Keep changes small, understandable, and testable. Avoid unrelated restructuring, formatting, and additional dependencies.
- Check the working tree before making changes. Do not overwrite or discard existing changes or perform unrequested cleanup.

## Architecture Rules

- `main.py` and `tray_runner.py` are the entry points. `web/` provides Flask/Socket.IO and the dashboard; `bot_app.py` processes the command queue and controls background work.
- Use existing helpers in `core/` for ADB, image recognition, screenshots, clicks, and scrolling. Feature logic belongs in `features/`, central defaults in `config/`.
- Respect configuration order: `config/settings.py`, followed by local overrides from `config/user_settings.json` through `config/user_overrides.py`. Import the settings module instead of copying overridable individual values prematurely.
- New settings must also be configurable through the WebUI. Check defaults, validation, migration, persistence, and UI together. General settings require a process restart; workflow reloads apply only workflow definitions at execution boundaries. Exception: registry settings listed in `LIVE_KEYS` (`config/registry.py`) are applied by the dashboard at once. List a key there only when every use reads it from the settings module at call time (`getattr(s, KEY)` inside a function); `tests/test_settings_patch_api.py` checks this.
- Coordinate game actions through `state.ingame_action_lock`. Preserve documented exceptions and workflow locking and cancellation rules. Do not hold metadata locks during ADB calls or waits.
- A time-critical feature belongs in a watcher plus a workflow with a trigger. Any feature that takes the action lock for new work must first check `state.automation_paused` (dashboard "Pause after current") and postpone instead. Detect without the lock; queue new work through `workflows.queue_run` so the workflow engine serializes it.
- Preserve isolated screenshot slots, atomic publication, image validation, device binding, and age checks. A failed fresh capture must not silently fall back to an old image.
- ROIs use `(x1, y1, x2, y2)` in screen pixels. Check resolution, game language, and image templates together; automatic adaptation to arbitrary resolutions is not available.
- A successful ADB click does not confirm an in-game reward. Preserve error propagation and do not increment action counters after failed actions.
- Preserve configuration migrations, atomic JSON persistence, and existing LAN/origin checks. Do not publish local secrets or user-specific configurations.

## Verification and Completion

- Run appropriate regression tests from `tests/`. Commands for the existing Python and JavaScript tests:

  ```text
  tools/run_tests.sh tests.test_x   # on saturn (bot + emulator on the same Mac): low priority, OpenCV on <= 7 threads;
                                    # prefer named test files, no arguments = full suite; exports OBELISK_NO_DEVICE=1
  OBELISK_NO_DEVICE=1 uv run python -B -m unittest discover -s tests -v
  node --test tests/test_dashboard_connection.cjs tests/test_dashboard_editors.cjs tests/test_dashboard_gem_stats.cjs
  node --test tests/*.cjs   # all JavaScript tests, including dashboard status and notices
  ```

- Run Python through uv: `uv run python ...` (also `tools/run_tests.sh`). Dependencies are declared in `pyproject.toml` and pinned in `uv.lock`; `uv run` uses the checkout's own `.venv` and creates or syncs it from the lock, in a worktree too. Bare `python`/`python3` on saturn is a global mise Python without the project packages (`No module named 'cv2'`). After changing a dependency, update `pyproject.toml` and `requirements.txt` (Windows installers) together and run `uv lock`. The live bot runs `.venv/bin/python main.py` in `~/repos/Idle-Obelisk-Miner-Bot`, so a `uv run`/`uv sync` there applies lock changes to the running bot's environment: treat that as a deploy. saturn is both a development host and the live bot host: check `hostname` before using `ssh saturn` (on saturn it only loops back), and make changes in a worktree.

- Every Python test command sets `OBELISK_NO_DEVICE=1` (`tools/run_tests.sh` exports it): `core/adb_helper.adb()` then raises before a subprocess starts, so a test that reaches a real ADB call fails instead of tapping a device.

- Select checks according to the change scope. For documentation-only changes, content, link, and change review are sufficient. The Windows test configuration is in `.github/workflows/tests.yml`.
- Workflow edits in `config/user_workflows.json`: back up first, validate with `config.config_workflows.load_workflow_definitions()` and dry-run them through the workflow engine with mocked screens (method in `docs/DEVELOPMENT_NOTES.md`) before `reload_cfg`.
- Live checks while the bot runs: logs and read-only screenshots (`/api/screenshot`) only; never send own taps or swipes. To see a game screen, submit an agent job (`python3 tools/agent_job.py look PAGE --why "..."`, [docs/AGENT_JOBS.md](docs/AGENT_JOBS.md)): it navigates and captures inside the bot's own queue and action lock, so the bot keeps playing and nothing has to be paused. `pages` lists what is reachable and which readers already save the data. Pausing the bot is for what a job cannot do, not for looking.
- Dashboard changes: check them in `tools/dashboard_preview.py` (the web app with a replayed state, no bot, no ADB) and at phone size with `tools/dashboard_shots.mjs`; do not click controls on the live dashboard to test.
- Do not casually start the bot or perform real game actions for verification. Importing `bot_app.py` can already connect ADB; local startup defaults can enable game actions. Before functional tests, establish the target device, resolution, game language, and flows covered by the task.
- `TEST-ENVIRONMENT.bat` writes temporary files; `INSTALL-ENVIRONMENT.bat` installs packages; `tools/sync_workflows.py` modifies source code. Use these tools only when their effects belong to the task.
- At completion, report what changed, which checks actually ran, and any remaining limitations or open points. Simulated tests do not confirm behavior in the real game.

## Documentation Handoff for Future Sessions

After every completed task, before reporting back, keep the agent documentation current so the next session can continue without the conversation:

- [docs/CHANGELOG.md](docs/CHANGELOG.md): add a dated entry (problem, change, commit, how it was verified, what is still unverified). Record local `config/user_*.json` changes in its table, because git ignores them. With several sessions merging in one day every PR conflicts here, so the last step before `git add` is `grep -nE '^(<{7}|={7}|>{7}|\|{7})' docs/CHANGELOG.md` with zero hits (the older pattern anchored `^=======$`; a recursive merge with two merge bases writes nine-character markers for conflicts inside its virtual ancestor, and while `^<<<<<<<`, `^>>>>>>>` and `^|||||||` match those unanchored, `=========` is the one line that escapes. It reached a resolved CHANGELOG on 2026-12-27 and was caught only by the widened pattern), and a block sliced out of a conflicted copy has its marker lines stripped before it is inserted: slicing heading-to-heading swallows the `>>>>>>> <sha>` line that sits before the next heading, which is how four of them reached `main` on 2026-12-25 (automator, #158 and #160). A pure-insertion diff and a heading count both pass with a marker in place; only the grep catches it.
- [docs/DEVELOPMENT_NOTES.md](docs/DEVELOPMENT_NOTES.md): add game facts learned in game, pitfalls, the local workflow table, and open items; remove items that are resolved.
- Wiki and research: add every wiki page or external source used to the wiki table in the development notes, with what it was used for and the date read. Mark user observations and unverified inferences as such.
- Update [docs/PROJECT_CONTEXT.md](docs/PROJECT_CONTEXT.md), [README.md](README.md) and this file when behavior, settings, or working rules change.
- Commit with the code change and push to the owner's fork, remote `fork` (<https://github.com/camerontaylor/Idle-Obelisk-Miner-Bot-public>, public), branch `main` for significant changes (a PR into `main` with CI) or branch `runtime` for quick tweaks, unless the user names another. `origin` is the upstream fork <https://github.com/AidanP771/Idle-Obelisk-Miner-Bot-public> (read-only for this account). The live bot on saturn runs from `~/repos/Idle-Obelisk-Miner-Bot`, on branch `runtime` (tracking `fork/runtime`); deploy by fast-forwarding it and restarting the bot (`obelisk-bot restart`, see [docs/AUTOPLAY.md](docs/AUTOPLAY.md)).
- Two branches (owner 2026-12-16): `runtime` is what the live bot runs. Quick change requests that directly tweak the bot, especially settings changes, are committed to `runtime` (or applied through the settings API), deployed at once, and need no PR, merge or review first. Only more significant changes go through a PR into `main` with CI. After a significant PR merges into `main`, rebase `runtime` onto `main` (`git rebase fork/main`, then `git push --force-with-lease fork runtime`; commits already in `main` drop out) and deploy. A `runtime` commit that should last also goes into `main` with the next PR, or its own. Before pushing a commit that changes the bot (runtime code, workflow or config defaults, anything that needs a restart or changes what the bot does), message the automator session that runs the live bot, to coordinate restarts and bot activity; pushes that only touch `docs/`, `tools/` or `tests/` need no message. Never push local `config/*.json`, secrets, or user-specific data (LAN addresses, account names). Do not add co-author trailers to commits pushed to the fork.
- What `runtime` is for (owner 2026-12-27): "That kind of tweak is the entire reason we have a 'runtime' branch. It's intended for rapid non-complicated changes that don't require a large ritual. Like 120 vs 60." A workflow timer, a threshold, a floor band, a preset value: commit it to `runtime`, deploy, and PR it back to `main` afterwards. Do not open a PR, wait for CI, or ask for a review before deploying one of these. Reserve the PR ritual for changes that alter structure or could break something that tests would catch. Changing a workflow's `every_s` is the canonical example ([docs/RELIABILITY.md](docs/RELIABILITY.md), "Changing a workflow timer").
