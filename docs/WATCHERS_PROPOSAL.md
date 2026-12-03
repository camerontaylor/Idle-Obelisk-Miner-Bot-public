# Proposal: watchers and triggered workflows

Status: proposed 2026-12-03, not built. Owner agreed to the direction and asked
for it to be written up for later; the star catcher went ahead as a worker
instead (see "Decisions already taken").

## Problem

Passive checks (look at the screen, act only when something is there) are
built in two inconsistent ways today:

- **Feature workers** (`features/lootbug.py`, `floor_auto.py`, `founders.py`,
  `notices.py`, ...): one thread each, hand-written scheduling, settings, WebUI
  fields and a dashboard tile. Each handles the action lock differently:
  Lootbug and the Floor Auto guard detect without the lock and take it only to
  act; Founders and Notices take the lock before they even look; Level
  detection never takes it.
- **Short workflows** such as the former `catch_stars` (every 5 s). These
  expose an implementation timer instead of a schedule, and the workflow model
  does not suit them:
  - one scheduler thread runs every workflow serially
    (`features/workflows.py` `_scheduler_tick`), so a watcher waits behind
    whatever else is due;
  - each run holds `state.ingame_action_lock` for its entire duration
    (`_run_workflow`), so a check that finds nothing still blocks Founders,
    Notices and Lootbug while it looks.

Measured from the saturn `bot.log*` on 2026-12-03 (average / max per run):
`event_collect` 23 s / 52 s every 150 s, `bomb_rotation_fire` 46 s / 49 s,
`bomb_basic_rotation_all` 41 s / 50 s, `contracts_buy` 24 s / 46 s,
`prestige` 23 s / 36 s, `craft_and_buy` 10.5 s / 12 s every 300 s. Other
workflows keep the scheduler busy roughly 40% of the time.

## Proposal

Separate detection (the trigger) from action (the trigger function), as
Postgres separates `CREATE TRIGGER` from the trigger function, with the real
logic in plain functions both can call.

### 1. Watchers (the trigger)

A new workflow kind, `"kind": "watch"`:

```json
"stars_seen": {
  "kind": "watch",
  "name": "Moving stars on the mine",
  "every_s": 2,
  "probe": {"type": "moving_blobs", "spec": "stars", "frames": 2},
  "when": {"screen": "mine"},
  "trigger": "catch_stars",
  "priority": "urgent",
  "cooldown_s": 3
}
```

- Run by **one watcher thread**, separate from the workflow scheduler, and
  never holding the action lock.
- Watchers may only use **read-only probes**; validation rejects tap, swipe
  and other input step types in a watcher. Acting always happens in a
  triggered workflow under the lock.
- Watchers that need a single frame share one screenshot per tick.
- Probes are registered Python functions (like `_STEP_EXECUTORS`):
  `template_visible`, `moving_blobs`, `floor_auto_off`, `lootbug_visible`,
  `founders_crate`, `notice_banner`, ...
- They respect `state.automation_paused`, the master switch and the per-watcher
  enable toggle.

### 2. Triggered workflows (the trigger function)

Ordinary (usually inactive, helper) workflows. The watcher queues them through
the existing `workflows.queue_run(slug)`, extended with:

- `priority="urgent"`: goes to the front of the manual queue and is listed in
  `state.workflows_waiting`, so the scheduler starts no newly due workflow
  (and Smart Craft yields) until it ran, like Lootbug today.
- `cooldown_s`: one trigger per watcher per cooldown; duplicates are dropped
  (already true for `queue_run`).

A triggered workflow re-checks its target under the lock before acting. The
watcher's frames are a filter, not the input of the action (a star aim from a
one-second-old frame would miss).

### 3. A `trigger_workflow` step

The asynchronous counterpart of `call_workflow`: queue another workflow
instead of running it inline. Lets a fast dispatcher workflow fan out to
others, and lets a workflow hand follow-up work to the queue (what Founders
does in code with `bomb_spend_cherry`).

### 4. Dashboard and editor

- A **Watchers** section separate from the workflow list: name, "watching
  ~every 2 s", enabled toggle, last hit, hits today, last triggered workflow.
  No countdown bars.
- The editor offers only probe steps for watchers.

## Trade-offs

| | Workers (today) | Watchers |
|---|---|---|
| First watcher | small, copy a worker | engine, validation, editor, dashboard |
| Each further watcher | new thread, settings, WebUI, tile | config entry, plus a probe function if new |
| Locking | per worker, three styles | uniform: probes never lock, actions always do |
| Upstream merges | Aidan's workers untouched | same, if we leave them alone |

## Staging

1. Watcher kind and thread, read-only validation, `queue_run` priority and
   cooldown, `trigger_workflow` step, Watchers dashboard section, tests.
2. Port our own Floor Auto guard to a watcher plus action workflow.
3. Optionally port detection of Founders and Notices (both lock before
   looking today). Leave upstream workers alone unless the owner asks:
   porting them adds merge friction with upstream.

## Decisions already taken

- **Stars stay a worker** (`features/star_catcher.py`, 2026-12-03, owner):
  a visible star is never behind a button, so tapping it does not change the
  UI and needs no action lock. It runs beside workflows (for example while the
  bomb rotation has the panel open) using `core.tapper.passive_tap`, which
  only taps when no other input happened since its frames were taken and
  never overlaps another input. If watchers are built, a watcher may later be
  allowed a passive-tap action; the star worker would then become a watcher
  config.
- **Snowflakes stay inside `event_collect`**: that step owns the lock and the
  event screen; passive taps there would only compete with its own ore holds.
  Improvement idea: reuse the frames each collection pass already takes.

## Open questions

- Should urgent triggers be able to interrupt a long workflow at a step
  boundary? Today nothing can preempt a workflow mid-run.
- Frame budget: every watcher that needs several frames adds screencaps
  (~180 ms each on the saturn emulator); a shared frame bus may be needed
  before many multi-frame watchers exist.
