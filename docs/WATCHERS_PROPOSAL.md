# Proposal: triggered workflows and watchers

Status: proposed 2026-12-03, not built. The owner agreed to the direction and
asked for it to be written up for later. Revised the same day after a review
against the code and the saturn logs (measurements corrected, staging changed,
a defect in the existing queue found). The star catcher went ahead as a worker
instead (see "Decisions already taken").

## Summary

Separate **detection** (a trigger) from **action** (a workflow), the way
Postgres separates `CREATE TRIGGER` from the trigger function, with the real
logic in plain functions that both can call.

1. Make "one workflow triggers another" reliable and available in the editor
   (`trigger_workflow` step). This is small, useful alone, and already gives
   the dispatcher pattern: one fast workflow detects, the others act.
2. Add **watchers**: detection that runs on its own thread without the action
   lock and shows on the dashboard as a schedule, not as a countdown.
3. Port our own check-first features where that removes code.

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
| `event_collect` (every 150 s) | 365 | 22 s | 52 s | 11.4% |
| `craft_and_buy` (every 300 s) | 472 | 10 s | 20 s | 6.7% |
| `contracts_buy` (every 300 s) | 115 | 23 s | 46 s | 3.6% |
| `bomb_basic_rotation_all` (every 600 s) | 51 | 47 s | 50 s | 3.2% |
| `floor_manager` (every 60 s) | 482 | 2 s | 10 s | 1.5% |
| `auto_prestige` (every 60 s) | 955 | 0 s | 36 s | 1.3% |
| `target_upgrade` (every 60 s) | 75 | 0 s | 10 s | 0.2% |

- The scheduler held the lock about **28%** of the time. An earlier figure of
  40% counted nested workflows twice (`bomb_rotation_fire` runs inside
  `bomb_basic_rotation_all`, `prestige` inside `auto_prestige`). Smart Craft
  and the workers hold the lock in addition; that share is not measured.
- The check-first workflows cost little lock time (about 3% together). The
  case for watchers is therefore **not** lock time. It is: detection latency
  (a check can wait 50 s behind a bomb rotation), one uniform locking rule,
  a cheaper path for the next watcher than a new worker, and the display.
- The bomb rotation changed at 20:29 (one pass, about 14 s; commit `671581b`).
  Measure again before building.

### Defect found: queued runs are dropped while the lock is busy

`workflows.queue_run(slug)` is the trigger mechanism this proposal builds on.
Today it loses runs. Founders queues `bomb_spend_cherry` while it still holds
the action lock; the scheduler wakes at once, `_run_workflow` finds the lock
busy and returns `"busy"`, and the queue path of `_scheduler_tick` records the
status without queueing the run again (only scheduled workflows are retried).
On 2026-12-03 six of seven queued `bomb_spend_cherry` runs ended as
`postponed — another feature busy` in the same second they were queued and
never ran. Stage 1 fixes this; it is worth fixing even if nothing else here is
built.

## Design

### The three layers

| Postgres | Here | Holds |
|---|---|---|
| `CREATE TRIGGER ... WHEN (...)` | a watcher, or a `trigger_workflow` step | when to fire, how often, how urgent |
| trigger function | the triggered workflow | re-check under the lock, then call the logic |
| plain function | a helper workflow reached with `call_workflow` | the logic, also callable from scheduled workflows and by hand |

### 1. Triggered workflows (stage 1)

Ordinary workflows, usually helpers (`inactive`), started through a trigger
queue that replaces today's "manual queue" for feature-queued runs:

- **Reliable.** A triggered run that finds the lock busy stays queued and is
  retried every `WORKFLOWS_BUSY_RETRY_S`, until it runs or `expires_s` passes
  (default 300 s). An expired trigger is logged and counted, never silent.
- **De-duplicated.** One pending entry per target workflow; a second trigger
  for a queued or running target is dropped (already true for `queue_run`).
- **No payload.** A trigger says "run this", nothing else. The triggered
  workflow looks at the screen itself. This keeps a stale observation from
  becoming the input of an action (a star aim from a one-second-old frame
  misses; a "banner visible" from 40 s ago may be gone).
- **Priority.** `normal` runs after the workflow in progress and before any
  further due workflow: the scheduler checks the trigger queue between due
  workflows, not only at the start of a tick as today. `urgent` in addition
  lists the target in `state.workflows_waiting` (refreshed while it waits;
  Smart Craft ignores entries older than 30 s) and counts as a Smart Craft
  yield priority without being named in `SMART_CRAFT_YIELD_PRIORITY`.
- **No preemption.** A running workflow is never interrupted. The worst case
  today is one workflow run (52 s), or the time Smart Craft takes to yield;
  Lootbug already accepts 45 s (`LOOTBUG_LOCK_WAIT_S`). Stage 1 logs the wait of every trigger so this can
  be decided on data.
- **Pause and master switch.** While "Pause after current" is set, triggers
  stay queued (as manual runs do today). With the master switch off they are
  refused; watchers then stop probing instead of collecting dead triggers.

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
  none because each run is separate. Load-time validation rejects a workflow
  that can trigger itself directly or through other triggers, unless every
  trigger on the cycle sits behind an `if` (a state machine is legitimate; an
  unconditional loop is not). The de-duplication and the watcher cooldown
  bound the rate in any case.

### 3. Watchers (stage 2)

A workflow entry with `"kind": "watch"`. It has no steps:

```json
"floor_auto_off": {
  "kind": "watch",
  "name": "Floor Auto switched off",
  "every_s": 30,
  "when": {"kind": "floor_auto_off"},
  "confirm": 2,
  "trigger": "floor_auto_restore",
  "priority": "normal",
  "cooldown_s": 60,
  "observe_only": false
}
```

- **One watcher thread**, in a new module `features/watchers.py`, never
  holding the action lock. `features/workflows.py` is upstream's file and
  conflicts on most merges; it only gains the trigger queue and the step.
- **`when` is a workflow `if` condition.** The condition kinds already exist
  (`template_visible`, `level_gte`, `bomb_count_gt`, `star_floor_active`, ...)
  and are read-only by construction, so watchers need no second registry and
  no "reject input steps" validation: a watcher simply cannot hold a step.
  `_eval_condition` gets a frame-source argument so the watcher thread uses
  its own screenshot slot (`watch_scr`) instead of `wf_scr`. A new probe
  (`floor_auto_off`, `lootbug_visible`, `moving_blobs`) is a new condition
  kind and so also becomes usable in every workflow `if`.
- **Frames.** Conditions that read only bot state take no screenshot. All
  watchers due in one tick share one frame. A failed capture counts as "not
  seen", never as a stale image.
- **Firing rule.** Level-triggered with a cooldown: while `when` holds, fire
  once per `cooldown_s`. `confirm: N` requires N consecutive hits first; this
  filters one-frame flicker (the Stars worker's first live run saved ten
  near-misses from the Magma floor's lava glow).
- **`observe_only`** logs and counts hits without triggering. A new watcher
  starts in this mode, because live checks on saturn are limited to logs and
  screenshots.
- **Idle states.** No probing while the watcher is disabled, the master switch
  is off, automation is paused, the emulator restarts or the game is not
  running.
- **Reloads.** Watcher definitions live in the workflow configuration, so they
  load, validate and reload with it. The watcher thread swaps to the new list
  between ticks; pending triggers whose target no longer exists are dropped
  (as the manual queue does today).
- **Not scheduled.** The scheduler, the workflow list and `call_workflow`
  skip `kind: watch` entries.

### 4. Dashboard and editor

- A **Watchers** section separate from the workflow list: name, "watching
  every 30 s", enabled toggle, last hit, hits today, triggered workflow, and
  the trigger's last outcome (ran, expired, dropped as duplicate). No
  countdown bars.
- A workflow that is the target of a watcher or a trigger step shows
  "on trigger: Floor Auto switched off" in place of an interval, with its last
  wait for the lock.
- The editor's watcher form is the existing condition editor plus the trigger
  fields.

## Trade-offs

| | Workers (today) | Triggers and watchers |
|---|---|---|
| First one | small, copy a worker | trigger queue, watcher engine, validation, editor, dashboard |
| Each further one | new thread, settings, WebUI, tile | a config entry, plus a condition kind if new |
| Locking | per worker, three styles | uniform: probes never lock, actions always do |
| Reaction time | the worker's own interval | watcher interval plus the wait for the lock (logged) |
| Upstream merges | Aidan's workers untouched | same, if we leave them alone; `workflows.py` changes kept small |
| Failure visibility | per worker log lines | one place: hits, triggers, expiries |

Alternatives considered:

- **More workers.** Right for the second lock class (Stars). Each new one
  repeats the scheduling, settings, WebUI and tile work.
- **`ignore_action_lock` on a short workflow.** Exists today. It removes the
  wait but not the scheduler queue, and it lets a workflow navigate while
  another feature owns the UI. Not suitable for anything that opens a menu.
- **A workflow-level "tap a non-navigation target at own risk" option** (the
  owner's alternative for stars). Not built: the Stars worker covers the one
  known case, with the input gate making the risk small. It would become the
  passive-tap action in "Open questions".

## Staging

1. **Reliable triggers.** Trigger queue with retry, expiry, priority and wait
   logging; `trigger_workflow` step with editor support and loop validation;
   Founders uses it unchanged through `queue_run`.
   Done when: the regression test "a triggered run queued while the lock is
   held runs after release" passes; on saturn every `queued by a feature` log
   line is followed by a run or a logged expiry for one day.
2. **Watchers.** `features/watchers.py`, `_eval_condition` frame source,
   `kind: watch` validation, Watchers dashboard section, `observe_only`.
   Done when: one watcher runs in `observe_only` on saturn for a day with its
   hits matching what the log shows the corresponding feature did.
3. **Ports**, one at a time, each only if it removes more code than it adds:

   | Candidate | Today | Gain | Note |
   |---|---|---|---|
   | Floor Auto guard (ours) | worker, 30 s | removes a thread, settings and a tile | first port; needs the `floor_auto_off` condition |
   | `auto_prestige`, `target_upgrade`, `floor_manager` (ours) | 60 s workflows | schedule display, no lock for the check | their check and action are one step type today and must be split first |
   | Founders, Notices detection | workers that lock before looking | stop taking the lock to look | upstream files: port only on the owner's request |
   | Lootbug | worker with its own lock wait | none | already the model; leave it |

Not in scope: preempting a running workflow, passing data with a trigger,
and a shared frame bus for all workers.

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
  holds. Improvement idea: reuse the frames each collection pass already
  takes, so catching them does not slow the pass.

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
