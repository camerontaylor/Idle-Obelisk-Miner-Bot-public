# Design: one frame loop, watchers and triggered workflows

Status 2026-12-22: **accepted by the owner**, including workers as workflows, the
single dashboard list and the removal of the Workflows master switch. Not built
yet; "Build plan" below has the pull requests and their state. This replaces the
proposal of 2026-12-03 (its text is in the git history of this file). Kept from
it: the trigger queue (`workflows.queue_run`), the `trigger_workflow` step and
the watcher host (`features/watchers.py`).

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

`core/frames.py` holds the newest frame. It imports nothing from `features/`.

```python
@dataclass(frozen=True)
class Frame:            # image (BGR, read-only), gray, on_mine, before, ts
frames.publish(frame)
frames.latest(max_age)                        # newest frame, or None when older
frames.wait_after(ts, timeout, max_age=None)  # first frame captured after ts, or None
frames.age()                                  # seconds since the newest frame
frames.off_mine_since(ts)                     # a frame captured after ts was off the mine
```

`before` is the time just before the capture; `core.tapper.passive_tap` needs it
as `since`. `gray` and `on_mine` (0.6 ms together) are computed once by the loop,
because almost every watcher needs them. `wait_after` and `off_mine_since` keep
the exact semantics of `star_stream.wait_frame` and `off_mine_since`, which
`features/transmute_hold.py` uses.

`features/watch_loop.py` is one thread: capture, publish, run the due watchers,
wait. It knows nothing about stars.

- **Spacing** is 0.43 s from one capture start to the next (at 0.86 s, 8 of 43
  stars were lost). A watcher may ask for the next frame at once
  (`watch_loop.hurry()`); only the rainbow hold does.
- **It always runs**, also with stars switched off, while paused and while the
  game is not running. The one exception is an emulator restart: no captures.
- **Game not running:** only the `game_running` watcher runs, every 1.5 s.
- **A failed capture** publishes nothing. Consumers see the frame age.
- **A watcher that raises** is logged and counted; the others still run.
- A step longer than 150 ms is logged with the watcher's name, at most once a
  minute per watcher.

## Watchers

```python
@dataclass
class Watcher:
    name: str
    check: Callable[[Frame], object]   # a hit (truthy, ideally a short text) or None
    every_s: float = 0.0               # 0: every frame
    needs_mine: bool = True
    says: str = ""                     # "the shop gauge is nearly full": dashboard text
```

`features/watch_list.py` is one table with every watcher, in run order. There is
no `register()`, no `act`, `trigger`, `priority`, `cooldown_s`, `observe_only` or
`fast`. Adding a watcher is a function and a line. A watcher never blocks, never
takes a screenshot and, except for the star watcher's rainbow hold, never takes
the action lock.

A watcher does one of two things: it **records a fact** (level, floor, buffs), or
it **returns a hit**, which starts the workflows that name it in their
`triggers`. The star watcher also taps.

| Watcher | Now | New `every_s` | On a hit |
|---|---|---|---|
| `game_running` | 1.5 s | 1.5 | records |
| `stars` (track, rainbow hold, tap) | every frame | 0 | taps |
| `floor_banner`, `sign_rotation` | every frame | 0 | records |
| `floor_look` | 10 s | 1, looks every 10 s | records |
| `level` | 60 s, and 5 s in the prestige watcher | 5 | records |
| `prestige_level` | 5 s | 5 | `auto_prestige` |
| `star_buff_start`, `star_buff_end`, `exp_buff` | every frame | 0 | `floor_manager` |
| `buff_bomb_recharge` | every frame | 0 | `buff_totem` |
| `starburst_buff`, `resource_panel` | every frame | 0 | records |
| `buff_zone_capture` | 1 s | 1 | records |
| `drone_pause`, `super_star_log`, `rainbow_burst_log` | 2 s | 2 | records |
| `stats_panel_closed` | 30 s | 30 | `stats_panel_open` |
| `challenge_ready` | 30 s | 30 | `challenge_claim` |
| `freebie_gauge` | 30 s | 10 | `freebies` |
| `lootbug_visible` | 15 s | 2 | `lootbug` |
| `founders_crate` | 180 s / 3000 s | 10 | `founders` |
| `notice_visible` | 300 s | 30 | `notices` |

Details that matter:

- **Level:** a failed read keeps the last level; it becomes `None` after 120 s
  without a good read (at a 5 s rate single misses are common). Metrics rows are
  still written once a minute.
- **Lootbug** also hits on an open Buy dialog and on banked lootbugs, so it has
  `needs_mine=False`. It does not hit on a rainbow floor while a drone pause mode
  is set. **Founders** and **Notices** also have `needs_mine=False`.
- **Not watchers:** the Floor Auto guard and the stuck guard keep their threads
  (retry, back-off and boot ordering; recovery) but read `frames.latest`. The
  guard's interval goes from 30 s to 5 s, since the check is now free. The stuck
  guard also reports "no new frame for 60 s", so a hung loop is not silent.
- **`is_game_running()`** no longer captures: it is the recorded fact, and `False`
  when the newest frame is older than 15 s. `force=True` still captures: the
  emulator restart wants an answer from a frame taken now.

## When a screenshot counts (owner 2026-12-22)

1. **A hit is as good as the check a workflow makes before it takes the lock.**
   No other screenshot is taken only to confirm it.
2. **It is not a check under the lock,** only because no lock was held. So: hit,
   lock, grab, tap. Never: hit, grab to confirm, lock, grab, tap.
3. Code that has just tapped something takes its own fresh capture.

**Two exceptions to "screenshot before click":** mining and pulse clicks, and
star clicks. They have their own mechanism that detects when they must stop. Do
not add a capture before each click; it would break their timing.

## Workflows with triggers

A worker's action becomes one step (`claim_freebies`, `buy_lootbug`,
`claim_founders`, `dismiss_notices`). Its thread, timer, busy retry, lock wait,
toggle command and tile go.

```python
"freebies": {"triggers": [{"watcher": "freebie_gauge", "cooldown_s": 300},
                          {"every_s": 10800}],
             "steps": [{"type": "claim_freebies"}]},
"lootbug":  {"triggers": [{"watcher": "lootbug_visible", "expires_s": 45}],
             "steps": [{"type": "buy_lootbug"}]},
```

- **`triggers`** is a list of `{"watcher": name, "priority", "expires_s",
  "cooldown_s"}` (any number; cooldown 15 s by default) and `{"every_s": n,
  "variance_pct": p}` (at most one). An empty list means "only on demand".
  The binding lives only here.
- **The switch means: its triggers fire.** Off, neither the watcher nor the timer
  starts it. Run now, a `trigger_workflow` / `call_workflow` step and a feature's
  own `queue_run` (Grainbow, a delve claim, the Founders follow-up) still do.
- **Every run restarts the `every_s` clock,** whatever started it, so the Freebies
  safety net is 3 h after the last visit, as today.
- **While paused, hits still queue** and run after the resume. The queue already
  stops its expiry clock during a pause. They must not be dropped: several
  detectors report a change once and would never repeat it.
- **Priority stays `normal` for the four converted workers.** `urgent` makes bomb
  rotations with `yield_urgent` stop half-way until their next interval; that is
  meant for Grainbow. Smart Craft instead yields to any queued trigger.
- **These four steps take the action lock first,** before their grab. The engine
  otherwise takes it at the first tap and may restart the run; Notices marks a
  notice as attempted before its tap, so a restart would skip it for good.
- **Founders before Lootbug:** the Buy search ends early while a `founders` run is
  queued, as it does today for a due Founders check. The open dialog is a hit for
  `lootbug_visible`, so it resumes by itself.
- **Switching a running workflow off cancels it** at its next step or wait. That
  replaces the cancel the master switch did, and what the workers' toggles do.
- **Old definitions** (`interval_s`, `interval_variance_pct`, `manual_only`,
  `display`) are translated when loaded, also from `config/user_workflows.json`.

Not workflows: stars, mine holds and the Transmuter pulse (real time), the Floor
Auto guard, and recovery (overlay guard, stuck guard, emulator restart). Smart
Craft and the item rules stay as they are for now.

### Saved choices

- On/off is stored in `temp/workflow_auto.json`, as for every workflow today. A
  worker without an entry there takes its saved startup setting
  (`freebies_enabled`, `lootbug_enabled`, `FOUNDERS_ENABLED`, `NOTICES_ENABLED`)
  once. A dashboard switch then survives a restart, which it does not today.
- `buff_totem`, `stats_panel_open` and `challenge_claim` become on by default and
  lose `inactive`: their watchers start them today whatever their switch says.
- A saved `workflows_enabled: false` becomes `START_PAUSED: true` (new startup
  setting, default false), so an update never starts automation that was off. A
  pause from this setting is not ended by `AUTO_RESUME_PAUSE_MIN`.
- Settings that lose their meaning are removed everywhere (defaults, validation,
  API, UI). Saved values of them are ignored without a warning and stay in the
  file, so a rollback finds them.

## Dashboard

One list on the Workflows tab replaces the Features card on Home, the Watchers
card and the workflow rows:

```text
Freebies       when the shop gauge is nearly full, or every 3 h   [on]  run
               last: claimed 3, 22 min ago - 6 today
Lootbug        when a lootbug is visible                          [on]  run
               last: bought, 4 min ago - 41 today
Craft and Buy  every 5 min - next in 2:10                         [on]  run
Stars          on every frame                                     [on]
               last tap 40 s ago - 212 today
> On demand (9)
```

- The trigger line comes from `triggers` and the watchers' `says`, built once on
  the server (`trigger_text`), so it cannot disagree with what the bot does.
- "last" and "today" use the existing hit record (`_note_hit`), for every row.
- Stars and Smart Craft are rows of the same list, fed by their own state.
- Rows without triggers, and helpers, are folded under "On demand".
- Home keeps status, Strategy, Run settings, Pause and the game screen, and gains
  one line: what runs now, what is next, and warnings (capture or input on its
  fallback, no new frame).
- Watchers are diagnostics: one folded list under More (last hit, age, cost).
- The workflow editor gets a Triggers field: a watcher from the list, or a time.
- The Workflows master switch is gone. Pause stops everything.

## Build plan

One pull request into `main` each. **Every pull request removes what it
replaces**; there is no clean-up stage at the end.

| PR | Content | Needs |
|---|---|---|
| 0 | `runtime` into `main` (14 commits already live, with the gRPC retry) | - |
| 1 | **Frame loop.** `core/frames.py`, `features/watch_loop.py`. The burst worker, `STAR_STREAM_MODE` and shadow mode go; what is left of `star_catcher.py` and `star_stream.py` becomes `features/stars.py`. `tools/shadow_compare.py` goes, `tools/replay.py` is updated. Watchers keep today's rates | 0 |
| 2 | **Watch list.** The new `Watcher`, `features/watch_list.py`, `check(frame)` for every existing watcher. Triggers move to a table in `watch_list.py` until PR 4 is in | 1 |
| 3 | **Facts.** Level, floor and game running as watchers; Floor Auto, stuck guard, items and the notices test read `frames.latest`. Their threads, slot lists, age settings and `get_latest_cached_screen` go | 2 |
| 4 | **Triggers in the engine.** Definitions, translation of old ones, validation, switch meaning, cancel, `START_PAUSED`, master switch removed, `trigger_text` in the state, the editor field | 0 (joins 2) |
| 5 | **Workers to workflows.** Founders, Lootbug, Freebies, Notices, one commit each | 3, 4 |
| 6 | **Dashboard list** and the Home line | 4 (contract), 5 |

PRs 1 to 3 and PR 4 can be built at the same time. Between PR 4 and PR 6 the
dashboard must stay usable: PR 4 removes the master button, PR 5 removes a
worker's tile when its row appears in the workflow list.

**Deploys** (by the automator, `obelisk-bot restart`): after PR 1, after PR 3 and
after PR 6. Each is a fast-forward of `runtime`; rollback is the previous commit.

**Checks for every PR:** named tests of the modules it touches, new tests for the
rules above that it implements, `tools/replay.py` where a detector moved, CI on
the exact head, one Sonnet review, one crq pass. `docs/` is updated in the same
PR.

**Checks after each deploy**, against the day before: star catch rate from the tap
checks in the log, frame spacing (median and p95), Lootbug, Founders, Freebies
and Notices counts, errors per hour, and no `[STUCK]` or "no new frame" line.
