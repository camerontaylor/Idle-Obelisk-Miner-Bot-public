# Upgrade rows: reading only the World 2 section (proposal)

Status: design, nothing built. Owner request 2026-12-14: "Only the section within
the W2 section needs to be read. Disabled W2 upgrades also indicate the bottom of
what needs to be read. (Anything below is disabled/0.) It should be possible to
drastically reduce scrolls."

This builds on #73 (merged 2026-12-14): the slow-drag swipe to the top and
`upgrade_rows.scroll_thumb()` (the scrollbar thumb as a position sensor). Nothing
in #73 is changed here; the thumb is reused.

Related code on `main` at `433bc70`: `features/upgrade_rows.py` (`find_rows`,
`find_heading`, `heading_is_pink`, `scroll_thumb`, `read_frame`, `Library`),
`features/workflows.py` `_upgrades_to_top` (2363), `_same_list_view` (2357),
`_step_read_upgrade_rows` (2412), `_step_exp_gain` (2515).
Data: `tests/data/metrics/upgrades_*.png`, the live `temp/upgrade_rows/scan_*.png`
and `bot.log` of 2026-12-14 20:01-22:08.

## 1. What runs today

`_step_read_upgrade_rows` does two things:

1. `_upgrades_to_top()`: up to 16 slow drags (`distance=1000`, `duration_ms=900`),
   one frame after each, stopping at the World 2 heading, at the scrollbar thumb at
   the track top, or after two still frames (the thumb judges stillness when it is
   seen).
2. The read loop: one frame, then `scroll("up", distance=650, duration_ms=600)` plus
   a 0.9 s sleep, up to `frames` (default 12). It stops at a frame with no unlocked
   row, at the heading frame when no row follows it, or at a still list (one retry).

It records `temp/upgrade_rows.jsonl` and the `w2_upgrade_levels` metric and writes
one log line. It is read-only and never fails.

What it costs, measured in the live `bot.log` (before #73 was deployed):

| when | what | cost |
| --- | --- | --- |
| 21:52:03-07 | `_upgrades_to_top()`: five 1000 px fast flicks to reach the heading (a 300 ms flick moved the list ~300 px, #73) | ~6 s |
| 21:52:08-11 | the read: three 650 px drags for 9 unlocked rows, 4 frames | ~5 s |
| 21:52 | the last frame (`scan_3`) held only disabled rows, nothing to read | 1 drag + 1 frame wasted |
| 20:01:19-34 | the pickaxe + Exp Gain branch + the read: 12 gestures on the Upgrades page (4 pickaxe flicks, 4 Exp Gain flicks to the list bottom, 1 correction, 1 seek, 2 read drags) | ~15 s of scrolling |
| 21:32:40-21:42:21 | the page was not open (the frame was the mine): 12 flicks, 12 frames, one still-view retry, `no upgrade rows read` | ~34 s per cycle, no data |

Per frame the parsing is cheap: `find_rows` 0.2 ms, `find_heading` 5 ms,
`scroll_thumb` under 1 ms, a full `read_frame` on 7 rows 14 ms. A gesture costs 10 to
100 times that (300-900 ms of swipe, then 0.6-0.9 s of sleep, then a ~10 ms gRPC
capture). Every gesture saved is worth about 1.2 s.

## 2. Measured geometry (900x1600, English, 2026-12-14)

- The list area is y 165-1390 (1225 px); the row pitch is 173.4 px (a 96-97 px row
  box and a 76-77 px gap), so 7 rows fit; the level box sits 40-49 px above the row
  top; the World 2 heading template top is 103 px above the first World 2 row.
- The list top with World 1 maxed (`upgrades_top_world2_heading.png`): "All Worlds
  Upgrade" divider 257, Upgrade Pickaxe row 340, "World 1 Upgrades" divider 530,
  "All World 1 Upgrades Maxed!" 593, "World 2 Upgrades" heading 632, first World 2
  row 735.
- World 2 rows are laid out in unlock order: an enabled prefix, then a disabled
  suffix, then the World 3 divider. At level 151 (the live `scan_0..3.png` set of
  21:52) the section held 19 rows: 9 enabled (Bomb Damage, Golden Vein Chance, P.Dmg
  Per Statue Owned, Experience Gain, Pickaxe Ultra Crit, Bar Output, Omega Crit,
  Bomb Ultra Crit, Lootbug Loot Multi), 8 locked ("Unlock At Level" 155 to 190), then
  the two bare "Unlock At Level 195/200" bars. 19 rows is 3295 px. At full unlock 17
  rows are enabled. The owner's rule (everything below the first disabled row is 0)
  makes the disabled suffix the end of the work.
- A disabled row has no red right edge (`find_rows` skips it, correctly) but its
  dimmed icon still matches the library (0.99998 on `w2_pdmg_per_statue_2` and
  `w2_increase_upgrade_caps` in `upgrades_w2_unlocked_above_locked.png`) and its buy
  column shows the "Unlock At" box (a template of the box's top line scores 1.0 on
  itself, 0.91 on `upgrades_bottom_world3_divider.png`, 0.17 in an enabled row's buy
  column). The two bare bars are dark maroon (BGR 33,24,79 at x 820-832) and never
  pass the red test, so they cannot be mistaken for rows.
- World 3 is a green divider plus "Reach World 3 To Unlock" bars below the World 2
  suffix.
- The scrollbar thumb (#73): x 886-898, 109-111 px tall, its top at y 165 at the
  list top, drawn in every frame of the page (the blank space below the last rows
  too). Within one game state the thumb moves 55 px while the content moves 780 px
  (14.2 px per thumb px, measured on the 21:52 set).
- The thumb is *not* a page signature, measured on all 918 fixtures: the same x band
  carries a bright bar on the Workshop (256 px), the Store (280-311), the relics page
  (442), the prestige result card (430), the challenges page (199), a mine HUD frame
  (`targets/mine_hud_virgo_floor12.png`, 417) and a Play billing sheet (262), and the
  Upgrades height (109-111) also matches `smart_craft/list_shift_similar_rows_*.png`.
  `scroll_thumb` is therefore only meaningful once the frame is known to be the
  Upgrades page, which is what #73 assumes. The read step needs its own anchor.
- The page anchor is the Buy All button, which does not scroll:
  `images/workflows/menu/this_prestige/upgrades/buy_all_tpl.png` in its configured
  ROI (600,1395,880,1470) scores 0.829 to 0.914 on all 15 Upgrades page fixtures and
  at most 0.478 on the 203 other frames that are large enough to test (the Contracts
  page), so a threshold of 0.65 identifies the page at any list position, including
  the blank tail.
- A frame of the page can show no `find_rows` row at all: 5 fixtures on the page
  (`smart_craft/upgrades_levels.png`, `upgrades_pickaxe_free.png`,
  `upgrades_pickaxe_two_costs.png`, `list_shift_similar_rows_before/after.png`) have
  a 109-111 px thumb and the Buy All button but no red right edge anywhere (the rows
  in view are dark or maxed). So "no rows" must never end the sweep on its own.
- Gesture displacement: a 300 ms / 1000 px flick moves the list ~300 px (#73); a
  600 ms / 650 px drag moves it 780-810 px (measured twice: 784 and 795); a 900 ms /
  1000 px drag moves it about 1:1 (#73, unverified live); the 2026-11-27 notes
  measured a 400 px / 1000 ms drag at 782-807 px. The efficient gesture is a slow,
  long drag, and its exact travel must be measured, not assumed.

## 3. The alternative: locate, place, sweep

Three rules: the unit of work is the World 2 section, not the list; the work ends at
the first disabled World 2 row; every gesture is closed-loop, with the frame after it
giving both the row-grid displacement (when rows are visible) and the thumb position
(always).

### 3.1 `locate(img)` in `upgrade_rows.py` (pure)

```python
def locate(img, library):
    """Where the World 2 section is, from one frame."""
    return {"page": buy_all_score(img),             # 0.83-0.91 on the page, <= 0.48 elsewhere
            "heading": find_heading(img),            # template top y, or None
            "rows": [(top, library.name(icon_crop(img, top), learn=False))
                     for top in find_rows(img)],
            "thumb": scroll_thumb(img),              # (top, bottom), or None
            "marks": {...}}                          # W1, W1 maxed, all worlds, W3
```

- `marks` are four templates cropped from the frames above, each searched (their y
  moves by about 10 px between frames): "All World 1 Upgrades Maxed!"
  (`upgrades_top_world2_heading.png`, x 290-610, y 583-604), "World 1 Upgrades"
  (same frame, y 520-548), "All Worlds Upgrade" (same frame, y 247-278), "World 3
  Upgrades" (`upgrades_bottom_world3_divider.png`, y 780-806). Threshold 0.85 plus a
  colour test like `heading_is_pink()`: the grey World 1 divider scores 0.83 against
  the World 3 template, so the dividers are told apart by grey vs green. (The World 1
  divider still scores 0.91 on the dimmed frame; the other three must be scored
  there before use.)
- `disabled_at(img, top)`: the row at `top` shows the "Unlock At" box, or its icon
  matches a `w2_*` icon while `find_rows` did not report it. Only probed at pitch
  positions below an enabled World 2 row, so it cannot fire on World 1 rows above the
  heading or on the bare bars.
- `page`: the Buy All template score (0.829-0.914 on the page, 0.478 at most
  elsewhere). Everything else in `locate()` is only interpreted when `page >= 0.65`.
- `verdict`: `in_section` (heading found), `above` (a World 3 mark only: the heading
  is above the view), `below` (a World 1 or "All Worlds" mark), `unknown`.

### 3.2 `place(img)` in the workflow step (the seek)

Target: the heading in view with at least 3 rows below it, i.e. its top between 165
and about 900. The drag comes from the verdict and the thumb:

| state | move |
| --- | --- |
| `in_section` | none, read |
| a `w2_*` row at `y` (the common case: the previous scan left the list in the section) | content down by `max(PITCH, y - 343)`; a row hidden at its cap above the first visible one keeps the heading off the top, so the step repeats, at most 3 times |
| "W1 maxed" mark at `y` | content up by `y - 195` (the heading is 39-64 px below that line) |
| no row and no mark, but a thumb (the blank space below the last rows) | drag toward the section's learned thumb position, one area at a time; a blank frame's stillness is judged by the thumb, never by the pixels (the #73 lesson) |
| only a World 1 mark, or only World 1 rows | content up by one area (strides, up to 3) |
| only a World 3 mark | content down by one area (strides, up to 3) |
| `page < 0.65` | not the Upgrades page: log `page not open`, return, no gesture |
| the strides run out | the existing `_upgrades_to_top()` as the fallback (no regression) |

Every request is `distance / ratio`, with `ratio` from the last frame pair (seed:
780 px for a 650 px request) and 600-900 ms per drag. `SEEK_MAX = 4` gestures.

Once the heading has been seen, the step learns its **thumb reading** (`heading_y`
together with `thumb[0]`, and the thumb height) for the run, in a small state file or
in memory: the seek then becomes "drag until the thumb reads `T_h`", which needs no
absolute content-length arithmetic, only the thumb's monotonicity plus the 14.2 px
scale for the initial distance. A thumb height change (rows unlocked or maxed) or a
miss re-learns it.

### 3.3 `sweep(heading)` (the read)

- Read the frame the heading is in (the rows below it, as today).
- Stride: one drag, its distance the measured travel of the last drag (780-1000 px),
  giving 4.5 to 5 new rows with 2 rows of overlap, since 7 rows fit in the area.
- Stop, in order:
  1. `disabled_at()` is true for the row just below the lowest enabled World 2 row in
     the frame: complete (the owner's rule). The probe needs that row inside the area;
     when the lowest enabled row is at the bottom, the next frame brings the row below
     it in.
  2. a frame shows the World 3 heading, or the region below the heading is exhausted:
     complete.
  3. a frame has no enabled row and `disabled_at()` is true for its first pitch
     position (the section starts with disabled rows, early run): complete.
  4. the thumb stops moving after a submitted drag, and the frame has no enabled row.
     A still *pixels* view does not end it: a page frame can hold no rows at all (see
     section 2), so only the thumb (or, without one, a still view plus the World 3
     mark) proves the list stopped. Complete if the heading was seen (one retry for a
     dropped drag, as today).
  5. `frames` (default 6 now, not 12) or a cancel: partial, as today.

Rule 1 is the owner's point: the sweep never reads the disabled suffix, so the frame
that today only proves "the list moved past the last unlocked row" disappears.

### 3.4 What is left behind, and the log

The sweep ends in the disabled suffix. The next cycle's seek is one drag or two
(measured at 20:01:29: the previous step had left the list inside the section and the
seek was a single down flick, followed by the two read drags). It can be none: read
bottom-up from the suffix to the heading, so each sweep ends where the next one
starts. That is a refinement; the closed-loop seek degrades gracefully either way,
including into the blank space below the rows that the old code mistook for the list
top.

The log line gains the counts: `... (frames 3, drags 2, seek 1 drag/820 px, thumb
220->168)`.

## 4. Budget

| case | today | proposed |
| --- | --- | --- |
| read step, the list already at the section (20:01 cycle) | 1 seek + 2-3 read drags, 3-4 frames, ~5 s | 0-1 seek + 2-3 read drags, 2-3 frames, ~3 s |
| read step, the list in the disabled suffix (21:52 cycle, now with #73's slow drags) | 2-3 seek + 3 read drags, 4 frames, ~6 s | 1-2 seek + 2-3 read drags, 3 frames, ~4 s |
| fully unlocked (17 enabled rows) | 2-3 seek + 4-5 read drags, 6 frames, ~9 s | 1-2 seek + 3 read drags, 4 frames, ~5 s |
| page not open (observed 21:32-21:42) | 12 flicks + 12 frames + retry, ~34 s, no data | 1 frame, no gesture, `page not open` |
| early run, World 1 not maxed | 4-8 drags to the top + a sweep down through World 1 + 1-2 read frames | 2-4 strides to the section + 1-2 read frames, plus the same fallback |
| **whole buy cycle** (pickaxe + Exp Gain branch, measured 20:01) | 4 pickaxe flicks + 5 Exp Gain flicks (4 up plus 1 correction) + 3 read-step gestures (1 seek plus 2 drags) = 12 gestures, ~15 s of scrolling | 1-2 drags for the pickaxe row + 0-1 for the Exp Gain row + 2-3 read = 3-6 gestures |

## 5. The same scrolled budget, next

Two neighbours dominate the same cycle and share the primitives:

- `_step_exp_gain` (2515) requests 4 x 1000 px in 300 ms flicks to the bottom (each
  moves the list only ~300 px, #73) and then drags back up to the Experience Gain
  row, a World 2 row that sits four rows below the heading. Measured 20:01:23-26:
  four flicks plus one 600 px correction; the log shows up to seven corrections. With
  `locate`/`place` it is one frame at the section (the row is in the first frame below
  the heading) and 0-1 gestures. Its taps and its `EXP_GAIN_MAX_TAPS` loop stay as
  they are.
- The pickaxe branch drags four times to the list top (measured 20:01:19-21). The
  pickaxe row is one row above the heading, so `place` reaches both with 1-2 drags
  from the section. The step stays read-only; only the scrolling changes.

Together the buy cycle goes from 12 gestures (measured, 20:01) to 3-6.

## 6. What changes, and how it is checked

1. `features/upgrade_rows.py`: `PITCH`, `HEADING_TO_ROW`, `VIEW`, `READ_STRIDE`;
   `locate()`, `disabled_at()`, the four `marks` templates beside `HEADING_TPL`.
   `scroll_thumb()` and `find_rows()` stay as they are.
2. `features/workflows.py`: split `_step_read_upgrade_rows` into `_upgrades_place`
   and `_upgrades_sweep`, keep `_upgrades_to_top` as the fallback, add the page-open
   anchor, drop the code default `frames` from 12 to 6 (validation allows 1 to 10, so
   the current code default already sits outside the validated range) and widen
   `_UPGRADES_SCROLL_AREA` to the list height only if a longer drag is measured to
   move further.
3. Tests in `tests/test_upgrade_rows.py`, reusing #73's helpers (`blank(thumb_y)` builds
   a blank frame with a moving thumb): the page anchor on the 15 page fixtures and on
   `contracts_w2_lit.png` / `floors/*.png` (measured 0.478 at most); `locate()`
   verdicts and `disabled_at()` on `upgrades_w2_unlocked_above_locked.png`; the bare
   bars not mistaken for rows; the seek distance and the corrected request (`assertIn`
   the `distance` argument); the blank-tail seek (blank frames + thumb, no still-view
   stop); the sweep stopping at the disabled row without reading the suffix; the
   `page not open` bail on a mine frame and on the billing sheet; the partial cases
   (cancel, failed drag, still list).
4. Live check after deploy: the new log fields over a few cycles, `grep UPGRADES
   bot.log`, and `temp/upgrade_rows/scan_*.png` (no frame that only shows disabled
   rows, no frame of the mine).

## 7. Risks and open questions

- The thumb scale (14.2 px per thumb px) is measured in one game state; the "drag
  until the thumb reads the learned value" form only needs monotonicity, but the
  first drag of a state needs the scale, so it is measured from the first frame pair.
- The thumb must only be read on a page frame (other screens draw bright pixels in
  the same column). `locate()` gates it behind the Buy All anchor.
- The Buy All anchor's low end is 0.829, on page frames whose button looks slightly
  different (older fixtures). If a new theme drops it further, the threshold must be
  re-measured; a miss only costs the fallback, which reads no data but never fails.
- The learned heading thumb reading is invalidated when the list length changes (rows
  unlock or max, World 1 collapses). The thumb height moves with the length, so a
  height change discards the learned value.
- The drag travel depends on the duration (300 ms ~300 px, 600 ms 780-810 px,
  900 ms ~1:1). The closed loop measures; a stale value costs at most one gesture.
- A dropped drag leaves both the rows and the thumb unchanged: retry once, then a
  partial scan, as today.
- A new World 2 row not yet in the library is a `row_<n>` icon; a *disabled* new row
  is still caught by the "Unlock At" box, which is why that is the primary marker and
  the icon match is the fallback.
- The dimmed page (floor banner): `find_rows`, `find_heading`, `scroll_thumb` and the
  level reader survive it (measured on `upgrades_early_world2_heading_dimmed.png`);
  the new `marks` and `unlock_at` templates must be scored at that dim level.
- Once World 3 unlocks, its rows are enabled and unnamed: the sweep must stop at the
  World 3 heading; the disabled-suffix rule holds per world.
- A maxed row is hidden, so the disabled suffix moves up; `maxed_rows()` (unchanged)
  still counts the hidden rows.

## 8. Not built

Nothing in this document is implemented. #73 keeps its behaviour.
