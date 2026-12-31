# Design: one frame loop, watchers and triggered workflows

Note 2026-12-27: the rainbow hold (`features/action_hold.py`), the frame
loop's `hurry()` and the Grainbow watcher references below are gone; PR 1 of
[COMBO_ROWS_PLAN.md](COMBO_ROWS_PLAN.md) removed Grainbow hunting and the farm
pulse, so the loop only captures and hands the frame over.

Status 2026-12-23: **built and live.** The owner accepted it on 2026-12-22,
including workers as workflows, the single dashboard list and the removal of the
Workflows master switch. "Build plan" below has the pull requests; the results
of the live hours are in [CHANGELOG.md](CHANGELOG.md). This replaces the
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
because almost every watcher needs them. `wait_after` and `off_mine_since` are the ones
`features/transmute_hold.py` uses.

`features/watch_loop.py` is one thread: capture, publish, run the due watchers,
wait. It knows nothing about stars.

- **Spacing** is 0.43 s from one capture start to the next (at 0.86 s, 8 of 43
  stars were lost). A watcher may ask for the next frame at once
  (`watch_loop.hurry()`); only the rainbow hold does.
- **It always runs**, also with stars switched off, while paused and while the
  game is not running. The one exception is an emulator restart: no captures.
  So with stars off every other watcher now works, where today none does.
- **One capture slot.** The dashboard's screenshot viewer list
  (`SCREENSHOT_VIEWER_FILES`) becomes that slot plus `wf_scr`, because the slots it
  names today go away and `/api/screenshot` is the only allowed live check.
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
    on_gap: Optional[Callable[[], object]] = None  # frame None / game not running
```

`features/watch_list.py` is one table with every watcher, in run order. There is
no `register()`, no `act`, `trigger`, `priority`, `cooldown_s`, `observe_only` or
`fast`. Adding a watcher is a function and a line. A watcher never blocks, never
takes a screenshot and, except for the star watcher's rainbow hold, never takes
the action lock.

A watcher does one of two things: it **records a fact** (level, floor, buffs), or
it **returns a hit**, which starts the workflows that name it in their
`triggers`. The star watcher also taps.

A `Frame` of `None` (failed capture, emulator restart) or a pass while the game
is not running calls each watcher's optional `on_gap` hook in list order instead
of its check. PR 3 gives only `stars` a hook: `stars.on_gap()` resets the stream
and releases a rainbow hold at once, the old `stars.on_frame(None)` call.

| Watcher | Now | New `every_s` | On a hit |
|---|---|---|---|
| `game_running` | 1.5 s | 1.5 | records |
| `stars` (track, rainbow hold, tap) | every frame | 0 | taps |
| `floor_banner` | every frame | 0 | records, returns a hit |
| `sign_rotation` | every frame | 0 | `floor_manager` |
| `floor_look` | 10 s | 1, looks every 10 s | records |
| `level` | 60 s, and 5 s in the prestige watcher | 1 (5 until 2026-12-31) | records |
| `hud_balances` (added 2026-12-31) | - | 1 | records gold, gems and XP |
| `prestige_level` | 5 s | 5 | `auto_prestige` |
| `star_buff_start`, `star_buff_end` | every frame | 0 | `floor_manager` |
| `exp_buff` | every frame | 0 | none since 2026-12-30: it never hits; it keeps the buff state fresh for the prestige hold |
| `star_buff_over` (added 2026-12-27) | every frame | 0 | `target_upgrade` |
| `buff_bomb_recharge` | every frame | 0 | `buff_totem` |
| `starburst_buff`, `resource_panel` | every frame | 0 | records |
| `buff_zone_capture` | 1 s | 1 | records |
| `drone_pause`, `super_star_log` | 2 s | 2 | records, returns a hit |
| `bomb_rotation_full` (added 2026-12-31) | - | 30 | `bomb_basic_rotation_all` |
| `rainbow` | 2 s | 2 | records, returns a hit |
| `galactic_rainbow` (added 2026-12-28) | - | 0 | records, returns a hit when a floor starts |
| `stats_panel_closed` | 30 s | 30 | `stats_panel_open` |
| `challenge_ready` | 30 s | 30 | `challenge_claim` |
| `freebie_gauge` | 30 s | 10 | `freebies` |
| `lootbug_visible` | 15 s | 2 | `lootbug` |
| `founders_crate` | 180 s / 3000 s | 10 | `founders` |
| `notice_visible` | 300 s | 30 | `notices` |

PR 3 built the rows for the watchers that existed then: `stars`,
`floor_banner`, `sign_rotation`, `prestige_level`, `star_buff_start`,
`star_buff_end`, `exp_buff`, `buff_bomb_recharge`, `starburst_buff`,
`resource_panel`, `buff_zone_capture`, `drone_pause`, `super_star_log`,
`rainbow`, `stats_panel_closed`, `challenge_ready` and
`freebie_gauge`. `game_running`, `floor_look`, `level`, `lootbug_visible`,
`founders_crate` and `notice_visible` arrive with PRs 4 and 5. `stars` and
`floor_banner` have `needs_mine=False`; the other PR 3 watchers need the mine.

Details that matter:

- **Level and prestige.** Only `level` reads the digits and calls
  `run_tracker.note_level`, once per frame. `prestige_level` comes after it in the
  list, never parses, and compares `run_tracker.snapshot()` with the strategy's
  level; it returns nothing unless `prestige_gate.prestige_allowed()`. (The run
  tracker takes the median of three reads. Two readers on one frame would count a
  misread twice and could start a prestige.)
- **Every 5 s `level` does only** `parse_level`, `state.current_level` and
  `note_level`. `_record_xp` (metrics, HUD gold and gems, `note_xp`,
  `econ.note_floor`) stays at once per 60 s: the XP prestige rule works on the last
  12 readings and needs them to span minutes.
- **A failed level read** keeps the last level, which becomes `None` after 120 s
  without a good one. `mark_prestige` and a detected level drop set it to `None` at
  once. The 120 s also replaces the age limit `prestige_due` derives from
  the old 60 s `DETECT_LEVEL_INTERVAL_S`.
- **`stars`** keeps today's `_blocked()` test (stars off, paused, game not running)
  and the Starburst skip. Blocked means: no star sets, taps, rainbow hold or
  Grainbow, and tracks reset. Whenever it builds no set it clears only the
  catcher's last star set (used by the super-star logger); it never touches the
  rainbow time.
- **`rainbow`** judges `core.frames.recent(3)` directly. Fewer than three
  frames, a frame off the mine, or more than 3 s between the first and last
  leave the rainbow time unchanged; all three rainbow start or keep it running;
  otherwise it ends. Whenever at least one of the three frames is rainbow it
  returns a short hit text (`rainbow start` on the first all-rainbow frame,
  `rainbow burst` otherwise) and logs/saves a burst as before.
- **`lootbug_visible`** also hits on an open Buy dialog and on banked lootbugs, so
  it has `needs_mine=False`. No hit on a rainbow floor while a drone pause mode is
  set. After an exhausted Buy search the watcher ignores an open Buy dialog for
  60 s (`_BUY_DIALOG_SUPPRESS_S`), while a visible Lootbug still hits.
- **`founders_crate`** has `needs_mine=False` because a crate can fall over an open
  Buy dialog and cover its button. No hit while a full-screen menu is open (the
  test Lootbug uses, `_menu_open`). **`notice_visible`** also has
  `needs_mine=False`.
- **Founders guard:** the watcher and the `claim_founders` step call one function
  (crate found by colour and no full-screen menu); the step applies it to its own
  grab before every tap. The template fallback goes: it scores 0.5 to 0.66 on real
  crates, below its threshold.
- **Not watchers:** the Floor Auto guard and the stuck guard keep their threads
  (retry, back-off and boot ordering; recovery) but read `frames.latest`. The
  guard's default interval goes from 30 s to 5 s, since the check is now free; its
  back-off after a failed tap stays. The stuck guard also reports "no new frame for
  60 s" (not during an emulator restart), so a hung loop is not silent.
- **`is_game_running()`** no longer captures: it is the recorded fact, and `False`
  when the newest frame is older than 15 s. `force=True` still captures: the
  emulator restart wants an answer from a frame taken now.

## When a screenshot counts (owner 2026-12-22)

1. **A hit is as good as the check a workflow makes before it takes the lock.**
   No other screenshot is taken only to confirm it.
2. **It is not a check under the lock,** only because no lock was held. So after a
   hit there is one grab and then the tap. Never: hit, grab to confirm, lock, grab,
   tap. The engine takes the lock at the run's first tap and starts the run over if
   any other tap went out since its grab, so that one grab is as good as one made
   under the lock.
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
- **Every top-level run restarts the `every_s` clock,** whatever started it, so the Freebies
  safety net is 3 h after the last visit, as today.
- **While paused, a hit starts nothing** and starts no cooldown; watchers only
  record. A condition that still holds is seen again within `every_s` of the
  resume, and `floor_manager`, the target of every watcher that reports a change
  only once, is overdue by then and runs at once. (A Bomb Recharge seen during a
  pause is lost on purpose: a totem used later would be wasted.) Runs that were
  queued before the pause survive it, as today.
- **Priority stays `normal` for the four converted workers.** `urgent` makes bomb
  rotations with `yield_urgent` stop half-way; a queued feature or manual run
  then stays queued and starts again from step 1 after the urgent one, at
  most twice more and until its expiry, while a timer or watcher run's next
  interval does the rest. That is meant only for repeatable workflows such as
  the bomb rotation; do not set `yield_urgent` on a step that must not be
  repeated. It is meant for Grainbow. A normal triggered run is listed in
  `workflows_waiting` once an attempt came back busy or yielded to retry, as
  timer runs are, so a yielding feature pauses for it. Do not
  list every queued run there: mine holds, the overlay guard and the transmute
  hold read it too.
- **One lock rule.** The four steps use the engine's lock at the first tap, like
  every other step. A run that finds nothing then never stops the mine holds. **A
  step that saves something before its first tap calls `workflows.take_lock()`
  first** (the tap hook's code); `dismiss_notices` does, before `mark_attempted`,
  because a restarted run would otherwise skip the notice for good.
- **Lootbug and Founders do not know each other.** `_founders_due`,
  `recover_from_lootbug`, `founders_followup_pending`,
  `LOOTBUG_FOUNDERS_LOOKAHEAD_S` and `LOOTBUG_TRIGGER_FOUNDERS_ON_BUY_FAILURE` go.
  The Buy search is bounded (about 15 s); then a waiting `founders` run gets its
  turn, and the open dialog is a new hit for `lootbug_visible`.
- **Switching a running workflow off on the dashboard cancels it** at its next step
  or wait. That replaces the cancel the master switch did, and what the workers'
  toggles do. It is set in `toggle_wf` (plain and strategy-owned switches), only
  when that workflow is the running top-level one, and cleared at the top of every
  scheduler tick. A strategy
  change (`apply_policy_switch`) never cancels, so a preset change cannot cut a
  prestige short.
- **`floor_manager` switched off** also stops its watchers. This replaces the rule of
  2026-12-12 that a watcher starts it whatever its switch says. (It is on.)
- **`inactive` was removed on 2026-12-23** (owner): a workflow with no triggers
  already means the same. The mentions below describe old saved files.
- **Old definitions** are translated when loaded, for `config/user_workflows.json`:
  `inactive` or the old `manual_only` gives no timer whatever `interval_s` says, otherwise
  `interval_s` and `interval_variance_pct` become an `every_s` entry, except that
  no timer is added when the shipped definition with the same slug has watcher
  triggers and no timer; `display` is dropped. Then the watcher triggers of the
  shipped definition are added. If there are any, `inactive` and `enabled_default`
  are taken from the shipped definition too: its watcher starts it today whatever
  those two say. A saved collection missing `founders`, `lootbug`, `freebies` or
  `notices` gets those shipped worker definitions restored at load with one
  warning, while a saved definition for the slug is kept. The shipped definitions
  are converted by hand, and the editor saves the new form.
- **Hit record:** `_note_hit` counts for every workflow, and the four steps call it.
  Gem statistics follow the `freebies` switch, as they follow the toggle today.

Not workflows: stars, mine holds and the Transmuter pulse (real time), the Floor
Auto guard, and recovery (overlay guard, stuck guard, emulator restart). Smart
Craft and the item rules stay as they are for now.

### Saved choices

- On/off is stored in `temp/workflow_auto.json`, as for every workflow today. A
  worker without an entry there takes its saved startup setting
  (`freebies_enabled`, `lootbug_enabled`, `FOUNDERS_ENABLED`, `NOTICES_ENABLED`)
  once. A dashboard switch then survives a restart, which it does not today.
- `buff_totem`, `stats_panel_open` and `challenge_claim` become on by default, lose
  `inactive`, and get **only** their watcher trigger: their watchers start them today
  whatever their switch says. A timer would use a Chaos Totem every 10 minutes.
  `prestige` stays a helper with `triggers: []`.
- A saved `workflows_enabled: false` makes the bot start paused, and auto-resume does
  not end that pause until the first manual resume. It is the one retired key that
  is still read.
- Settings that lose their meaning are removed everywhere (defaults, validation,
  API, UI); saved values of them are ignored without a warning. Before each deploy
  the automator copies `config/user_settings.json`, `config/user_workflows.json` and
  `temp/workflow_auto.json`, so a rollback is complete.

## Dashboard

As built first; since 2027-01-01 the page has three lists and a sheet per row
([PROJECT_CONTEXT.md](PROJECT_CONTEXT.md), "Dashboard Layout and Live Settings").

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
  the server (`trigger_text`), so it cannot disagree with what the bot does. It
  joins multiple watcher/timer phrases with commas and one final "or".
- "last" and "today" use the existing hit record (`_note_hit`), for every row.
- Stars is a row of the same list, fed by its own state.
- Rows with triggers and Stars use one fixed order: on rows first,
  then off rows, saved order within each group. The order is computed at page
  load, when the Workflows tab opens, or when row membership changes. Running
  and queued only change the badge and border; state updates do not reorder
  or replace the list while a pointer is down on it or for 400 ms after the
  last tracked pointer lifts, with page-hidden, window-blur and tab-change
  resets plus a 10 s event-free watchdog. Rows without triggers
  fold under "On demand"; a helper with triggers stays in the list.
  The fold uses the shared card toggle, starts closed and remembers its state.
- Home keeps status, Strategy, Run settings, Pause and the game screen, and gains
  one line: what runs now, what is next, and warnings (capture or input on its
  fallback, no new frame). It also reports offline and waiting-for-bot states;
  the old hero subtitle is gone.
- Watchers are diagnostics: one folded list under More (last hit, age, cost).
- The workflow editor gets a Triggers field: a watcher from the list, or a time.
  Save keeps all shipped definitions unchanged through validation, including
  every condition kind, star floor mode and the bomb count `"excess"` value.
- The Workflows master switch is gone. Pause stops everything.

## Build plan

Reviewed against the code by Fable on 2026-12-22; both rounds are worked in.

One pull request into `main` each. **Every pull request removes what it
replaces**; there is no clean-up stage at the end.

| PR | Content | Needs | State |
|---|---|---| --- |
| 0 | `runtime` into `main` (14 commits already live, with the gRPC retry) | - | merged 2026-12-22 (#135) |
| 1 | **Frame loop.** `core/frames.py`, `features/watch_loop.py`. The burst worker, `STAR_STREAM_MODE` and shadow mode go; what is left of `star_catcher.py` and `star_stream.py` becomes `features/stars.py`. `tools/shadow_compare.py` goes, `tools/replay.py` is updated. Only the source of frames changes: capture and publish always run, while stars, the floor offers and `watchers.tick` keep today's gating and rates. **Built 2026-12-22 (simulated tests only).** | 0 | merged 2026-12-22 (#136), live |
| 2 | **Triggers in the engine.** Definitions, translation, validation, switch meaning, cancel, start paused, `take_lock`, hit record, master switch removed, the editor field. The existing watchers start workflows through their `triggers` | 0 | merged 2026-12-22 (#137), live |
| 3 | **Watch list.** The new `Watcher`, `features/watch_list.py`, `check(frame)` for every existing watcher, the new gating. **Built 2026-12-22 (simulated tests only).** | 1, 2 | merged 2026-12-22 (#138), live |
| 4 | **Facts.** Level, floor and game running as watchers; Floor Auto, stuck guard, items and the notices test read `frames.latest`. Their threads, slot lists, age settings and `get_latest_cached_screen` go. **Built 2026-12-22 (simulated tests only).** | 3 | merged 2026-12-22 (#140), live |
| 5 | **Workers to workflows.** Founders, Lootbug, Freebies, Notices, one commit each. **Built 2026-12-22 (simulated tests only).** | 3 (merged after 4) | merged 2026-12-22 (#139), live |
| 6 | **Dashboard list** and the Home line. **Built 2026-12-22 (simulated tests and dashboard preview only).** | 5 | merged 2026-12-22 (#141), live |
| 7 | **Audit follow-ups.** Inactive definitions skipped, watcher hit record, three-low level-drop guard, rate-limited watcher errors, editor step labels and condition fields, keyboard card headers, queued helpers, one preview run, removed dead names and old Freebies settings, and documentation corrections. **Built 2026-12-22 (simulated tests and dashboard preview only).** | 6 | merged 2026-12-22 (#142), live |

PRs 1 and 2 can be built at the same time, and so can 4 and 5. Until PR 6 the
dashboard must stay usable: PR 2 removes the master button, PR 5 removes a worker's
tile when its row appears in the workflow list.

**Deploys** (by the automator, `obelisk-bot restart`): after PRs 1, 2, 4 and 6.
Each deploy rebases `runtime` onto `main` (runtime carries its own commits, so
it is not a fast-forward), pushes it with `--force-with-lease` and restarts;
rollback is the previous commit and the copied files. PRs 1 and 2 are deployed
apart, so a star regression and a workflow regression cannot be confused.

### Notes for PR 1

- The loop has one consumer, `stars.on_frame(frame)`: today's `step()` after its
  capture (push, floor offers, tap checks, hold, `watchers.tick`, taps). PR 3
  replaces that call with the watch list.
- The loop calls `action_hold.expire()` on every pass, also after a failed capture.
  On a failed capture (any error up to the finished frame) or an emulator restart it
  calls `stars.on_frame(None)`: `stars` ends a hold and resets its buffer, tracks
  and `frame_ts` at once, with status "no screenshot" / "emulator restarting".
  `stars` also resets when the previous frame is more than 1 s older than this
  one, and on an error. Otherwise a rainbow hold could keep the action lock.
- After a failed capture the next one starts 2 s later, as today.
- Kept: the slot name `star_stream_scr`, the `state.star_catcher_*` fields, the
  `star_catcher_toggle` command and the `star_catcher` state block. Removed:
  `STAR_STREAM_MODE`, `STAR_CATCHER_SETTLE_S` and the old `grainbow` watcher.
  `STAR_CATCHER_INTERVAL_S` stays as the watcher tick until PR 3.
- `SCREENSHOT_VIEWER_FILES` changes in PR 5, when the last worker slot goes.
- Built 2026-12-22 on branch `frame-loop/1-loop`: all notes above hold. The
  rainbow hold asks for the faster frame with `watch_loop.hurry()`; the
  `grainbow` watcher was removed. Tests: `tests/test_frames.py`,
  `tests/test_watch_loop.py`, `tests/test_stars.py` replace
  `tests/test_star_stream.py` and `tests/test_star_catcher.py`; the grainbow
  watcher test in `tests/test_drone_pause.py` went with the watcher. No live
  run yet.

### Notes for PR 2

- `Watcher` loses `trigger`, `priority`, `expires_s` and `cooldown_s`. On a hit the
  host calls `workflows.on_watcher_hit(name, hit)`, which applies the switch, pause
  and cooldown rules and calls `queue_run`. The values move unchanged:

| Watcher | Workflow | Priority | Expires | Cooldown |
|---|---|---|---|---|
| `star_buff_start`, `star_buff_end` | `floor_manager` | urgent | 60 s | 30 s |
| `prestige_level` | `auto_prestige` | urgent | 60 s | 45 s |
| `buff_bomb_recharge` | `buff_totem` | urgent | 45 s | 30 s |
| `stats_panel_closed` | `stats_panel_open` | normal | default | 120 s |
| `challenge_ready` | `challenge_claim` | normal | default | 600 s |

- The sign rotation kept its own `queue_run` until PR 3; PR 3 makes it a
  `floor_manager` trigger (urgent, 60 s, cooldown default 15 s).
  `freebie_gauge` keeps `freebies.request_visit` until PR 5; its old watcher
  cooldown is now checked inside `request_visit`
  (`FREEBIES_CHECK_INTERVAL_S_FIRST`).
- The switch is `_wf_auto_enabled`: the strategy for the six policy workflows, fail
  closed. Both prestige gates stay as they are, the one in `queue_run` for
  `auto_prestige` and the one in `_run_workflow` for `prestige`. Removing the master
  test must not touch them.
- Why a translated old definition takes the shipped watcher triggers: the old form had
  no place for them, and a user file replaces the shipped definitions whole.
- `config/validation.py` checks only the shape of `triggers`. The engine checks the
  watcher names when it loads, reloads or saves through `/api/config/workflows/full`,
  against a plain tuple of names in `features/watchers.py` (from PR 3: the watch
  list). The editor gets its list from the engine.
- A run that started (not `busy`, `no_game`, `paused` or `off`) sets the next timer
  time; an `off` run clears it.
- Start paused: `bot_app` dispatches `automation_pause` and sets a hold flag;
  `auto_resume.due()` returns nothing while it is set and `status()` reports no
  countdown; any resume command clears it, including a pause toggle to running.
- Queue entries carry an explicit `origin` (`watcher`/`feature`/`manual`). Auto is
  checked again once `_run_top` is set for timer and watcher runs; an off run is
  dropped with one log line. A click or feature `queue_run` merged into a watcher
  entry becomes explicit and still runs. Normal triggered runs enter
  `workflows_waiting` only after an attempt returned busy.
- The lateness record applies to every timer run (it was tied to `display`).
- `trigger_text` comes with PR 6, its only user.

### Notes for PR 3

- Built 2026-12-22 on branch `frame-loop/3-watch-list`, based on merged PR #137
  (`fork/main` `b261f83d`). `features/watch_list.py` is the one table in run order:
  `stars`, `floor_banner`, `sign_rotation`, `prestige_level`, `star_buff_start`,
  `star_buff_end`, `exp_buff`, `buff_bomb_recharge`, `starburst_buff`,
  `resource_panel`, `buff_zone_capture`, `drone_pause`, `super_star_log`,
  `rainbow`, `stats_panel_closed`, `challenge_ready`, `freebie_gauge`.
  `stars` and `floor_banner` have `needs_mine=False`; the rest need the mine.
- `features/watchers.py` has the new `Watcher` (`check`, `every_s`, `needs_mine`,
  `says`, optional `on_gap`) and `run(watchers, frame, now=None)`. `register`,
  `unregister`, `registered`, `get`, `tick`, `act`, `fast`, `observe_only`,
  `fired`, `error_log` and the old trigger fields are gone. The `watchers.NAMES`
  shim is removed; callers use `watch_list.names()` and `watch_list.watchers()`.
  A hit calls `workflows.on_watcher_hit(name, hit)`;
  errors (at most once a minute per watcher, with the latest error and how
  many were not logged since the last line) and slow checks (>150 ms, at most
  once a minute per watcher) carry the watcher name.
- `stars` is a watcher with `check(frame)` and `on_gap()`; the old
  `stars.on_frame` name and `stars.register_watchers()` are gone. Off the mine
  its check still pushes the frame to the stream, ends tracks, records status
  and runs the hold/audit steps that need to happen, while taps, colour masks
  and audits stay mine-only. `catcher.clear_last()` clears only the remembered
  star set when no set is built and on reset; the `rainbow` watcher owns the
  rainbow time from the last three published frames. `floors.offer_hud_frame` became
  `floors.sign_rotation_check(frame)`; `floor_manager` gets a `sign_rotation`
  trigger (urgent, `expires_s` 60 s, default cooldown 15 s).
- Retired settings: `STAR_CATCHER_INTERVAL_S` (the loop period is fixed at
  `watch_loop.PERIOD_S`, now reported as the Stars tile's `interval_s`) and
  `FREEBIES_GAUGE_EVERY_S` (the `freebie_gauge` watcher runs every 10 s) are
  both in `settings_migration.RETIRED`, so saved values drop cleanly. The old
  `register_watcher` hooks were removed from challenges, detect_level, buff_zone,
  freebies and resource_panel.
- Ordering: the old per-frame order was `stars` (push, floor banner, sign
  rotation, then star tracks, taps and hold) followed by the old watcher
  registrations (`super_star_log`, `rainbow` (then `rainbow_burst_log`), `drone_pause`,
  `star_buff_end`, buff-zone watchers, `challenges`, `detect_level`,
  `resource_panel`, on their old cadences). `stars` still runs before
  `drone_pause` and `starburst_buff`, so it sees the previous frame's mode and
  buff state. `floor_banner` still runs before `sign_rotation`, because the
  sign watcher reads the floor the banner watcher just recorded. The visible
  shifts are that `floor_banner` and `sign_rotation` now run after the star
  check on the same Frame (so any workflow queueing happens after that frame's
  star taps) and `prestige_level` runs before the buff-zone watchers. Every
  watcher reads only the current immutable Frame or state recorded earlier;
  the super-star logger still reads the set `stars` records before it; the
  `rainbow` watcher judges the three newest published frames.
- Temporary until PR 5: `_freebie_gauge` in `features/watch_list.py` calls
  `freebies.gauge_detect` and, on a hit, `freebies.request_visit` directly,
  because the freebies workflow does not exist yet. `request_visit` keeps the
  `FREEBIES_CHECK_INTERVAL_S_FIRST` cooldown.
- Tests: `tests/test_watchers.py` rewritten for the host; new
  `tests/test_watch_list.py` for the table and gating; updated
  `tests/test_frames.py`, `tests/test_watch_loop.py`, `tests/test_stars.py`,
  `tests/test_autoplay.py`, `tests/test_drone_pause.py`,
  `tests/test_sign_rotation.py`,
  `tests/test_challenges.py`, `tests/test_stats_panel.py`,
  `tests/test_resource_panel.py`, `tests/test_detect_floor.py`,
  `tests/test_prestige_safety.py`, `tests/test_buff_zone.py`,
  `tests/test_freebies.py`, `tests/test_settings_migration.py`,
  `tests/test_settings_patch_api.py` and `tests/test_dashboard_editors.cjs`.
  Detector tests build Frames with `tests.frame_helpers.make_frame`.
  Simulated only; no live device or bot run.

### Notes for PR 4

- Built 2026-12-22 on branch `frame-loop/4-facts`, stacked on PR 3
  (`fork/frame-loop/3-watch-list`). The watch list gains `game_running`
  (`core.game_state.check`, every 1.5 s, `needs_mine=False`), `floor_look`
  (`detect_floor.floor_look`, every 1 s) and `level`
  (`detect_level.level_detect`, every 5 s), all before the existing rows in
  this order: `game_running`, `stars`, `floor_banner`, `sign_rotation`,
  `floor_look`, `level`, `prestige_level`, then the rest.
- `game_running` is the only row that runs while the recorded game state is
  not running; every other row gets its `on_gap` hook instead. A miss while
  running is tolerated for 45 s, a hit clears the miss, and
  `is_game_running()` reads the recorded fact (False when the newest Frame is
  older than 15 s or during an emulator restart). `force=True` still captures
  a fresh `game_scr` for the emulator restart.
- `detect_level` keeps its digit templates loaded at startup and has no
  thread; `level_detect(frame)` reads the HUD every 5 s, publishes
  `state.current_level` and feeds `run_tracker.note_level` once, keeping the
  60 s XP metrics sample and the 120 s stale limit. `prestige_level` runs
  after it on the same Frame and never parses digits. `detect_floor` has no
  thread; `floor_look(frame)` keeps the old interval internally and publishes
  pending learning samples.
- Floor Auto (`features/floor_auto.py`) reads `frames.latest(max_age=interval)`
  every `FLOOR_AUTO_CHECK_INTERVAL_S` (now 5 s instead of 30 s) and no longer
  captures a fallback when no frame exists (`unknown (no frame)`). After
  `wake()` it waits for a frame captured after the wake with
  `frames.wait_after(wake time)`: a frame from before the wake may show the
  old floor. The fresh-frame confirm-and-tap still captures in `floor_auto_scr`.
- The stuck guard monitor reads `frames.latest(max_age=CHECK_S * 2)`; with no
  fresh frame for 60 s it logs one `[STUCK] no new frame for 60 s` warning,
  resets during an emulator restart and re-arms on a fresh frame. Items'
  Level Capped check reads `frames.latest(max_age=120 s)` and treats no frame
  as capped. The notices Test detection endpoint reads the newest frame
  within `NOTICES_SCREEN_REUSE_AGE_S` and returns 503 while waiting for one,
  never capturing a `notices_test_scr` fallback.
- Retired settings (`RETIRED` in `config/settings_migration.py`):
  `RUNNING_CHECK_CACHE_AGE_S`, `RUNNING_ACCEPT_SLOTS`,
  `DETECT_LEVEL_INTERVAL_S`, `DETECT_LEVEL_CACHE_MAX_AGE_S`,
  `DETECT_LEVEL_OWN_SCREEN_SLOT`, `DETECT_LEVEL_ACCEPT_SLOTS`,
  `DETECT_FLOOR_CACHE_MAX_AGE_S` and `DETECT_FLOOR_ACCEPT_SLOTS`, plus the
  `get_latest_cached_screen` helper and slot ranking in
  `core/screen_cache.py`. `NOTICES_SCREEN_REUSE_AGE_S` stays as the notices
  test frame age limit, and the unconverted Founders, Lootbug, Freebies and
  Notices workers keep their own slots and threads until PR 5.
- Tests: updated the level, floor, game-state, watch-list, floor-auto,
  stuck-guard, items, notices, screen-cache, screenshot-consumer, settings
  migration, autoplay, stars and replay modules, and added
  `tests/test_bot_app_startup.py` (feature startup hooks still arm without
  the removed worker threads). Simulated only; no live device or bot run.

### Note for PR 5

- After a claim, the urgent bomb rotation runs before a pending Lootbug Buy. That is
  accepted: today the same case is a race between two threads.

**Checks for every PR:** named tests of the modules it touches, new tests for the
rules above that it implements, `tools/replay.py` where a detector moved, CI on
the exact head, one Sonnet review, one crq pass. `docs/` is updated in the same
PR.

**Checks after each deploy**, against the day before: star catch rate from the tap
checks in the log, frame spacing (median and p95), Lootbug, Founders, Freebies
and Notices counts, errors per hour, and no `[STUCK]` or "no new frame" line.
