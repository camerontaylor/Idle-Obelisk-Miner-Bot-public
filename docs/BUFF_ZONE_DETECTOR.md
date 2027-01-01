# Buff / star zone detector (design; built 2026-12-10)

Status: built on 2026-12-10 (`features/buff_zone.py`, watchers on the frame loop); the
Bomb Recharge template is still missing. The text below is the design as written. Screen is
900x1600 (emulator-5554, game v2.2.62). "Verified" means measured on a live frame
or fixture; "inference" means derived from docs or the wiki and not seen in game.

Goal: a rapid per-frame check of the left HUD block, fed by the frames the star
stream already captures, so the bot reacts to buff changes within one stream
period (about 0.43 s) without any extra screenshot.

## 1. Layout of the left block

The block is the column x 0-140 on the main mine screen (verified).

| Region (y, px) | Content |
| --- | --- |
| ~400-500 | Lootbug bank counter (gift icon and count). Not a buff. |
| ~520-560 | Star indicator box A: telescope icon plus zodiac glyph. Present only on a zodiac (star) floor. |
| ~538 (no box A) or ~585 (with box A) | Ore-filter box (bars and a dropdown arrow). The arrow collapses the panel: "V" open, ">" collapsed, and collapsed it hides the buff rows below. Watcher `stats_panel_closed` reopens it with one tap (workflow `stats_panel_open`, owner 2026-12-14). |
| below | Buff rows, pitch about 41 px. The whole column shifts about +45 px down when box A is present. |

Buff rows seen (up to 7-8 at once): game speed (green ">>", timer such as
"1d04h"), 2x ore income, 3x vein spawn, star generation (telescope with "2x"
badge), Auto-catch (gold star), other 2x/3x buffs, and one red-bomb row
("7 / All") whose meaning is unidentified. Timers read like 0:21 or 4:21. In-game
icon size is about 27 px, icon column x about 0-44.

Recognition:

- Star indicator (box A): existing template
  `workflows/hud/star_floor_telescope_tpl.png` (33x32), `floors.TELESCOPE_ROI`
  (0,480,140,620), threshold 0.85, exposed as `floors.on_star_floor(gray)`.
  Present when the score is at or above threshold, absent otherwise. On every
  fixture with the box it matches at one fixed position (12,524), so the
  detector can match a tiny ROI around that point (cheaper than the full ROI)
  and fall back to the full ROI only on a miss.
- Star generation buff: `floors.STAR_BUFF` template
  `workflows/hud/star_gen_buff_tpl.png` (30x19), thr 0.8. Its ROI today is
  (0,600,150,1000); a narrower strip x 0-50, y ~500-860 works and is about 4x
  cheaper.
- Bomb recharge buff (10x, grey bomb with blue lightning and a "10x" badge):
  no in-game crop exists yet. Wiki icons (32x32) match real frames only at
  0.68-0.84, so they are not usable as templates. A real crop must be captured
  (see tests below). Tracking this as an open fixture.
- Others (game speed, 2x ore, 3x vein, Auto-catch): not needed for the first
  version; the same mechanism can add them later by saving one 27 px crop each.

Existing fixtures showing the block: `tests/data/hud/star_gen_buff_active.png`,
`no_star_gen_buff.png`; `tests/data/catcher/star_*.png`, `still_*.png` (box
present); `tests/data/floors/mine_floor27_space.png` (box, gen buff 0:05,
Auto-catch 1:14); `tests/data/targets/mine_bombs_1029.png` (7 rows incl. the
red-bomb row). Scratch crops: `~/scratch/buffzone/` (cols.png, hud_pair.png,
hudstrip.png, tel_tpl.png, wiki icons in `icons/`).

Interpretation (please confirm, see open questions): "existing star amplifier
buff" is the star generation buff (`floors._star_buff_park`,
`star_buff_end_detect`), and "star indicator" is box A.

## 2. Hook point, cost and publication

Hook: the frame loop's frames (`features/watch_loop.py`), through
`watch_list.run(frame)` (PR 3; previously `stars.on_frame` and `watchers.tick`).
`core.frames.Frame` already
carries the full-frame gray and `floors.on_mine`; the detector reuses both and
takes no new screenshot. (The original design hooked `star_stream.step`; PR 1
removed that module and the burst worker.)
`features/watch_list.py` runs the due watchers on every Frame, each at its own
`every_s` (`stars` and `floor_banner` every frame, other watchers 1-30 s). The
old `STAR_CATCHER_INTERVAL_S` cadence and `fast_only` ticks are gone, as is the
old burst path in `star_catcher.check_once`.

Algorithm (per frame, only when `on_mine`):

1. Gate: take a subsampled copy of the icon strip (x 0-44, y ~500-860) and
   compare against the previous frame's copy. If unchanged (the normal case,
   since icons change a few times per minute) return the cached result. About
   3-5 us.
2. On change: run the template matches on the strip (star box, gen buff,
   bomb-recharge icon), about 0.2 ms each, and update a small state object with
   rising and falling edges and a timestamp.
3. A change that the timers cause (digits tick each second) will trip the gate
   about once a second per visible timer; mask the timer x range (x > 44) so
   only icons are compared.

Measured on neptune, single thread, microseconds per call (saturn will differ
but the ratios hold): full-frame cvtColor 214 (already paid by the stream);
crop (0,500,140,860) 3.4; gen-buff matchTemplate on the old 150x400 ROI 807, on
a 50x360 strip 214; telescope on its 140x140 ROI 207; 27x27 icon on the strip
221; gate 3-5. For comparison the stream's per-frame work is `_colour_mask`
1389, `on_mine` 508, `rainbow_burst` 1605, a full three-push set about 92.8 ms.
Worst case (change every frame) is about 0.7 ms, under 3 percent of the stream
cost; typical is 5 us.

Publication:

- `state.buff_zone = {"star_box": bool, "star_gen": bool, "bomb_recharge": bool,
  "since": {name: ts}, "checked": ts}` (plain dict, replaced atomically).
- `state.star_floor_active` stays owned by floors; the detector may refresh it.
- Watcher status: register one observe-only entry in `state.watcher_status` so
  the dashboard shows it with the other watchers.
- Log (`bot_log`) only on edges: "buff zone: bomb recharge ON/OFF", "star box
  ON/OFF", "star buff ON/OFF". Counters in the existing stream metrics:
  frames scanned, gate hits, matches run, edges.

## 3. Reactions

### (a) Bomb recharge buff detected: apply one item stack

Item: the Chaos Totem (`features/items.py`, `ITEMS["chaos_totem"]`, base
duration 150 s). Wiki (Items page, read 2026-12-10): Chaos Totem = Bomb Damage
3.00x and Bomb Recharge Rate 2.00x, 2:30 base duration. Another candidate in the
code is `charge_magnet` (instant); it is not a recharge item, so the Chaos Totem
is the only match (confirm, open question 1).

Applying: on the rising edge of `bomb_recharge`, queue
`items.use_items(["chaos_totem"], reserve=..., reason="bomb_recharge_buff",
cooldown_key=...)` through the same worker path the bomb rotation uses
(`_try_run_with_lock`). That path already:

- checks `state.automation_paused` and postpones instead of acting;
- takes `state.ingame_action_lock` non-blocking;
- opens the bag, skips an item whose green timer is already in its slot
  (`_run_uses`), selects the slot and presses Use (`_use_one`).

Time-critical wait: the buff lasts about 60 s (Elixir) or 120 s (lootbug gem
buff), so a busy lock must not drop the reaction. Use the lootbug pattern:
`_acquire_when_seen` and list the reaction in `state.workflows_waiting` so Smart
Craft yields; give up when the buff icon disappears.

One stack per buff instance: the detector keeps `handled_edge_ts`; the reaction
fires once per rising edge, and the items throttle (`_next_check`,
max(30, 0.9 x duration) = 135 s) is not applied to this reason, so a second
buff within 135 s still gets its totem. Using the same item while its buff runs
only adds duration, never strength (items.py docstring, verified 2026-11-25), so
a stray second use is harmless but wasteful. If the totem's own timer is already
green, skip (already covered).

Gate: `ITEMS_ENABLED` defaults to False in `config/settings.py`; I could not
confirm the live value on saturn (no ITEMS_ keys in the neptune copy of
`user_settings.json`). The new reaction needs its own switch (section 4) so it
works without turning on all item automation.

### (b) Star buff present but no star

Meaning assumed: the star generation buff runs but the character is not on a
star floor (box A absent). Proposed options, in order of preference:

1. Trigger the floor manager at once (urgent watcher trigger of
   `floor_manager`), so `floors._star_buff_park` moves to the deepest star
   floor now instead of at its next cycle (about 30 s). Reuses existing
   parking, hold and pause rules. Recommended.
2. Log only (observe-only), leaving the 30 s cycle in charge. Zero risk, small
   gain.
3. Direct floor change from the detector. Not recommended; it duplicates the
   floor manager and bypasses its locks.

The alternative reading, "a star object is on screen", belongs to the star
catcher, which already scans every frame; no detector change would be needed
(open question 2).

### (c) Do item and Elixir buffs multiply?

- Wiki, Stats page, General Principles (read 2026-12-10): "Stat bonuses from
  different menus are usually multiplicative", within one menu usually additive,
  with exceptions noted.
- Wiki, Stats page, Bomb Recharge Rate source list: Elixir Drone Buff (also from
  lootbugs), fueled Minotaur drone, Items: Chaos Totem, Epic Bomb Recharge Speed
  relic, bundles, Founder 1.1x, contracts, upgrades, Obelisk 35/68 rewards, ore
  modifiers. The Elixir/lootbug buff (Drones menu) and the Chaos Totem (Items
  menu) are listed as separate sources.
- Wiki, Items page: Chaos Totem 2.00x recharge; Lootbugs page: gem buff 10x
  bomb recharge, 2 minutes for 15 gems.

Conclusion (inference, not verified in game): they multiply, so the totem during
a 10x window gives 20x. The Elixir 10x (1 minute) and the lootbug gem 10x
(2 minutes) are probably the same buff and do not stack with each other
(inference). Verify once by reading the bomb recharge stat before and after a
totem during a 10x window. Tradeoff to flag: the totem lasts 150 s but the
buffs last 60-120 s, so 30-90 s are spent outside the window; it also adds
3x bomb damage for that time (a side effect that may matter for floor and bomb
rules).

## 4. Settings, tests, risks, open questions

Settings (all in `config/registry.py` with validation in
`config/validation.py` and hints in `web/static/js/dashboard-settings.js`; WebUI
fields required by project rules):

| Name | Default | Notes |
| --- | --- | --- |
| `BUFF_ZONE_MODE` | `"observe"` | `off` / `observe` / `act`. Observe publishes state and logs only. |
| `BUFF_ZONE_BOMB_ITEM` | `False` | Reaction (a). Independent of `ITEMS_ENABLED`. |
| `BUFF_ZONE_STAR_PARK` | `True` | Reaction (b) option 1, only effective in `act`. |
| `BUFF_ZONE_GATE_THRESHOLD` | 4 | Mean abs diff that counts as an icon change. |
| `BUFF_ZONE_BOMB_WAIT_S` | 20 | Max wait for the lock after a rising edge. |

`LIVE_KEYS`: allowed only if every use reads `s.KEY` at call time inside a
function; `tests/test_settings_patch_api.py` checks this. Otherwise restart.

Tests (named files only): `tests/test_buff_zone.py` (gate, edges, once per
rising edge, no action when paused, lock-busy wait and give-up, state fields),
plus `tests/test_stars.py` and the star-buff watcher tests in
`tests/test_autoplay.py` for regression, and `tests/test_items.py` for the
reaction path. Fixtures to capture (read-only
screenshots): a frame with the 10x bomb recharge buff (and one with the totem
buff running), a frame with box A plus the gen buff, a frame with the gen buff
but no box A, and a frame with none. Crop the 27 px bomb recharge icon into
`workflows/hud/` as a template once seen.

Risks:

- The bomb icon template may be wrong because no real crop exists; ship in
  `observe` first and compare logs with the Elixir events.
- Row shift when box A appears moves icons by 45 px; match in the strip rather
  than at fixed rows, and re-baseline the gate when box A flips.
- The gate could mask a real change if timers overlap icons; the x > 44 mask
  addresses it.
- A reaction opening the bag steals taps from other features; the lock and
  pause handling above cover this, but the bag open must not run while a mine
  hold is active.
- Totem 3x bomb damage side effect (section 3c).
- Fires on stale frames: check frame age as the stream already does.

Open questions for the owner:

1. Is the item the Chaos Totem (2x recharge, also 3x bomb damage, 150 s) and
   should totems be spent only on 10x windows? Is `ITEMS_ENABLED` on at saturn?
2. By "no star" do you mean not on a star floor (box A absent), or no star
   object on screen? Reaction (b) assumes the former.
3. Should reaction (b) trigger the floor manager (option 1) or only log?
4. What is the red-bomb "7 / All" row in the buff column?
5. May I capture a 10x recharge frame once an Elixir or lootbug buff fires, to
   cut the template (read-only screenshots)?
6. Verify multiplication in game (stat before and after) before the totem
   reaction is trusted?

Wiki sources (shminer.miraheze.org, read 2026-12-10): Items, Stats, Lootbugs,
Drones, Bombs pages. Code references: `features/watch_loop.py`,
`features/stars.py`, `core/frames.py`, `features/floors.py`, `features/items.py`,
`features/watchers.py`, `features/lootbug.py`, `features/action_hold.py`.

## Review and revised design (2026-12-10, Opus review; supersedes the sections above where they differ)

An independent review checked the design against the code and re-measured the
timings (578 frames, neptune, one thread; within 2% of the figures above). The
detection is sound and cheap; the wiring is replaced as follows.

Facts checked after the review (live checkout, 2026-12-10 22:30):
`STAR_STREAM_MODE` was `on` on saturn (since removed by PR 1; the frame loop
now always runs); `ITEMS_ENABLED` is not set locally, so
the default `False` applies (`config/settings.py:237`); the Chaos Totem key is
`chaos_totem` (`features/items.py:72`, 150 s).

### Revised design

1. **Watchers, not a new hook.** `buff_bomb_recharge` and `star_buff_start` are
   rows in `features/watch_list.py` next to `star_buff_end` (PR 3).
   `watch_list.run(frame)` runs them on the frame loop's frames; status,
   workflow triggers and error isolation come from `features/watchers.py` and
   the workflow's `triggers` in `config/config_workflows.py`.
   Latency stays at the frame or the watcher's `every_s`, small against the
   several seconds of taps the reaction needs.
2. **React by queueing a workflow.** New inactive helper workflow
   `buff_totem` with one step `{'type': 'use_items', 'items': 'chaos_totem'}`,
   fired with `workflows.queue_run(trigger="buff_totem", priority="urgent",
   expires_s=<buff window>)` (`features/workflows.py:3317-3355`). That already
   waits through a busy lock, honours pause, coalesces duplicates and lists the
   slug in `workflows_waiting(_urgent)` so a yielding feature pauses (Grainbow uses the
   same pattern). The frame loop only queues; nothing
   blocks it (the lootbug `_acquire_when_seen` wait would freeze the stream).
   Code changes this needs: the step must run with `ITEMS_ENABLED` off
   (`workflows.py:664-665`) and must bypass the per-item throttle, because
   `use_items` always filters on `_due()` and a use sets `_next_check` +135 s
   (`items.py:395, 415-416`); add `ignore_items_enabled` / `ignore_throttle`
   step flags. (The earlier `_try_run_with_lock` route cannot use a chosen item
   and does not wait; dropped.)
3. **No change gate.** The column is drawn over the live mine (rocks, stars,
   bombs), so "unchanged" is not the normal case, and the three matches cost
   ~0.4 ms per 430 ms frame (~0.1% of a core). Gate, re-baseline and
   `BUFF_ZONE_GATE_THRESHOLD` are cut.
4. **ROIs.** (Since 2027-01-02 every reader of the column ends at
   `config/screens.py` `BUFF_COLUMN_BOTTOM`, 1180: 12 rows reach y 1070.)
   Gen buff: x 10-48, y 500-1000 (always at x 14; tops seen 614-772,
   rows 7-8 reach ~873); 193 us, cheaper than the old strip. Telescope: 48x49
   ROI at (12,524) (27 us), full ROI as fallback.
5. **Skip unneeded work.** Telescope match only while the gen buff is present;
   bomb-recharge match only when its reaction is enabled; share one
   `star_buff(gray)` result per frame with `star_buff_end_detect`
   (`floors.py:1603`).
6. **Star reaction on the rising edge only.** Trigger `floor_manager`
   urgently on the gen buff's rising edge while `not floors.buff_parked()`,
   `cooldown_s=30`, mirroring `star_buff_end`. A level trigger ("buff and no
   box") would refire for hours (below floor 19, `target_hold`, leveling mode,
   travel). The detector never writes `state.star_floor_active`.
7. **Debounce.** A falling edge needs N consecutive misses (notice banners hide
   the column; `floors.py:1594, 1628-1631`). On start/unpause with a buff
   already running, do not react (age unknown).
8. **Only when charges can be used.** React to the recharge buff only while
   bombs are on auto-fire or below the cap; at the cap (~1061) a totem adds
   nothing.
9. **Settings: one.** `BUFF_ZONE_MODE` off / observe / act (default observe).
   `BOMB_WAIT_S` becomes `expires_s`; `STAR_PARK` folds into the mode.
10. Cut: `state.buff_zone` publisher (use the watcher status), the custom lock
    wait, option 3 of 3b, the extra `check_once` call.

### Still to capture / decide

- A real 10x Bomb Recharge frame for the template, plus negatives: the Chaos
  Totem's own buff row (if item buffs show in the column), "2x" badges and the
  red-bomb "7 / All" row, so the detector cannot react to its own totem.
- Tests: `tests/test_buff_zone.py` also covers "buff already active at start"
  and a one-frame occlusion.
- Whether lootbug "Buy Checked" buys a recharge buff itself (that event could
  queue the totem without vision).

### Built 2026-12-10 (local commits, not yet deployed)

Implemented as the owner decisions of 2026-12-10 specify (see the changelog
entry for the file list): `features/buff_zone.py`, the `fast` watcher flag and
`tick(fast_only=True)` on every frame loop frame, a faster debounced
`star_buff_end` (4 misses over 1.5 s), the `star_buff_start` watcher
(urgent `floor_manager`, cooldown 30 s, not when already parked, baseline so a
buff active at start causes nothing), zodiac box confirmation (`[BUFFZONE]`
log at the rise, "box seen N s after", `MISMATCH` after 45 s without it,
`state.buff_zone`), the `buff_totem` workflow with bomb counts before and 20 s
after, `use_items` step flags, and `BUFF_ZONE_MODE` (default act).

- The "7 / All" row is the lootbug bank counter, already detected by
  `features/lootbug.py` (template score 0.93); no new detector.
- Still missing: the Bomb Recharge icon template and its negatives. The
  reaction is inert without `images/workflows/hud/bomb_recharge_buff_tpl.png`;
  while it is missing the capture watcher saves `column_*.png` and `full_*.jpg`
  to `temp/buffzone/` on every change of the buff rows (min 20 s apart, at most
  300 saves, 150 MB, full frames as JPEG). Cut the template from a frame that shows the 10x recharge
  icon, then check it against the negatives. The Chaos Totem row is the thing
  to rule out (the totem already running is also never reused by use_items).
- Unverified live: edge timing on saturn, the totem use with ITEMS_ENABLED off,
  and whether the totem multiplies the Elixir recharge (the bomb counts in
  `[BUFFZONE]` log lines and the `bombs_buffzone_*` metrics answer that).

### 3x Super Star buff (owner 2026-12-11)

The star buff means "telescope 2x OR 3x Super Star". `floors.star_buff(gray)`
is `telescope_buff(gray) or super_star_buff(gray)`; every consumer (the
`star_buff_start` watcher and its debounced `Edge`, the fast
`star_buff_end_detect`, `_star_buff_park`, `manage_star_floor`) goes through it,
so star chasing and star-floor parking run while either icon shows and stop
only when both are absent (same debounce: rise 2 frames, fall 4 misses over
1.5 s).

- Template: `floors.SUPER_STAR_BUFF` = `images/workflows/hud/super_star_buff_tpl.png`
  (ROI and threshold 0.8 as the telescope buff). The file is not in the
  repository yet because no saved frame showed the icon (checked
  `temp/buffzone/` on saturn and the fixtures). Until it exists the super star
  counts as absent, `[FLOORS] super star buff template missing` is logged once,
  and the telescope behaviour is unchanged.
- Capture: `buff_zone.capture_detect` keeps saving `column_*.png` and
  `full_*.jpg` to `temp/buffzone/` (act mode too) while this template or the
  recharge template is missing; a new buff row changes the row signature, so the
  first frame with the super star row is saved. Cut the 3x icon from it, check it
  against the telescope, auto-catch and other rows (see the recharge cut), then
  commit the PNG.

## Starburst drone buff (owner 2026-12-18, built)

The Starburst drone fuel (green-gold spinning top, Drones -> Suits) catches
stars by itself (super stars too), so the bot's star logic is redundant while
it runs. (The auto-catch challenge that was the second reason for the skip is
done, owner 2026-12-24; the redundancy alone keeps the rule.)
`floors.starburst_buff` matches `images/workflows/hud/starburst_buff_tpl.png`
(ROI 0-80 x 500-1180, threshold 0.8; the timer digits score up to 0.72, so the
ROI stops at x 80). The fast watcher `starburst_buff` (`buff_zone.starburst_detect`,
mine frames only, the usual Edge debounce) keeps `state.starburst_buff_on`;
`buff_zone.skip_stars()` (mode act and the buff on) makes `stars.check`
push frames with `stars=False` (no star buffer, targets, tracks or taps); the
old burst worker is gone. Frame capture, the floor/level readers, the rainbow
check and the watchers keep running. Observe mode logs the buff but keeps the
star logic.
