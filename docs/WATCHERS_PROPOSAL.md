# Proposal: triggered workflows and watchers

Status: proposed 2026-12-03. Revised the same day after a review against the
code and the saturn logs, and again after an independent review (see "Review
history"). Built so far: the retry for feature-queued runs (`af335e8`), the
Stars worker, which went ahead as a worker (see "Decisions already taken"),
and stages 1 and 2 on branch `watchers-impl` (2026-12-03, tested offline, not
yet live; see "Staging"). Stage 3 is not built; its gate is not met.

**Experiment 2026-12-05 (branch `exp/watchers`, not deployed):** a code-only
watcher host, in the shape described in "Built shape (experiment)" below. It
hosts only the four checks that were already piggybacked on the Stars
worker. The configuration-driven stage 3 (a `watchers` section, a condition
whitelist and an editor) is still not built.

## Summary

Separate **detection** (a trigger) from **action** (a workflow), the way
Postgres separates `CREATE TRIGGER` from the trigger function, with the real
logic in plain functions that both can call.

1. Make "one workflow triggers another" reliable and available in the editor
   (`trigger_workflow` step). This is small, useful alone, and already gives
   the dispatcher pattern: one fast workflow detects, the others act.
2. Show check-first workflows on the dashboard as a schedule ("watching, last
   hit 12 min ago"), not as a countdown. This needs no new engine.
3. Only if the data from 1 and 2 calls for it: **watchers**, detection on its
   own thread without the action lock.

## Principle: what the action lock is for

`state.ingame_action_lock` protects **modal UI state**: whoever holds it owns
which menu is open and may navigate. That gives three classes of work:

| Class | Lock | Example |
|---|---|---|
| Read the screen | never | every probe, level detection |
| Tap something that cannot change the UI | never, but through the input gate (`core.tapper.passive_tap`) | a moving star on the mine |
| Open, close or use a menu | always | every workflow, Lootbug's purchase |

Watchers are the first class. Triggered workflows are the third. The second
class has exactly one member today (the Stars worker) and stays an explicit,
reviewed exception.

## Problem

Passive checks (look at the screen, act only when something is there) are
built in two inconsistent ways:

- **Feature workers** (`features/lootbug.py`, `floor_auto.py`, `founders.py`,
  `notices.py`, ...): one thread each, hand-written scheduling, settings, WebUI
  fields and a dashboard tile. Each handles the action lock differently:
  Lootbug and the Floor Auto guard detect without the lock and take it only to
  act (Lootbug waits for it, the guard gives up at once); Founders and Notices
  take the lock before they even look; level detection never takes it.
- **Check-first workflows** (ours: `auto_prestige`, `floor_manager` and
  `target_upgrade`, every 60 s, and formerly `catch_stars`, every 5 s;
  upstream's `rainbow_floor_bombs`, every 30 s, off by default). Their first
  step decides whether there is anything to do. The workflow model fits them
  badly:
  - the dashboard shows an implementation timer where the owner wants a
    schedule ("watching, last hit 12 min ago");
  - one scheduler thread runs every workflow serially
    (`features/workflows.py` `_scheduler_tick`), so a check waits behind
    whatever else is due;
  - each run holds the action lock for its entire duration (`_run_workflow`),
    also while it only looks.

### Measurements (saturn `bot.log*`, 2026-12-03 00:00 to 20:45, 20.7 h)

Top-level workflow runs, from the `starting` / `completed` log lines:

| Workflow | Runs | Median | Max | Share of time |
|---|---|---|---|---|
| `event_collect` | 365 | 22 s | 52 s | 11.4% |
| `craft_and_buy` | 472 | 10 s | 20 s | 6.7% |
| `contracts_buy` | 115 | 23 s | 46 s | 3.6% |
| `bomb_basic_rotation_all` | 51 | 47 s | 50 s | 3.2% |
| `floor_manager` | 482 | 2 s | 10 s | 1.5% |
| `auto_prestige` | 955 | 0 s | 36 s | 1.3% |
| `target_upgrade` | 75 | 0 s | 10 s | 0.2% |

- The scheduler held the lock about **28%** of the time. An earlier figure of
  40% counted nested workflows twice (`bomb_rotation_fire` runs inside
  `bomb_basic_rotation_all`, `prestige` inside `auto_prestige`). Smart Craft
  and the workers hold the lock in addition; that share is not measured.
- Run counts do not always match the configured interval (`craft_and_buy` is
  set to 300 s but ran every 158 s on average); the cause was not looked into.
- The check-first workflows cost little lock time (about 3% together), and a
  60 s check does not suffer from waiting 50 s behind a bomb rotation. The case
  for a watcher thread is therefore weak today. What remains is the display,
  one uniform locking rule, and a cheaper path for the next watcher than a new
  worker.
- The bomb rotation changed at 20:29 (one pass, about 14 s; commit `671581b`).
  Measure again before building.

### Defect found and fixed: queued runs were dropped while the lock was busy

`workflows.queue_run(slug)` is the trigger mechanism this proposal builds on.
It lost runs. Founders queues `bomb_spend_cherry` while it still holds the
action lock; the scheduler woke at once, `_run_workflow` found the lock busy
and returned `"busy"`, and the queue path of `_scheduler_tick` recorded the
status without queueing the run again (only scheduled workflows were retried).
On 2026-12-03 eight of nine queued `bomb_spend_cherry` runs ended as
`postponed — another feature busy` in the same second they were queued and
never ran. Twice, two were queued in the same second: the first had already
been taken off the queue, so the duplicate check did not see it.

Fixed in `af335e8`: a feature-queued run that finds the lock busy is retried
every `WORKFLOWS_BUSY_RETRY_S` for up to `FEATURE_QUEUE_MAX_AGE_S` (600 s).
Stage 1 keeps that and adds the rest of the list below.

## Design

### The three layers

| Postgres | Here | Holds |
|---|---|---|
| `CREATE TRIGGER ... WHEN (...)` | a watcher, or a `trigger_workflow` step | when to fire, how often, how urgent |
| trigger function | the triggered workflow | re-check under the lock, then call the logic |
| plain function | a helper workflow reached with `call_workflow` | the logic, also callable from scheduled workflows and by hand |

### 1. Triggered workflows (stage 1)

Ordinary workflows, usually helpers (`inactive`), started through the
**trigger queue**. That is today's `_manual_queue` plus the retry state added
in `af335e8`; dashboard clicks keep using the same queue and are not retried.

- **Reliable.** A triggered run stays queued and is retried every
  `WORKFLOWS_BUSY_RETRY_S` when the lock is busy (built) and also when the
  game is not running (`"no_game"`, not built: such a run is still dropped,
  for example during an emulator restart). It ends when it runs or when
  `expires_s` passes (default 600 s). The expiry clock stops while "Pause after
  current" is set, so a long pause does not expire everything on resume. An
  expired trigger is logged and counted, never silent.
- **Coalesced.** A trigger for a target that is already queued is dropped. A
  trigger for a target that is running queues one further run: the running one
  may already be past its own check. There is never more than one pending run
  per target.
- **No payload.** A trigger says "run this", nothing else. The triggered
  workflow must look at the screen itself before acting. This keeps a stale
  observation from becoming the input of an action (a star aim from a
  one-second-old frame misses; a "banner visible" from 40 s ago may be gone).
- **Priority.** `normal` runs after the workflow in progress and before any
  further due workflow: the scheduler checks the trigger queue between due
  workflows, not only at the start of a tick as today. `urgent` in addition
  makes other lock holders yield, as Lootbug does. That needs three changes
  outside the queue itself:
  - list the target in `state.workflows_waiting` and
    `workflows_waiting_since`, refreshed while it waits (Smart Craft ignores
    entries older than 30 s), and remove it on **every** exit: run, expiry,
    drop, reload, master off. A leftover entry stalls Smart Craft for up to
    300 s;
  - `smart_craft._yield_due` treats urgent triggers as priority (today it
    matches slugs against `SMART_CRAFT_YIELD_PRIORITY`);
  - `retry_waiting_now` also wakes waiting triggers (today it only moves the
    due time of scheduled workflows), otherwise an urgent trigger waits up to
    10 s after Smart Craft has yielded.
- **No preemption.** A running workflow is never interrupted. An urgent
  trigger waits at most one workflow run (52 s measured) or the time Smart
  Craft takes to yield; Lootbug already accepts 45 s (`LOOTBUG_LOCK_WAIT_S`).
  A normal trigger can wait a whole Smart Craft cycle, because Smart Craft
  does not yield for it. Stage 1 logs the wait of every trigger so this can be
  decided on data.
- **Pause and master switch.** While "Pause after current" is set, triggers
  stay queued (as manual runs do today). With the master switch off they are
  refused and pending ones are cleared.

### 2. The `trigger_workflow` step (stage 1)

The asynchronous counterpart of `call_workflow`: queue another workflow
instead of running it inline.

```json
{"type": "trigger_workflow", "target": "bomb_spend_cherry", "priority": "normal", "expires_s": 300}
```

- Lets one fast dispatcher workflow detect several things and fan out, and
  lets a workflow hand follow-up work to the queue (what Founders does in
  code).
- `call_workflow` remains the choice when the caller needs the result or must
  keep the UI state it prepared.
- Loops: `call_workflow` has a recursion guard (`_call_stack`); triggers have
  none because each run is separate. Load-time validation builds the graph of
  `trigger_workflow` edges (through `call_workflow` targets and `if` branches,
  ignoring disabled steps) and rejects every cycle. A cycle behind an `if` is
  rejected too: a condition that never turns false loops just the same, and
  validation cannot tell. Each target also logs its triggers per hour, so a
  runaway watcher shows up.

### 3. Schedule display for check-first workflows (stage 2)

The owner's wish "show me a schedule, not a timer" does not need a new thread.
A workflow gets `"display": "watch"`. The scheduler runs it as before; the
dashboard shows "watching every 60 s · last hit 12 min ago" in a Watchers
section, without a countdown bar. A "hit" is a run in which the workflow's
first check found something to do (the check step or `if` reports it).

This covers `auto_prestige`, `floor_manager` and `target_upgrade` at once,
with no change to locking.

### 4. Watchers (stage 3, only if needed)

Build this when stage 1's wait log shows detection waiting too long behind
other workflows, or when a new passive check would otherwise need a worker.

A watcher is an entry in a separate top-level `watchers` section of the
workflow configuration, not an entry in `WORKFLOWS`: the workflow schema
rejects unknown fields (`config/validation.py`), and the scheduler, the
runtime table, the dashboard list and `call_workflow` all iterate
`WORKFLOWS`. A watcher has no steps:

```json
"watchers": {
  "notice_banner": {
    "name": "Notice banner on the mine",
    "every_s": 30,
    "when": {"kind": "template_visible", "template": "notice_banner", "roi": [0, 90, 900, 180]},
    "confirm": 2,
    "trigger": "notice_dismiss",
    "priority": "normal",
    "cooldown_s": 60,
    "observe_only": true
  }
}
```

(Illustrative; no such template or workflow exists.) A user
`config/user_workflows.json` replaces the in-code defaults completely, so a
default watcher reaches an installation with such a file only through the
workflow sync.

- **One watcher thread**, in a new module `features/watchers.py`, never
  holding the action lock.
- **`when` has the shape of a workflow `if` condition**, so the existing
  condition editor is reused, but `features/watchers.py` has its own small
  evaluator for a **whitelist** of kinds: the bot-state kinds
  (`star_floor_active`, `target_active`, `level_gte`, ...) and
  `template_visible` / `template_not_visible` with a required ROI. The
  alternative, giving `_eval_condition` a frame-source argument, was rejected:
  every kind in upstream's file would change (`_wf_screen`, direct `wf_scr`
  captures, `_log_step`, module globals the scheduler thread resets), and
  several kinds are meaningless outside a workflow (`last_step_ok`,
  `bomb_count_gt`, which needs the bomb panel open).
- **A watcher sees the screen while another feature navigates.** It does not
  hold the lock, so its frame may show a menu a running workflow opened. Three
  guards: the required ROI, `confirm` (default 2, consecutive hits), and the
  rule that the triggered workflow checks again under the lock. A watcher hit
  is a hint, never a fact.
- **Frames.** Conditions that read only bot state take no screenshot. All
  watchers due in one tick share one frame from the watcher's own slot
  (`watch_scr`). A failed capture counts as "not seen", never as a stale image.
- **Firing rule.** Level-triggered with a cooldown: while `when` holds (after
  `confirm`), fire once per `cooldown_s`.
- **`observe_only`** logs and counts hits without triggering. A new watcher
  starts in this mode, because live checks on saturn are limited to logs and
  screenshots.
- **Idle states.** No probing while the watcher is disabled, the master switch
  is off, automation is paused, the emulator restarts or the game is not
  running.
- **Reloads.** The scheduler thread publishes new definitions at its reload
  boundary, as today; the watcher thread reads the published list at the start
  of each tick. Confirm counters and cooldowns of a watcher whose definition
  changed are reset; pending triggers whose target no longer exists are
  dropped (as the manual queue does today).

### 5. Dashboard and editor

- **Stage 1:** a workflow that is the target of a trigger shows
  "on trigger: <source>" in place of an interval, with its last wait for the
  lock and the last outcome (ran, expired, dropped as duplicate). The editor
  gets the `trigger_workflow` step.
- **Stage 2:** a **Watchers** section separate from the workflow list: name,
  "watching every 60 s", enabled toggle, last hit, hits today. No countdown
  bars.
- **Stage 3:** watcher entries appear in the same section, with their
  triggered workflow and `observe_only` state. The editor's watcher form is
  the existing condition editor, limited to the whitelisted kinds, plus the
  trigger fields.

## Trade-offs

| | Workers (today) | Triggers and watchers |
|---|---|---|
| First one | small, copy a worker | trigger queue and step (stage 1); the watcher engine, its validation, editor and dashboard only at stage 3 |
| Each further one | new thread, settings, WebUI, tile | a config entry, plus a condition kind if new |
| Locking | per worker, three styles | uniform: probes never lock, actions always do |
| Reaction time | the worker's own interval | watcher interval plus the wait for the lock (logged) |
| Upstream merges | Aidan's workers untouched | same, if we leave them alone; `workflows.py` changes kept small |
| Failure visibility | per worker log lines | one place: hits, triggers, expiries |

Alternatives considered:

- **More workers.** Right for the second lock class (Stars). Each new one
  repeats the scheduling, settings, WebUI and tile work.
- **A watcher thread first** (the earlier order of this proposal). Dropped to
  stage 3: the measurements give it little to win today, and the schedule
  display does not need it.
- **`ignore_action_lock` on a short workflow.** Exists today. It removes the
  wait but not the scheduler queue, and it lets a workflow navigate while
  another feature owns the UI. Not suitable for anything that opens a menu.
- **A workflow-level "tap a non-navigation target at own risk" option** (the
  owner's alternative for stars). Not built: the Stars worker covers the one
  known case, with the input gate making the risk small. It would become the
  passive-tap action in "Open questions".

## Staging

1. **Reliable triggers.** Built: retry on a busy lock (`af335e8`); the rest
   on `watchers-impl` (2026-12-03):
   - the trigger queue `_triggers` in `features/workflows.py` replaces
     `_feature_pending`; `queue_run(slug, priority, expires_s, source)`;
   - retry on `no_game` every 30 s (`TRIGGER_NO_GAME_RETRY_S`);
   - expiry after `expires_s` (default 600 s, `TRIGGER_EXPIRES_S`) of
     unpaused time, logged as `trigger '<slug>' (...) expired after Ns ...`;
   - coalescing: a duplicate of a queued target is dropped (logged, and shown
     as the last outcome), a trigger for a running target queues one further
     run;
   - `normal` / `urgent`, with the three Smart Craft changes: urgent triggers
     are listed in `workflows_waiting` / `_since` and in the new
     `state.workflows_waiting_urgent` (refreshed every tick, removed on run,
     expiry, drop, reload and master off), `_yield_due` treats that set as
     priority, `retry_waiting_now` wakes busy triggers;
   - the queue is checked again between due workflows (urgent triggers, then
     dashboard clicks, then normal triggers);
   - wait logging: `trigger '<slug>' (queued by <source>, <priority>) ran
     after Ns wait (N attempt(s)) -> <result>`; every queue logs its count
     over the last hour;
   - the `trigger_workflow` step (`target`, `priority`, `expires_s`) with
     editor support, and cycle validation in `config/validation.py`
     (`_check_trigger_cycles`);
   - the dashboard shows a triggered helper with "on trigger: <source>", its
     last wait and last outcome.
   The two named regression tests are in `tests/test_triggers.py` and pass.
   Still open: the live day on saturn (every `queued by a feature` line
   followed by a run or a logged expiry). Founders still passes no source, so
   its line keeps the text `queued by a feature`.
2. **Schedule display.** Built on `watchers-impl`: `"display": "watch"`, set
   on `auto_prestige`, `floor_manager` and `target_upgrade`; a Watchers
   dashboard section with "watching every 60 s · last hit ... · N today", no
   countdown, Run and Auto buttons, and the last hit, last check and lateness
   in the tooltip. A hit: `prestige_check` due, `star_floor` "moved to
   floor", `exp_autofire` "switched", `target_upgrade` armed / bought /
   "moved to floor", or a top-level `if` that matched a branch. Logged as
   `[WATCH] <slug>: hit (...)`, persisted in `temp/watch_hits.json`. As
   evidence for stage 3, every `watch` run also records how late it started
   behind its due time (`[WATCH] <slug>: started Ns late` when 30 s or more).
   Still open: the live check that the hits match the log.
3. **Watchers**, only on the evidence named in "Watchers" above.
   `features/watchers.py`, the `watchers` configuration section and its
   validation, `observe_only`.
   Done when: one watcher runs in `observe_only` on saturn for a day with its
   hits matching what the log shows the corresponding feature did.
   **Not built (2026-12-03).** The gate is not met, and the evidence that
   would decide it does not exist yet:
   - No detection runs as a trigger today: Founders queues an action
     (`bomb_spend_cherry`), not a check, so stage 1's wait log measures
     action latency only. One day of `trigger ... ran after Ns wait` lines is
     still needed to see how long triggered work waits behind Smart Craft
     and the 52 s workflows.
   - How late the 60 s checks start: now recorded (`started Ns late`, the
     Watchers tooltip's "max today"). A watcher thread pays off only if
     these regularly reach a size that matters for the check (for example a
     prestige check 50 s late on a run of 20+ min does not).
   - No new passive check is waiting to be built that would otherwise need
     a worker (the second gate condition). The Floor Auto guard port stays
     "small gain" (see Ports).
   - The frame budget: the Stars worker's screencap load on saturn has not
     been measured (Open questions).
   Decide on stage 3 after one live day of the two logs above.
4. **Ports**, one at a time, each only if it removes more code than it adds:

   | Candidate | Today | Gain | Note |
   |---|---|---|---|
   | `auto_prestige`, `target_upgrade`, `floor_manager` (ours) | 60 s workflows | none beyond stage 2 | a watcher would need their check split from their action first |
   | Floor Auto guard (ours) | worker, 30 s | small | its check also gates on trips and clears the star-floor flag; that does not fit a pure condition, so part of the worker stays |
   | Founders, Notices detection | workers that lock before looking | stop taking the lock to look | upstream files: port only on the owner's request |
   | Lootbug | worker with its own lock wait | none | already the model; leave it |

Not in scope: preempting a running workflow, passing data with a trigger,
and a shared frame bus for all workers.

## Built shape (experiment, `exp/watchers`, 2026-12-05)

This is smaller than stage 3. It is a code registry: there is no
configuration section and no thread of its own.

- `features/watchers.py` holds `Watcher(name, detect, every_s, needs_mine,
  act, trigger, priority, expires_s, cooldown_s, observe_only, error_log)`
  and `tick(frame, gray, now, on_mine)`. `detect(frame, gray, now)` returns
  a hit or None. Every tick shares one frame, and `on_mine` is computed at
  most once, only when a due watcher needs it. A hit is handled in one of
  three ways:
  - `observe_only`: it is logged as `[WATCH] <name>: hit (observe only)`
    and counted;
  - `act`: it is passed to a lock-free callable;
  - `trigger`: `workflows.queue_run(trigger, priority, expires_s,
    source="watcher <name>")` runs at most once per `cooldown_s`, and the
    workflow re-checks under the lock.
  A detector that raises is logged and recorded; the others still run.
  None of this takes the action lock.
- Host: the Stars worker (`features/star_catcher.py`, every
  `STAR_CATCHER_INTERVAL_S`). Its first frame is the tick frame. On the
  mine, the tick runs after `catcher.observe`, because the migrated
  detectors read the observed frames.
- Migrated as pure refactors, in their old order:
  - `catcher.log_super_candidates`;
  - `catcher.log_rainbow_burst`;
  - `drone_pause.watch`;
  - `grainbow_check`, split into `grainbow_detect` plus its act
    `_grainbow`.

  A replay of 266 saved frame sets through the old and the new worker gave
  identical output (CHANGELOG 2026-12-05). Floor Auto and Lootbug were not
  touched.
- Dashboard: per watcher runs, last hit, hits per hour and last error go to
  `state.watcher_status`, then `/api/state` `star_catcher.watchers`, then the
  Stars tile tooltip.
- `features/ui_nav.py` is a companion piece. `where(img)` names the screen
  (mine, floor panel, main menu, menu page or unknown).
  `back_to_mine(...)` closes pages one tap at a time, re-checks after each
  tap, and does not tap on an unknown screen. A triggered workflow can
  start from a known state with it. Proof user: `targets._close_page`.
- Next, if the experiment holds: add new passive checks as `observe_only`
  watchers on this host instead of new workers. Move Founders or Notices
  detection only on the owner's request (see Ports).

## Decisions already taken

- **Stars stay a worker** (`features/star_catcher.py`, 2026-12-03, owner):
  a visible star is never behind a button, so tapping it does not change the
  UI and needs no action lock. It runs beside workflows (for example while the
  bomb rotation has the panel open) using `core.tapper.passive_tap`, which
  only taps when no other input happened since its frames were taken and
  never overlaps another input. It has a dashboard toggle because catching
  stars is fundamental enough to be a control.
- **Event taps such as snowflakes belong in a workflow, not a worker**
  (owner). Snowflakes stay inside `event_collect`: that step owns the lock and
  the event screen; passive taps there would only compete with its own ore
  holds. Done 2026-12-04: the frames taken during the holds feed the
  snowflake window, so catching them does not slow the pass.

## Open questions

- **Passive-tap action for watchers.** If a second non-modal tap target
  appears, a watcher could be allowed the single action `passive_tap` at the
  probe's position. The Stars worker would then become a watcher entry. Until
  then it is one worker and not worth an engine feature.
- **Preemption at a step boundary** for urgent triggers. Decide from the wait
  times stage 1 logs; do not build it speculatively.
- **Frame budget.** A screencap takes about 180 ms on the saturn emulator. The
  Stars worker already takes up to three every 2 s on the mine. Watchers share
  one frame per tick, but a multi-frame watcher adds its own; measure the
  capture load of the Stars worker before adding one.
- **Should watchers run while the workflow master switch is off** in
  `observe_only`? Useful for tuning; costs screenshots while "everything is
  off".

## Review history

- 2026-12-03, author's review against the code and logs: measurements
  corrected, the dropped-run defect found, triggers moved before watchers, the
  star example replaced.
- 2026-12-03, independent review (Claude Sonnet, fresh context; the owner asked
  for GPT-6.2 Astra, which was not available that day). Taken over: retry on
  `no_game` and pause-safe expiry, the watcher condition whitelist and the
  "hint, never a fact" rule, the Smart Craft touch points and the corrected
  worst-case wait, coalescing for a running target, the corrected count (eight
  of nine), an own evaluator in place of changing `_eval_condition`, the
  separate `watchers` section, rejecting every trigger cycle, counter reset on
  reload, and the schedule display as its own cheaper stage. Not taken over:
  nothing was rejected outright; the Floor Auto port was kept in the table
  with its gain reduced to "small".
