# Design: one frame loop, watchers and triggered workflows

Status 2026-12-22: the frame loop, the watch list and the rules below are
**accepted by the owner**. The unified workflow model and the dashboard part
("One kind of automation", "Dashboard") are **proposed**. Nothing here is built
yet. This replaces the proposal of 2026-12-03 (triggered workflows, stages 1 to
3); its text and measurements are in the git history of this file. What that
proposal built and this design keeps: the trigger queue (`workflows.queue_run`),
the `trigger_workflow` step and the watcher registry (`features/watchers.py`).

## Summary

- **One loop looks at the game.** It captures, keeps the newest frame and runs
  the watchers that are due. No worker has its own screenshot cache, slot list
  or detection timer.
- **A watcher says what is on the screen.** All watchers are in one list.
- **A workflow says what to do about it.** Freebies, Lootbug, Founders and
  Notices stop being worker threads and become workflows with a trigger.

## Why

`features/star_stream.py` already is the shared loop, but it stops when the star
toggle is off or the bot is paused, and floor reading is hard-coded into it.
Level, floor, Floor Auto, Lootbug, Founders, Notices, the game-running check and
the stuck guard each have their own timer and their own rule for which cached
slot is fresh enough. Some work is done twice: the level is read by its worker
every 60 s and by the `prestige_level` watcher every 5 s, and the floor banner
has two paths.

Measured on saturn, 2026-12-22 (median ms, one mine frame with nothing to find,
4 OpenCV threads, `nice`; frames with a hit or in a menu were not measured):

| Detector | ms | | Detector | ms |
|---|---|---|---|---|
| gray conversion | 0.10 | | floor banner | 0.69 |
| `floors.on_mine` | 0.50 | | `ui_nav.where` | 0.69 |
| game-running template | 0.08 | | Founders crate | 3.3 |
| level digits | 0.33 | | Lootbug | 7.3 |
| Floor Auto toggle | 0.27 | | Notices | 40.1 |

A frame period is 430 ms, so everything except Notices is negligible. The
separate loops cost little CPU either (about 3,900 of 43,500 logged captures in
13 h; workflows took the rest). The gain is simpler code and faster reactions.

## The frame loop

`core/frames.py` holds the newest frame. It replaces the accept-slot lists, the
per-worker slots, the age settings and `star_stream._latest`.

```python
class Frame:      # image, before, ts; gray, on_mine and page computed once, on demand
frames.latest(max_age)          # newest frame, or None
frames.wait_after(ts, timeout)  # first frame captured after ts
frame.save(folder, reason)      # a reference shot, when a watcher wants evidence
```

`before` is the time just before the capture; `core.tapper.passive_tap` needs it
as `since`. The image is read-only (checked: the detectors accept that).

`features/watch_loop.py` captures, publishes, runs the due watchers and waits.
It knows nothing about stars. The star tracker is a watcher that runs on every
frame, and the only one that may ask for the next frame early (rainbow hold).
Frame spacing stays about 0.43 s: at 0.86 s, 8 of 43 stars were lost.

Behaviour changes:

- **Star toggle off:** only star tapping stops; frames keep coming.
- **Paused:** the loop keeps looking, nothing acts.
- **A hung loop would blind everything,** so the stuck guard stays on its own
  thread and also checks the age of the newest frame.
- The loop runs while the game is "not running", because the game-running check
  is one of its watchers.

## Watchers

`features/watch_list.py` holds every watcher in one table. It replaces the
`register()` calls spread over several modules. Adding one is a detect function
and a line:

```python
Watcher("lootbug_visible", lootbug.detect, every_s=2),
```

A hit does one or more of: record a fact, make a passive tap (stars), trigger
the workflows that name the watcher. A watcher never blocks and never takes the
action lock. `fast` and the 2 s second tier go; `every_s` covers both.

| Check | Now | Then | On a hit |
|---|---|---|---|
| Stars | every frame | every frame | tap |
| Floor banner | every frame | every frame | record |
| Game running | 1.5 s | 1.5 s | record |
| Level and XP | 60 s and 5 s | 5 s, once | record |
| Floor Auto off | 30 s | 2 s | wake the Floor Auto guard |
| Lootbug | 15 s | 2 s | workflow |
| Founders crate | 180 s / 3000 s | 10 s | workflow |
| Notices | 300 s | 30 s | workflow |
| Stuck page | 15 s | 5 s | record |
| Floor look | 10 s | 10 s | record |
| Capture or input on its fallback | never | 30 s | warning |

The buff, prestige-level, challenge and freebie-gauge watchers move into the
list unchanged.

## When a screenshot counts (owner 2026-12-22)

1. **A hit is as good as the check a workflow makes before it takes the lock.**
   The actor treats the triggering frame as authoritative while it is fresh
   enough. It does not take another screenshot only to confirm the state.
2. **A hit is not a check under the lock,** only because no lock was held when
   the frame was taken. So the sequence is: hit, lock, grab, tap. It is never:
   hit, grab to confirm, lock, grab, tap.
3. If the actor had to wait and the frame is no longer fresh, the grab under the
   lock decides. A workflow that already locks and rechecks keeps doing so.
4. Code that has just tapped something takes its own fresh capture.

**Two exceptions to "screenshot before click":** mining and pulse clicks, and
star clicks. They have their own mechanism that detects when they must stop.
Their safety is that work, not a capture before each click, which would break
their timing. Do not add one.

## One kind of automation (proposed)

Today a user meets workers (Freebies, Lootbug, Founders, Notices, Smart Craft)
and workflows (Craft and Buy, Event Collect, ...). The difference is history,
not behaviour: each is "when X, do Y", with a switch. The engine already runs
Python as a single step (`event_collect`, `stats_export`, `target_upgrade`), so
a worker's action becomes such a step, and its thread, timer, lock handling,
toggle command, state fields and tile go away.

```python
"freebies": {
    "triggers": [{"watcher": "freebie_gauge"}, {"every_s": 10800}],
    "steps": [{"type": "claim_freebies"}],
},
"lootbug": {
    "triggers": [{"watcher": "lootbug_visible", "priority": "urgent", "expires_s": 45}],
    "steps": [{"type": "buy_lootbug"}],
},
```

- `triggers` is a list. `interval_s` becomes `every_s` in it; `manual_only`
  becomes an empty list. Several triggers can wake one workflow.
- **The binding lives in the workflow, not in the watcher.** `Watcher.trigger`
  goes, so "what starts this?" has one place to look and to edit.
- `queue_run` already coalesces duplicates, orders by priority, expires, makes
  Smart Craft yield and survives a pause. That replaces the hand-written busy,
  retry and wait code of each worker.

Evidence that the single workflow thread is quick enough (`bot.log*`, 13 h): of
2,435 outer runs 95 % took 6 s or less and 99 % 15 s or less, with one of 627 s
(cause not investigated). Lootbug waits for the same lock today, up to 45 s, and
in most of its logged waits it tapped within 10 s. Every Freebies visit in that
log was started by the gauge watcher, none by the 3 h safety net.

Not workflows:

- **Stars, mine holds and the Transmuter pulse:** they act in real time and do
  not hold the action lock for menus.
- **Floor Auto guard:** one tap with its own retry and boot ordering. It is not
  a user-facing feature. Revisit once the rest is done.
- **Overlay guard, stuck guard, emulator restart:** recovery, needed when the
  workflow engine itself may be stuck.

Smart Craft and the item rules are workflows by this definition, but are large.
They move last, or not at all if Smart Craft stays switched off.

## Dashboard (proposed)

One list on the Workflows tab replaces the Features card on Home, the Watchers
card and the workflow rows. One row format, whatever starts it:

```text
Freebies       when the shop gauge fills, or every 3 h     [on]  run
               last: claimed 3, 22 min ago - 6 today
Lootbug        when one is visible                         [on]  run
               last: bought, 4 min ago - 41 today
Craft and Buy  every 5 min - next in 2:10                  [on]  run
Stars          on every frame                              [on]
               last tap 40 s ago - 212 today
> On demand (9)
```

- The trigger line is generated from `triggers`, so it cannot disagree with what
  the bot does.
- Workflows with no trigger are folded under "On demand".
- Home keeps status, Strategy, Run settings, Pause and the game screen, and gains
  one "now / next / warnings" line. Warnings include a backend on its fallback.
- Watchers that only record are diagnostics: one folded list (last value, age,
  cost) under More, not a place with switches.
- The **Workflows master switch goes**; Pause already stops all actions.
- The workflow editor gets a Triggers field: a watcher from the list, or a time.
- Saved on/off choices are migrated; the per-feature interval settings go with
  the workers.

## Staging

One PR into `main` each, live between them:

1. `Frame` and the loop extracted, with no other behaviour change.
2. The watch list; stars and the hard-coded floor calls move into it.
3. Level, floor, game running and the stuck page; their slot lists go.
4. `triggers` in workflow definitions, then Freebies, Founders, Lootbug and
   Notices converted one commit at a time, with their action code kept.
5. The dashboard list, the editor field and the settings migration.
6. Deletion: the burst star worker, shadow mode, unused settings and slots.
   `tools/replay.py` and `tools/shadow_compare.py` refer to them and are updated
   first.

Each stage runs the named tests of the modules it touches plus the replay tool.
Star catch rate, Lootbug and Freebies counts are compared for the days before
and after stages 1, 2 and 4.
