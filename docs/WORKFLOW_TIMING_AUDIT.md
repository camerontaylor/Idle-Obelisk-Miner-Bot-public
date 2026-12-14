# Workflow timing audit (2026-12-14)

Owner request: after the event-collect resource delay went from 8 s to 3 s,
audit every workflow for delays that are longer than the game needs. This note
records what was measured, what changed, and what is still a fixed wait on
purpose.

## What was measured

Source: `bot.log` on saturn (the live bot), 3.3 MB, 3 812 `[WF]` lines,
sampled 2026-12-14. Timing comes from the engine's own run and step lines; it
is what the bot spent, not an estimate.

| Workflow (median run) | Time |
| --- | --- |
| `prestige` | 61 s |
| `contracts_buy` | 32.5 s |
| `craft_and_buy` | 28 s |
| `event_collect` (129 runs) | 8 s |
| `bomb_gem_chain` | 6 s |
| `floor_manager` | ~0 s |

Input counts in the same window: 1 074 scrolls, 997 click-template hits,
378 `buy_rows` taps, 106 swipes, 67 `wait` steps. Runs started and completed in
pairs; only 5 postponements.

Pattern: almost all slack sat after a navigation tap. A fixed `sleep_after` of
0.4-1.5 s (or a hard-coded `sleep(0.8)` in `features/`) covered the worst case
the game ever took, while a fresh frame costs about 6-40 ms over gRPC
(docs/GRPC_MODE.md) and the page is usually drawn well before the old sleep
ended. The menu/close, page-open, floor-panel and auto-fire waits were therefore
waiting on a template that was already on screen; the list-settling waits after
a purchase are not of that kind (see "What is still a fixed wait").

## The rule that was kept

A new wait may not make any step slower in the worst case, must never tap, and
must never fail a workflow. Every replaced wait kept its old duration as a
timeout:

```text
old: sleep(T) then read            worst case T + capture
new: poll every step until seen    worst case T + capture
```

`T` is the old fixed sleep, passed as the timeout. If the condition never
holds, the caller continues exactly as after the old sleep.

`poll_frames` ends on a deadline and shortens its last sleep to land on it, so
the wait is never *shorter* than `T` either. The first version floored the poll
count (`int(T / step)`), which ended a 0.6 s wait after 0.5 s and a 0.7 s wait
after 0.6 s; `PollFramesTests.test_the_wait_is_never_shorter_than_the_old_sleep`
pins the exact duration for six timeout/step pairs (review P3-a on PR #72).

Two conditions were corrected back to what the old code decided, because a new
positive signal can be *absent* on a good frame (review P3-b and P3-c on
PR #72):

- `close_floor_select` waits for the Floor Select title to go, not for the mine
  HUD to come back: a frame the HUD is not matched on used to send a second
  close tap to an already closed panel and report failure.
- `targets.check_page` ends its purchase poll only on a positive read (button
  dark, or the two-tap arm). An unreadable frame is no evidence of a purchase,
  so it keeps waiting to the old 1.0 s instead of counting the row as bought
  from the next sample.

## What changed

### `core/poll.py` (new)

`poll_frames(screen, predicate, timeout_s, step_s=0.1, sleep=time.sleep,
now=time.monotonic) -> (last_frame, matched)`

- Reads fresh frames through the caller's `screen()`; a failed capture is
  skipped, never replaced by an older frame.
- The number of polls is capped at `timeout_s / step_s` (floor) and the wall
  clock stops the loop before a sleep that would overrun `timeout_s`, so a slow
  capture cannot stretch the wait. A virtual clock (tools/replay.py, tests)
  ends on schedule too.
- Read only: it has no tap and no failure path.

### `settle` step field (engine + schema + editor)

`features/workflows.py` gained a per-step `settle` condition on `tap_roi`,
`tap_xy`, `swipe`, `click_template` and `click_rotating`:

- After the step's own taps, the engine polls the condition on fresh frames up
  to `settle_timeout_s` (default 1.0) and continues either way.
- Unlike `expect` it never re-taps and never fails the step, so it is safe on
  optional, non-verifiable taps. `expect` stays for taps that must be proven
  taken (it re-taps and can fail).
- `config/validation.py` accepts both keys on those five step types, rejects
  `changed` (a settle needs a condition), and rejects `use_prev_screenshot`
  inside the condition (it must look at frames after the tap).
- The WebUI editor renders it as a JSON condition field plus a timeout; blank
  values stay out of the saved step. See README "Available step types".

### Built-in definitions

`config/config_workflows.py` now uses the helper `_close_menu(note, timeout_s)`:
tap the shared X, then continue as soon as it is gone. All 17 "close a menu /
close the page" steps use it, with the old sleep (0.3-0.8 s) as the timeout. The
page-open steps (`_open_page`, Sell tile, Contracts tile) wait for the
destination page's own marker (`PAGE_MARKERS`: Craft All, Buy All, Sell All,
the Contracts Auto Complete label), not for the shared X - the X is on every
menu page, so it is visible on the page the tap started from too and did not
prove the tap was taken (CodeRabbit Major on PR #72, 2026-12-14). A marker must
be drawn on every visit: the first Contracts marker was the optional Complete
button and never matched in the live bot (2026-12-14 23:51), so
`BuiltInSettleTests.test_page_marker_matches_every_frame_of_its_page` now
scores every marker against every captured frame of its page.
`_menu_open` dropped its trailing 0.4 s: its `expect` already proves the tile is
visible.

`BuiltInSettleTests` pins that every built-in `settle` carries an explicit
`settle_timeout_s` and no `sleep_after`, so nobody can leave a step waiting on
the 1.0 s default where the old wait was longer.

### Code-level waits (`features/`)

All of these were fixed sleeps inside feature code that holds the action lock:

| Where | Old | Now |
| --- | --- | --- |
| `floors._manage_autofire` / `_farm_pulse`: bomb panel open | 1.0 s | poll `EXP_BOMB` |
| bomb slot confirmed after Auto | 3 x 0.8 s | poll the slot/Auto pair, same 2.4 s cap |
| auto-fire off confirm | 0.8 s | poll `AF_AUTO` (fallback: Stop gone) |
| switch-select waits | 0.7 / 0.6 s | poll `AF_AUTO` |
| panel close after a slot tap | 0.4 s | poll `BOMB_CLOSED` |
| `close_floor_select` | 0.8 s | poll the Floor Select title gone (the old condition) |
| `_open_panel` title | 1.2 s | poll the panel title |
| `_read_max_floor` close | 0.6 s | poll the mine HUD |
| `floor_auto` toggle re-read | 0.8 s | poll the toggle (lock held) |
| `actuators/floor` toggle confirm | 0.8 s | poll the toggle |
| `targets._open_page` tile / page row | 0.9 / 1.2 / 1.0 s | poll the tile / row |
| `targets.check_page` purchase | 1.0 s | poll button dark / two-tap arm (positive reads only) |
| `targets.move_to` tab, close, move | 0.8 / 0.5 / 1.5 s | poll the floor buttons / mine HUD |
| `ui_nav.back_to_mine` | 0.8 s | poll for the page change (0.15 s steps) |
| `workflows._verify_bomb_selected` | 0.4 s | 4 polls of 0.1 s |

A first pass also polled the `buy_rows`, `exp_gain`, `sell_surplus` and
`_upgrades_to_top` settles. That was dropped before merge: their tests pin the
exact frame sequence these helpers read, the polls consumed frames those tests
do not provide, and the "moved then stopped" signal for a scrolling row list
was not reliable enough to be worth the risk. They keep their fixed waits (see
below).

## What is still a fixed wait, and why

- Colours, animations and server answers with no template: `FARM_PULSE_ON_S`
  (auto-fire must be on for a moment), the HUD gold lag after a purchase
  (`wait` steps), prestige's post-tap holds, `tap_while_lit`'s interval.
- The `wait` step itself: a workflow author's explicit pause.
- The step helpers `buy_rows`, `exp_gain`, `sell_surplus` and `_upgrades_to_top`
  (2026-12-14, reverted from the first pass): their purchase and scroll settles
  stay fixed. The row list has no single template that means "settled", the
  frame-sequence tests pin how many frames each helper reads, and a wrong guess
  here re-taps a purchase or scrolls a list that was already in place. The
  `count_interval_s` swipe intervals inside `buy_rows` are in the same group:
  they bound how often a swipe is re-issued while the list comes to rest.

## How to verify

- `OBELISK_NO_DEVICE=1 python -B -m unittest tests.test_poll
  tests.test_workflow_engine tests.test_ui_nav tests.test_targets
  tests.test_floor_auto tests.test_floor_actuator tests.test_workflow_safety`
- `node --test tests/test_dashboard_workflow_conditions.cjs`
- Live: compare `[WF] run` / `[WF] step` timings and the new `[WF] settle: ...`
  lines in `bot.log` for a few hours. The settle line names the condition and
  the time it took, so a condition that is always wrong shows up as
  "not seen within T" instead of silently succeeding.
- Not verified in game: the gRPC frame cost after these changes, and whether
  the shared-X condition holds on every page the built-ins open. Both are
  visible in `[WF] settle` lines on a live run.
