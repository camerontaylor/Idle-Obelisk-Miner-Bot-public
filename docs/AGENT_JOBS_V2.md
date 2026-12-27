# Agent Jobs v2 — ad-hoc instrumentation (spec, partly built)

Status: **reviewed; step 1 of section 11 is built, step 2 has started** (`tap`),
**step 3 has started** (`scroll_top`, `scroll_until`), 2026-12-27. Written by the Archaeology session
after the first heavy use of agent jobs (reading the Archaeology card list),
reviewed by Fable, revised to consensus. Section 12 records what the review
changed and the one decision left to the owner. To be owned and built by a
separate session, with the Archaeology session as stakeholder.

Read [AGENT_JOBS.md](AGENT_JOBS.md) first: it is the built v1. Its safety
argument holds except where section 9 says otherwise — v2 adds absolute
coordinates, which v1's docstring explicitly ruled out, and that change is
called out rather than slipped in.

## 1. What this is, and what to call it

An agent needs to look at, and sometimes touch, a game screen to answer a
question the bot does not already answer. v1 made that safe: the agent queues
a short step list, it runs inside the bot's own queue and action lock, the bot
keeps playing, nothing is paused. This spec makes it **usable without
negotiating the shape of every request**.

The taps are the investigative half of a loop, and the loop is the point
(§4.7): an agent clicks things *once* to learn what they are, turns the
answers into templates, and the permanent reader then recognises them with no
clicks at all. **A good ad-hoc job makes itself unnecessary.**

**Naming.** Recommendation: keep **agent job** as the unit — it is already the
CLI name, the doc name and the skill name — and name the layers under it:

- **probe** — a lock-free question about a capture already on disk (§4.3).
- **job steps** — the declarative list that touches the game. "A job."
- **job script** — the Python path (§7).

Alternatives if a distinct name is wanted: *ad-hoc instrumentation* (what it
is for), *probe* promoted to name the whole thing. Avoid "dynamic workflow":
`workflow` already means the permanent scheduled kind, and §3 is about those
two not drifting into two syntaxes for one idea.

## 2. Principles

1. **Primitives belong to the bot, not to the job engine.** Every step type
   is a thin call into a core module the permanent workflows can use too.
   Where a primitive does not exist (`scroll_until`, `read_text`), build it
   in `core/` or `features/ui_nav.py`; the job step is a two-line dispatch.
   A capability only ad-hoc jobs can reach is a bug in this design.
2. **Answer without the lock where you can.** Anything computable from a
   capture already on disk — reading text, finding a rectangle, checking
   uniqueness — must be reachable without touching the game at all (§4.3).
   The locked path is for things that need the game *now*.
3. **One command.** `run` takes a job and runs it. Everything else is sugar
   and must justify itself (§6).
4. **The guard rails are the product.** Refusals, the fresh frame before
   every tap, no-tap zones, incident bundles and lock discipline are what
   make an agent's ad-hoc request safe to run against a live game without a
   human reading it first. §7 is a separate path precisely so it does not
   weaken them.
5. **Flat JSON, no control flow.** Loops and branches belong in the caller or
   in a job script, not in the step list (§3).
6. **The result is the answer, not a pile of PNGs.**

## 3. Jobs, workflows, and where the logic actually lives

The owner's observation: a declarative list of steps with conditions and waits
is what `config/user_workflows.json` already is, and two syntaxes for "do
these things to the game in order" is a smell.

The review settled this with a fact worth more than either opinion:
**`features/workflows.py` has about 45 `_step_*` functions and only about six
are generic** (`tap_xy`, `click_template`, `swipe`, `wait`, `wait_stable`,
`if`). The rest — `buy_rows`, `arch_read`, `star_levels` — are bespoke Python.
The workflow JSON is a *scheduling envelope* (triggers, toggles, lock, cancel)
and the logic migrated into Python long ago.

So the convergence point is **the Python primitive library, not either JSON
vocabulary**. Three layers:

1. **Primitives** in `core/` and `features/ui_nav.py` — the real API.
2. **A flat job**, JSON, no control flow, for "do these few things and tell
   me what you saw".
3. **A job script** (§7) for anything with a loop.

Merging the two JSON vocabularies is explicitly **not** a goal: it would pull
bot-state conditions (floor, target, delve) into jobs and ad-hoc image targets
into reviewed workflows, and neither side wants the other's half.

## 4. Step vocabulary

Existing step types (`goto`, `tap_named`, `tap_seen`, `capture`,
`scroll_capture`, `call_workflow`, `wait`, `wait_stable`) stay valid as
aliases. Changes and additions follow.

### 4.1 `tap` — locate, aim and verify are three different jobs

v1 conflates them in `tap_seen`. Split them into three keys:

| key | meaning | searched? | unique? |
| --- | --- | --- | --- |
| `anchor` | a rectangle to find; yields a displacement (dx, dy) | whole frame | **yes** |
| `at` | a point in the source capture's coordinates, shifted by that displacement | — | — |
| `verify` | a patch matched **in place** at the shifted position | no | no |

```json
{"type": "tap", "at": [480, 690], "capture": "…/cards-5",
 "why": "the Idols tab"}
{"type": "tap", "anchor": {"capture": "…/cards-5", "rect": [330, 913, 403, 1019]},
 "why": "the 13th Archaeology card"}
{"type": "tap", "anchor": {...}, "at": [360, 950], "verify": {...},
 "why": "a grid cell, addressed from the section label"}
```

- v1's `tap_seen` is the case where `anchor` and `verify` are the same
  rectangle, which is why it stays valid.
- `verify` defaults to a patch cut around `at` from the named capture, so the
  **`_tap_point` rule at `agent_jobs.py:157` survives** — "inside, so what was
  checked is what is tapped". An offset tap that checked nothing is the one
  thing the first draft of this spec got dangerously wrong.
- The owner's "with coords it is just a timing validation" is `at` + `verify`.

**Bare `at` is the unsafe case and is constrained.** With an `anchor`, an
overlay covering the target blocks the tap; with bare `at`, nothing does, and
the `no_tap` boxes describe a *page*, not a tooltip or confirm dialog that an
earlier step opened. So bare `at` requires: a fresh frame, the page marker
confirmed (as the xy branch of `tap_named` already does at
`agent_jobs.py:617`), never on the mine, and the page's place rules. The
result records `verified: "page"` so a reader can see it was the weak form.

**Thresholds per call**, with floors:

- `min_score` — default as today, floor 0.8.
- `unique_margin` — default 0.05, floor 0.01. Today's refusal fired at 1.00
  against 0.98; a caller who knows the cells are near-identical says so.
- There is **no `on_multiple: first`**: `find_template_detail`
  (`core/vision.py:152-158`) returns only the best and one runner-up, so
  "first" has no defined order.

**Two v1 rules change and must be stated, not slipped:**

- `SEEN_PAD` (40 px, `agent_jobs.py:63`) currently requires the match near its
  origin. A whole-frame `anchor` drops that, which is necessary after a
  `scroll_until`. Keep the *place* check on the moved point.
- `at` + `verify` without uniqueness can validate against periodic content: if
  a row hides or the list moves one row pitch, an identical cell sits at the same
  spot. The harm is a wrong read reported as verified, not a wrong spend. So
  still compute the runner-up, do not refuse, and report
  `identity: "position"` with both scores.

(`tap_named` takes a *name* from `config/screens.py`, not a template path —
a path is `click_template`, which v1 refuses. The first draft's
`archaeology/idols_tpl.png` example was wrong twice over: the tabs are xy
taps and that file does not exist.)

**Built 2026-12-26** (step type `tap`), with three rules the draft above lacks:

- **Flat patches are refused** (grey standard deviation under 12; empty cells
  measure up to 10, card art 54 and more). Normalised matching scores a
  constant patch 1.0 everywhere, so an in-place `verify` on plain background
  would approve any tap.
- **The contrast must match** (0.8 to 1.25 times the capture's). The score
  ignores brightness, so a page dimmed behind a dialog still scores 1.0. A
  difference in mean grey is not enough: dark targets lose only 10-13 levels.
- **The page marker is needed for every form**, on the same frame, not only for
  bare `at`. `tap_named` now checks marker and no-tap boxes in both branches; its
  template branch checked neither.
- **The anchor must match in colour too** (`TAP_COLOUR` 70, 2026-12-27), checked
  at the match after the contrast rule, and recorded as `colour_diff` in the
  result. Uniqueness alone is not enough for a scrolling list: when the framed
  row has scrolled out of view and one look-alike row is left, there is no
  second place, so the search looks *more* confident, not less, and the
  displacement comes from the wrong row (`_anchor_problem` only ever refuses two
  alike rows that are both on the screen). Measured offline on two Cards scans
  (106 hand-verified cards, 244 accepted anchor matches): 6 of 116 accepted
  card-cell anchors (73x106) matched a genuinely different card, and in every
  one the framed card was absent from the frame. All six sat in the same grid
  column, so dx = 0 and only dy was wrong: the place check passed and the
  contrast ratio was 0.95-1.09, because a look-alike row has the same grey
  spread. They scored 0.904-0.942, inside the good matches' own range
  0.904-1.000, so no grey threshold separates them; `colour_diff` does, with
  the wrong rows at 100.3-159.6 and the right ones at 0.0-54.7. 70 is the empty
  gap between them, and it is not `SCROLL_UNTIL_COLOUR` (45), which is
  calibrated for sprite-sized pictures: a whole-card anchor includes the
  card's animated frame, which alone reaches 54.7, so 45 would refuse 7 of 110
  legitimate anchors. A difference that cannot be measured (None) is refused
  too: no verdict is not a pass. `tap_seen` needs no such rule: `SEEN_PAD`
  (40 px) requires the match within 40 px of where the rectangle was, against
  a card pitch of 125 px (rows) and 83 px (columns), and it separately requires
  the near match to be the whole frame's best. The no-anchor `verify` path needs
  none either, and that was measured rather than assumed: its ROI is the rect's
  own position with `TAP_VERIFY_SLOP` (2 px) of slack, so a different card has
  to land within 2 px of where the framed one was, which takes a scroll of an
  exact multiple of the pitch. Over the same two scans the in-place verify
  passed 27 times and was the same card 27 times, for both the whole-card and
  the sprite rect.

### 4.2 Grids: target grammar, not a step type

The uniqueness rule makes a uniform grid unaddressable — 15 cards are similar
by construction, which is what the card read hit. The fix is **anchor +
offset in the target grammar**, usable by `tap`, `read_text` and `capture`,
with the caller or script generating the cells. No `tap_grid` step:

- `between` steps make it a loop with a body, and then it needs everything a
  loop needs — per-iteration capture names (`capture_path` returns the first
  match on a duplicate name), a yield check per cell (today only between
  steps, `agent_jobs.py:771`), and its own budget arithmetic (`validate` sums
  waits linearly, `:120`).
- It would be control flow in JSON, which §3 rules out.

Consequences to build:

- **Raise `MAX_STEPS`** (20, `agent_jobs.py:41`). Fifteen cells of tap, read
  and dismiss exceed it however they are expressed.
- **Re-check the anchor per cell**, not once per grid, or "fresh frame before
  every tap" quietly becomes "before the first tap". If the anchor is covered
  by a tooltip the step refuses with `anchor covered`, which is a real case:
  the card tooltip sits above the rows, not over them, but another page's
  will not.

### 4.3 `read_text`, and `probe` — the lock-free path

**The important half needs no lock at all.** Reading text out of a capture
already on disk is pure image processing. Add a **`probe`** endpoint, served
by the bot process, that takes no action lock and never touches the game:

```
agent_job.py probe <capture> --read X1,Y1,X2,Y2 [--font auto|large|small]
agent_job.py probe <capture> --find X1,Y1,X2,Y2      # uniqueness + best match
```

**Load on the live bot: measured 2026-12-26, no slowdown of the frame loop**
with one probe a second or with probes without a pause. Figures and what they do
not cover: `docs/AGENT_JOBS.md`, `probe`.

This alone removes the twelve steps the card read cost today, and it is also
the honest home for `--dry-run` (§4.6), because the uniqueness check needs
`cv2` and the CLI is standard-library only and must not `uv run` in the live
checkout.

`read_text` remains as a **job step** for text the job has not captured yet:

```json
{"type": "read_text", "rect": [52, 190, 850, 390], "font": "auto",
 "name": "card_name"}
```

Returns `{"name": "card_name", "text": "...", "worst_score": 0.94,
"crop": "…/05_card_name.png"}`.

- **`font: "auto"`** runs both sets and keeps the read with fewer `?`. The two
  sizes are within the classifier's 2 px height tolerance, so naming the font
  carries little information.
- **Always save the crop** beside the text, so a `?` does not cost another
  job.
- **Report near-misses, not a bare `?`.** This is the single highest-value
  change to the reader and it came out of the review: a glyph that scores
  0.749 and a glyph with no template at all both read as `?` today, and they
  need opposite remedies. `read_text` should return, per unreadable glyph, the
  two best candidates and their scores. On 2026-12-26 a sub-0.80 near-miss
  presented as a total failure three times — the `6` at 0.796 that blocked
  every plan run, and `d` at 0.749 and `C` at 0.774 in these tooltips — and
  each diagnosis needed a bespoke script.
- **A confident wrong read is the worse failure, and it is silent.** On the
  same frame `B` reads as `8` at 0.915 and `E` as `F` at 0.888: both clear
  `MIN_SCORE`, so no `?` appears and the wrong character propagates into
  whatever consumes the text. Report the runner-up and its margin for *every*
  glyph, not only the unreadable ones; a 0.915-vs-0.911 pair is a coin toss
  wearing a pass mark.
- `rect` accepts the §4.1 target grammar.

**Precondition for the acceptance test: snap the rect to the label box, do
not cut glyphs.** A loose rect over the Cards tooltip reads 25 of 30 glyphs
(`'Stan?ar? Tier 2 Legen?ary Arch ?ar?'`, `d` 0.749, `C` 0.774) and the
stakeholder read that as two missing templates. It is not: with the rect
snapped to the dark label box the **existing** `large` font reads 30 of 30 at
0.882. The cause is `mono_text._norm`, which takes `bg = median(area)` — a
crop carrying a slab of the red panel lifts the ink threshold and eats thin
strokes. So `read_text` must **snap the rect to the enclosing dark box**
before reading, and the acceptance test needs no new glyphs.

**The general lesson, which cost three diagnoses in one day: a `?` is reported
at the glyph but is usually caused upstream** — the crop, the background, the
threshold. Twice on 2026-12-26 a confident reading of the font (one by the
reviewer, one by the stakeholder) was wrong, and only the morning's `6` was a
genuine template gap. `read_text`'s docstring must say that a `?` more often
means the crop than the font, and that the first move is to tighten the rect.
When a template genuinely is missing, cut it with `tools/cut_arch_glyphs.py`
from the fixtures in `tests/data/agent_jobs/` — and note that new templates
need a **bot restart**, because `mono_text.templates()` caches per font for
the process lifetime (`core/mono_text.py:34`).

### 4.4 `capture` — rectangles, names, contact sheets

```json
{"type": "capture", "name": "tooltip", "rect": [40, 200, 900, 480]}
```

**`rect` built 2026-12-26**; the contact sheet is not. A cropped capture is
refused as a tap source, and the full frame is not kept beside it.

- `rect` — capture what was asked for. Full frames are the default today and
  most of a 900x1600 PNG is usually irrelevant. (`capture` has no `crop` in
  the validator at `agent_jobs.py:232` although v1's doc lists one: doc/code
  drift to fix in passing.)
- `name` — the caller names it, instead of `02_cards.png` for the frame after
  a tap.
- **A cropped capture cannot be a `find` source**: `_patch` rejects anything
  that is not 900x1600 (`agent_jobs.py:695`). Either keep the full frame
  beside the crop or store the crop's origin and offset the search.
- **`merge` is across steps, not within one frame.** The useful artefact is a
  labelled contact sheet of the job's crops at the end — fifteen tooltips on
  one image — which is the fallback evidence when `read_text` returns `?`.

### 4.5 `scroll_until` — the important one

Flaky scrolling is the biggest source of failed reads. The step takes several
conditions at once, because "it is not here" is a normal outcome. **Built
2026-12-27** (live results: `docs/AGENT_JOBS.md`, "scroll_until").

```json
{"type": "scroll_until", "toward": "bottom",
 "found": [{"capture": "cards", "rect": [50, 708, 218, 736]}],
 "absent": [{"capture": "cards", "rect": [50, 600, 200, 660]}],
 "max_drags": 12, "name": "section", "why": "find the Archaeology section"}
```

**Decided differently from the first draft (2026-12-27):**

- **Conditions are pictures only**: `{"capture": ref, "rect": [x1,y1,x2,y2]}`.
  There is no text condition and no repo-template condition. A text condition
  would call `mono_text.read_text` over a whole list area; measured 2026-12-27
  on Cards and Contracts captures it returns nothing, so it would report
  "absent" for what is there. A text condition can come later for named
  headings, once the reader can find a line inside a larger area. A template
  condition is left to the caller: the caller sends what to compare with.
- **`max_drags` reached is `inconclusive`**, like `no_movement`: the list was
  not seen to its end.

- **Step fields.** `toward` (`bottom` or `top`), `found` and `why` are required.
  `absent` is optional. Each of `found` and `absent` is a list of 1 to 4
  conditions. `max_drags` is 1 to 20, default 12. `name` defaults to the tab or
  page, like `scroll_capture`. Unknown keys are refused. Conditions follow
  `_capture_ref` and the `rect` size rules, and must lie in the list area
  (x2 at most 888; beyond it is refused at submit). A condition or tap may not
  use the bare name of an earlier `scroll_until` (that name is only a saved
  frame, with no pixels yet), and a `scroll_until` name may not equal an
  earlier capture name in the same job. The page must be scrollable by jobs
  and follow a `goto`, as for `scroll_capture`.
- **Flat lists, no combinators.** No `any`/`all`/`not` nesting. Both lists mean
  "any of". Look at the current view **before the first drag**. Per frame, check
  the page marker (`_list_frame`), then `found` in order, then `absent`; if
  both match on one frame, `found` wins.
- **A match is in the list area only**: x 0 to the scrollbar thumb column, y the
  page's track (or y 150-1390 without one). Use `find_template_detail` at
  `SEEN_THRESHOLD`, refusing a flat patch with `_tap_patch_gray` as a `tap`
  anchor does. A second match within the margin is refused as `_anchor_problem`
  does: the caller must frame something unique. A match partly outside the
  list area does not count.
- **Drags.** Both directions use `LIST_DRAG_PX`/`LIST_DRAG_MS` (575 px over
  450 ms, settle 0.6 s), the drag `scroll_capture` shares. The list acts like a
  joystick and moves about `0.0039 * distance * duration_ms / 2` px (game fact,
  `docs/DEVELOPMENT_NOTES.md`): about 515 px here, measured on Cards.
  `_list_state` decides after each:
  - bottom: the thumb at the end of its track is `stopped_by: "end_of_list"`.
  - top: the thumb at one of the page's `list_tops`, confirmed by one more drag,
    is `end_of_list`. `_TopSeeker` is shared with `_scroll_to_top`; there is no
    second copy of the rule.
  - `still` (the thumb is not at the end, or there is no thumb and the views are
    alike): two in a row is `no_movement`. On a page without a track, alike
    views are **not** the end here: they are `no_movement` (scroll_capture keeps
    its own rule).
- `self.check()` runs before every drag (cancel and the time limit). A drag for
  which `scroll()` is False raises JobStop.
- **A miss must be proven.** One drag can move the list farther than its visible
  height. In the 2026-12-27 01:11 Cards scan the
  first row of the Drones section is cut off at the bottom of one frame and the
  next frame starts at Pets: no frame shows that row whole. Every moved-thumb
  step is checked by `core/list_motion.py`: repeated 120 px horizontal bands
  (60 px step, x 60-600, score at least 0.9, minimum grey std 10, at least 3
  bands agreeing within 2 px) give the distance. It is unknown when repeated
  rows allow several distances (taking the largest was tried and gave 512 px for
  a drag too long to measure) or when fewer than 70% of the bands still in view
  match at it; a distance of 0 contradicts a moved thumb.
  `covered` starts true and stays false if a moved step has no proven distance,
  a nonpositive distance, or a distance plus the tallest condition rectangle
  taller than the list area. `from_end` is true only when an earlier step
  confirmed the opposite end with two views (`scroll_top` for a search toward
  `bottom`, a `scroll_capture` that saw the end for one toward `top`), nothing
  moved the list since, and the first frame still shows the thumb there.
- **Toward bottom or top** is the drag direction: `toward: "top" | "bottom"`,
  not `direction`.

- **Result, one shape in every case:**
  `{"type": "scroll_until", "step": n, "name": ..., "found": true|false|null,
  "matched": "found[0]"|"absent[1]"|null, "box": [x1,y1,x2,y2]|null,
  "score": float|null, "colour_diff": float|null, "stopped_by":
  null|"absent"|"end_of_list"|"no_movement"|"max_drags", "drags": n,
  "from_end": bool, "covered": bool, "moves": [px|0|null, ...],
  "nearest": {"condition", "score", "box", "colour_diff"}|null,
  "places": n|null, "rejected": {"box", "score", "colour_diff"}|null}`.
  Both describe the frame that answered, over **every** `found` picture and
  not only the ones looked at before the answer: `places` is the most grey
  candidates any one of them had, and `rejected` is the place among them with
  the best *score* that was the right shape in the wrong colours. Score is
  what decides, because "best" across two different pictures is not otherwise
  well defined. They exist so an answer can be checked
  without opening the frame: a hit says what it refused, and a `not found`
  over many candidates is a picture framed on something every row shares
  (card chrome matched 26 places, a tightly framed sprite 4-8) rather than
  evidence of absence. A place counts only when
  its colours fit as well (`colour_diff` at most 45). A near match (0.82 or more, under
  the 0.85 limit) or the right shape in other colours makes a miss `null`: thin text in view scored as low as 0.859.
- **`found: true`**: the job goes on. The frame it matched on is saved under
  `name`. A later `tap` finds the thing again with the condition's capture and
  rect as its `anchor`; there is no new anchor form, and the saved `name` is
  not an anchor or condition capture.
- **`found: false`** (`stopped_by` `absent`, or `end_of_list` when both
  `from_end` and `covered` are true): the list was seen to its end. The job
  status is `done`, it stops here, later steps do not run, and `steps_done`
  and the log say so. The frame at the stop is saved. An `absent` match is the
  caller's own condition and is false/done regardless of coverage, unless a near
  match came before it.
- **`found: null`** (`no_movement`, `max_drags`, `end_of_list` without both
  `from_end` and `covered`, or any miss after a near match, also at `absent`): job status `inconclusive`, stops here, last frame
  saved. It is never false: "not seen" must not read as "not there".
- A cancelled, failed or timed-out job keeps its status.

Add **`scroll_top`** (drag to the top and confirm it stopped moving) as its
own step. This is a **fix with a reproduction, not a nicety**: on 2026-12-26
an `arch_read` left the Archaeology Upgrades list scrolled down, and because
the reader locates the stat panel by the "Stat Points:" line near the top,
**four consecutive `arch_apply` runs failed** with "Archaeology Upgrades list
did not show" over 40 minutes. Nothing scrolled back and nothing asserted the
top, so the state was sticky and the error blamed the list. It happened again
that evening, five runs in a row: parked past its last row, the list draws no
rows at all, so the check that the list is there failed correctly, and the
scroll to the top came after that check. PR #195 scrolls first. Do not use a
`scroll_capture` to reset the position: an earlier version of this section
called that the fix, but it ends at the bottom, and it only worked when the
list happened to stop in a good place. **Built 2026-12-26** (step type
`scroll_top`, [AGENT_JOBS.md](AGENT_JOBS.md)).

**`scroll_capture` drags to the top first and leaves the list where its last
frame was, usually the bottom.** It carries on when the top is not confirmed, so
check `from_top` before calling a scan complete, or put `scroll_top` before it to
stop the job instead. The first half means a caller need not pay for both; the second half is the one that breaks the next reader. `scroll_top` is
for the case where the top is wanted *without* capturing the list.

**Built 2026-12-26.** `scroll_top` drags toward the top (1000 px
over 900 ms, then 0.6 s; `upgrades_nav.to_top` shows the style that works) and
confirms the top with the scrollbar thumb: at most 16 drags, the thumb top
within 3 px of one of the page's list tops, and one more drag that leaves both
ends of the thumb within 2 px (at the edge the bar is clipped, so its top
alone reaches the edge slightly early). `at_top` other than true stops the
job. It looks before the first drag, so a list already at the top costs one drag.
A page without a track, or a frame without a thumb, stops after two still views
or six drags and returns `at_top: null`, never true. `scroll_capture` calls the same
function instead of its six fast drags and records `from_top` (true, false or
null) on its first capture; it does not stop when the top is unconfirmed.
A thumb that three drags do not move, at no known top, ends it with false.
The `scroll_top` step checks the page before every drag, with the same guard
as the restore (`_page_still_up`, polling `SCROLL_MARKER_S` on a miss), so a
page that closes mid-step stops the drags instead of blind-dragging on a page
with no marker; its JobStop is "the page '<page>' closed while scrolling to
the top after N drag(s)" (follow-up to PR #252, 2026-12-27).
Measured on 16 saved scans: 4 of the old six-fast-drag starts began below the
top, and nothing said so.

**The rule this implies, which belongs in `AGENT_JOBS.md` as well:** scroll
position is shared mutable state between jobs, with no owner. A job that
scrolls a page can break a workflow that reads it forty minutes later, and no
log connects the two. Two things hold now:

- **Every reader asserts the top when it starts** (PR #195), because that is
  the reader's own proof.
- **The engine puts the list back (owner, 2026-12-27: "Restore if scrolled. Also
  fix readers.").** A job that issued a list drag (a drag in
  `_scroll_to_top`, `scroll_until` or `scroll_capture`) drags the list back to
  its top before the job ends. That covers done, inconclusive and failed —
  every outcome except three that drag nothing: a **cancelled** job, a job
  that **gave way to urgent work**, and urgent work that arrived during the
  **last step** (no next step is left to yield at, so the restore would make
  it wait). The last two warn and leave the restore to the rerun; the pending
  pages live in the job record, not on `_Run`, so the rerun restores even when
  its own steps drag nothing (`scroll_until` answers from the frame it reads
  before any drag, and the game keeps the page's scroll). The drags
  happen in `run_one`'s
  `finally`, before `_back_to_mine`, because the list page is gone once the
  mine is up. **The target is the top, not the offset the job found**: an
  exact-offset restore was offered as an option and explicitly not chosen.
- **A `goto` restores the page it leaves (follow-up to PR #252,
  2026-12-27).** A job that scrolls two pages must not leave the first dirty:
  `goto` calls `restore_list` with the page it is about to leave, before it
  clears `self.page` and walks back to the mine, when that page is still in
  `record["dragged"]`. The teardown prefers the page the job is on when that
  page is still owed a restore, else the last page dragged (a job that dragged
  A and B and ended back on A used to try B, report "the job ended on 'A', not
  'B'" and restore nothing while standing on a page it owed). `restore_list`
  saves the job's own deadline and budget and puts them back in its `finally`:
  its drags run on `RESTORE_TOP_S`, and a mid-job restore must not leave the
  rest of the job on a 30 s budget. Cancellation and the deadline are checked
  before it; urgent work is `restore_list`'s own check, which returns
  `"skipped: urgent work is waiting"` without dragging and leaves the page
  pending, and the `goto` then gives way (`_Yield`) instead of navigating. It
  uses the same per-drag page guard as the teardown; a restore that fails is
  logged and recorded and the `goto` still happens.
- **A job that never dragged drags nothing** at the teardown, and logs nothing
  about it. `scroll_top` and `scroll_capture` clear the mark when they confirm
  the top, so a job that left the list at the top has nothing to restore.
- **Safety.** The teardown runs after any outcome, so the restore drags only
  when a fresh frame shows the same page the job dragged on: `ui_nav.where` a
  menu page (`menu_page`, `currency_panel` or `stat_pages`, the check `goto`
  passed at the opening tap), the page's own marker when it has one, and the
  job's own last page. The mine, the main menu, a dialog (`unknown`) and a
  missing frame are never dragged on. A cancelled job does not drag
  (`self.check()` runs before every drag). The restore never raises: a failure
  is logged and recorded, never turned into a failed job. The page check runs
  before **every** drag, not only before the first: a page with no marker
  (Workshop, Prestige, Drones) is held up by `ui_nav.where` alone, and
  `_list_frame` does not re-check it, so a page that closes mid-restore was
  dragged on twice more before the blind-drag bound stopped it (review of
  PR #252, reproduced as two drags into the mine). The **`scroll_top` step**
  passes the same guard (`_page_still_up`), because on a page with no marker
  `_list_frame` checks nothing: without it the step dragged blind after the
  page was gone. Its JobStop is "the page '<page>' closed while scrolling to
  the top after N drag(s)" (new with the follow-up; the restore's own message
  is unchanged).

  A page with **no scrollbar track** (Workshop is one) can only ever answer
  `at_top` null, so the restore records `"unconfirmed: no scrollbar"` and does
  NOT take the warning path. Treating it as a failure would fire the loud
  warning on every job on such a page, and the warning that matters would stop
  meaning anything -- including on the very page the incident happened on.

  Urgent work that arrives during the **last** step raises no `_Yield` -- there
  is no next step to check it at -- so the restore checks `urgent` itself and
  skips for the same reason.

  A job that **yielded to urgent work** does not drag either, and this is the
  one case where leaving the list dirty is the right trade. A job yields so
  that urgent work can have the action lock *now* (section 9); up to
  `SCROLL_TOP_DRAGS` drags is about 24 s, and spending it after deciding to
  give way would make the yield one in name only, with `auto_prestige` among
  the things that preempt us. The rerun is what restores -- but **not**
  because the job is restart-safe, which is what this section claimed until
  CodeRabbit's review of PR #252 and was wrong. `scroll_until` tests the frame
  it reads *before any drag*, and the game keeps a menu page's scroll, so on
  the rerun the target can match straight away: the rerun would drag nothing,
  mark nothing, and report `"not needed"` on a list still scrolled down. The
  pending pages therefore live in the job **record**, which survives the
  rerun, and not on `_Run`, which is rebuilt per attempt (the same reason
  `gems_before` lives there). It is recorded as `"skipped: gave way to urgent
  work"`, which takes the loud warning path: the list is dirty in the
  meantime and the next reader must be able to find out why. Each drag is
  bounded by `_scroll_to_top`: `SCROLL_TOP_DRAGS` (16) at most, 0.9 s drag and
  0.6 s settle each. A job that ran out of time gets `RESTORE_TOP_S` (30 s) of
  its own, because a timeout mid-scan is the dirty state this exists for.

  **The restore's wall clock comes off the job's `max_s`** (review of PR #255,
  P3). It cannot be cut short by the job's own deadline -- it runs on
  `RESTORE_TOP_S` -- but `max_s` is absolute from the job's start, so the time
  the restore spends is time later steps no longer have. 16 drags at 1.5 s is
  24 s, 40% of the default `max_s` of 60. A job that scrolls several pages pays
  it more than once, because a `goto` restores the page it leaves as well as
  the teardown: a three-page scan can spend most of its budget putting lists
  back and then fail a later step with `out of time (max_s 60)`. Give such a
  job a larger `max_s` (ceiling `MAX_S_LIMIT`, 120 s) or one job per page.
- **Reported, and loud when it fails.** `record["restored"]` is `"not
  needed"` (no page the job dragged is still owed one), `true` (the top was
  confirmed), `false` (it dragged and could not confirm the top),
  `"unconfirmed: ..."` (the drags went up on a page with no scrollbar track:
  recorded and deliberately NOT warned about, since Workshop has no track and
  a warning there would fire on every job and stop meaning anything), or
  `"skipped: ..."` / `"failed: ..."` in words. `record["restored_on"]` is the
  page the restore last tried (mid-run or the teardown); `record["dragged"]`
  is what is still owed one and `record["unrestored"]` what was left of it at
  the end. **A page is kept per
  page**: a job that scrolls Cards and then Archaeology must not have the
  second erase the first, so `"not needed"` means no dragged page is
  outstanding rather than "the last one is fine". A restore that dragged logs
  its own `[JOB <id>] list restore: <page> at_top ...` line (distinct from the
  `scroll_top` step's wording). A restore that was **needed and did not
  succeed** also logs a `[JOB <id>] WARNING: the list scrolled on <page> was
  NOT put back (...)` line, because the next reader of the page has no way to
  know the list was left where the job scrolled it (the 2026-12-27 Workshop
  incident: three build targets read "row not found" and backed off 30 min).
- **Open question**, put to the owner 2026-12-27: when the restore fails, does
  the job report `done` or `failed`? `RESTORE_FAILURE_FAILS_JOB = False`
  today: a job's status describes its own steps, and a failed restore does not
  invalidate the captures it took; `True` would fail it, since the caller is
  the only party who can send a follow-up `scroll_top`.

A job therefore does not need a trailing `scroll_top` of its own to leave a
page clean; `scroll_top` is still what a **bottom search** needs, because it
is what proves `from_end` (`scroll_until` toward `bottom`).

### 4.6 Smaller additions

- **`expect` on every tap.** Taps are sometimes dropped by the game; the
  workflow engine added `expect` for exactly this
  (`features/workflows.py:331-345`) while `tap_seen` just sleeps 0.5 s. In a
  15-cell sweep a dropped tap makes `read_text` return the *previous* tooltip
  as a confident duplicate — a wrong answer that looks right, which is worse
  than any refusal. Default `expect: {"changed": <the verify rect>}`, reported
  per tap.
  **The default only covers taps whose result appears where they were
  tapped.** A card tap opens its tooltip *above* the rows (§4.2) and leaves
  the card patch unchanged, so the default check calls a tap that worked
  dropped — and a caller that retries a "dropped" tap taps the card a second
  time, which closes the tooltip it wanted. Any tap whose effect lands
  somewhere else must name that region: `expect: {"changed": [tooltip
  rect]}`, or an anchor-relative rect. `--dry-run` warns when a tap step on a
  page known to answer elsewhere takes the default.
  **Built 2026-12-26, without a default region**: the default described above
  calls a working card tap dropped, so a tap without `expect` reports `effect:
  "not checked"` instead. **First live run 2026-12-26 23:38**
  (`1226-2337-p23`): the tap worked, but the new-floor banner covers part of
  the tooltip, so watch the part below y 306 (docs/AGENT_JOBS.md). A change is 30 pixels or more, not a share of the
  region: rare2 and rare3 differ in one digit, 0.05 % of the tooltip.
- **`wait_until`** — a predicate plus timeout, sharing §4.5's predicates.
- **`dismiss`** — `ui_nav.locate` never taps an unknown screen, so this is
  defined as a **per-page safe point in `config/screens.py`**, confirmed by
  the frame matching the one saved before the opening tap.
- **`--dry-run`** — a `probe` endpoint (it needs `cv2`): step types, required
  keys, referenced captures exist, rects inside the frame, every **tap point**
  outside the page's `no_tap` zones, and `find` rectangles unique **in the
  capture they came from**, which would have caught the card-grid refusal at
  the desk. **`no_tap` constrains tap points only, not capture or read
  rects**: a capture that overlaps a no-tap zone taps nothing, and rejecting
  it would refuse read-only jobs over exactly the regions worth reading — the
  Archaeology stat panel is a `no_tap` box and is also the thing the reader
  reads. The one rule is `_tap_point`'s (`agent_jobs.py:157`): the point that
  is tapped is inside the rect that was checked.
  **Built 2026-12-26** as `run --dry-run` (probe op `dry_run`). It shares the
  run's own checks, so the two cannot disagree on a rule. It warns about every
  tap without `expect` that is followed by a read or a capture, because `expect`
  has no default region to warn about. It also warns about a `scroll_until` whose start
  no step right before it proves, and its
  problem checks include the `scroll_until` name/reference and x2 bounds rules.

### 4.7 From investigation to template — the loop this serves

The owner's user story, and the reason the 15-tap job matters even though
nothing should tap 15 cards routinely:

1. An agent needs to know the current card setup before adjusting the reader.
2. It sends a job: go to the Cards page, scroll to the Archaeology section,
   capture the card block.
3. **Three tiles match no known template.** It is told which three.
4. It sends three taps at those tiles, and `probe` extracts the names from
   the tooltips.
5. It cuts those three tiles into templates under the names just learned.
6. The permanent reader now recognises them **by art, with no taps at all**.

Step 3 and step 5 are the missing pieces. Both belong to `probe`, not to the
locked path, because both are pure image work on a capture already on disk:

```
agent_job.py probe <capture> --unknown GRID --against images/workflows/archaeology/cards/
agent_job.py probe <capture> --cut X1,Y1,X2,Y2 --as cards/leg2 --from <job id>
```

- `--unknown` reports which cells of a grid match nothing in a template
  directory, with each cell's best score. That is "I see 3 new images" as a
  machine answer rather than an agent eyeballing a contact sheet.
- `--cut` writes a tile into the repo as a named template, recording the job
  id, capture and rectangle it came from. Provenance matters because a
  template cut from a frame mid-animation is a future mystery; the repo
  already does this for glyphs (`tools/cut_arch_glyphs.py`) and notice
  templates (`tools/create_notice_template.py`), so this is the third
  instance of an established pattern, not a new idea.
- Neither takes the action lock, so neither can disturb the bot, and both are
  reviewable as an ordinary diff before anything runs against the game.

**Why this is worth building rather than tapping every time.** The Archaeology
card reader is positionally addressed today — `CARD_X` and `CARD_NAMES` at
`features/archaeology.py:93-96` name four cards by their left edges — and it
has been **wrong since the row grew**. The row held 7 cards on 2026-12-24 and
15 on 2026-12-26, with uneven groups, so position does not give identity and
never will again: every new card tier shifts everything to its right. Template
matching on the art is position-independent by construction, and the only
thing standing between here and there is knowing which art is which — which
is exactly what one investigative job produces.

So the acceptance test in §10 is not "tapping 15 cards is cheap". It is
"tapping 15 cards **once** is cheap, and afterwards nothing needs to tap
them".

**`goto` should be idempotent, including scroll position.** The owner's
"maybe with the navigate to arch logic included behind an *unless already
there*". `goto` already no-ops on the right page; `scroll_until` extends that
to the section, since a match on the first frame costs zero drags. The step
after a `goto` + `scroll_until` pair can therefore be written once and reused
whether the page was open or not, which is what makes step 4 above a
three-line job rather than a navigation exercise.

## 5. Result contract

Additive to today's — `_public` already drops the job echo
(`agent_jobs.py:276`), and `ended_on`, `gems_before/after/delta`,
`page_confirmed` and `waited_s` all stay.

```json
{"id": "1226-1539-fac", "status": "done", "lock_held_s": 10.6,
 "ended_on": "mine", "gems_delta": 0,
 "results": [{"step": 3, "type": "read_text", "name": "card_name",
              "text": "Polychrome Tier 1 Legendary Arch Card",
              "worst_score": 0.94, "crop": "…/03_card_name.png"},
             {"step": 5, "type": "scroll_until", "name": "section",
              "found": true, "matched": "found[0]", "box": [50, 708, 218, 736],
              "score": 0.99, "stopped_by": null, "drags": 3}],
 "refusals": []}
```

- **`status` is `done`, `failed` or `inconclusive`.** `inconclusive` is new
  and means the job ran without error but cannot answer: §4.5's
  `no_movement`, `max_drags`, or an end miss without `from_end` and `covered`
  is the case that forces it. It exists
  because the alternative is to report a question as answered — `done` plus
  `found: false` reads as "the target is not there", and an agent acts on
  that. A status that says "I do not know" is the only honest result when the
  mechanism cannot distinguish an absent target from unproven frame overlap.
  A cancelled, failed or timed-out job keeps its own status.
- **A `scroll_until` result** has one shape in every case: `type`, `step`,
  `name`, `found` (`true`, `false` or `null`), `matched`, `box`, `score`,
  `stopped_by` (`null`, `absent`, `end_of_list`, `no_movement` or `max_drags`)
  `drags`, `from_end` and `covered`. `found: false` ends the job `done`;
  `found: null` ends it `inconclusive`.
- **Partial results survive a failure**: a job that fails at step 6 still
  returns what steps 1-5 produced.
- `--quiet` prints `status`, then one `name<TAB>path` or `name<TAB>text` line
  per result. A `scroll_until` result prints
  `scroll_until<TAB>name found=... matched=... stopped_by=... drags=...
  from_end=... covered=...`, plus `box=` and `score=` when there is a match.
- Refusals keep today's shape, which is already right: the reason in words,
  the frame saved, the step number.
- **Fix in passing**: a yield retry clears `captures` (`:852`) but not
  `seen_taps` (`:672`), so taps accumulate across attempts.

## 6. CLI, help, docs, skill

- **`run` is primary** and gets the documentation: a JSON file, `-` for
  stdin, or `--step` repeated for one-liners.
- **`probe` is the second command** (§4.3) and will be the most used, because
  it needs no lock.
- **`look` stays as sugar that compiles to a job**, documented below `run`
  with `--print` to show what it compiled to. It is three keystrokes for the
  common case. If it falls out of use, delete it then.
- **`read` stays**: it calls a reader workflow, a different thing.
- **`--seen`'s metavar contains a space** (`tools/agent_job.py:268`) so
  `--help` prints it as two arguments when it takes one string. Real bug, fix
  it.
- **The `--why` placement bug was not real** — the stakeholder reported it
  from a job where no `--why` was passed at all. `build_parser()` accepts it
  in both positions. The genuine trap is that a `why` inside the JSON file
  beats `--why`; document that.
- **Docs**: `AGENT_JOBS.md` leads with `look`; it should lead with `run` and a
  worked multi-step example, plus a step-type reference table.
- **Skill**: update `obelisk-agent-jobs` so an agent reaches for `probe` and
  `run` rather than `look`. The stakeholder used `look` for hours without
  discovering `run` existed.

## 7. The job script — one decision for the owner

Both options keep the script inside the queue, the action lock, the timeout,
the `ended_on` cleanup and the incident bundles. They differ in where the code
runs.

| | **(a) lock session** | **(b) in-process `exec`** |
| --- | --- | --- |
| Where the script runs | the caller's process, calling primitives over the API | inside the bot process |
| Lock budget | **enforced** server-side, plus an idle limit (~2 s between calls) | best effort only: `max_s` is cooperative, so a loop calling no primitive holds the lock until restart |
| A script bug | stays in the caller | runs inside the bot: imports, global state, a blocked workflow thread |
| LAN exposure | no code crosses the API | must be restricted to loopback and a path on the bot host |
| Build cost | higher: session protocol, a queue-serving step, frames returned to the caller | low: load a file, bind the functions |
| Dry run | same script against recorded frames | same |

**Recommendation: (a).** The review corrected the stakeholder's objection to
it, and the correction is the deciding argument: v1 refuses an interactive
session because *the lock would be held while a model thinks*, not because of
network latency. A loopback call is about a millisecond, and the idle limit
excludes think time mechanically — so (a) bounds the lock more tightly than
(b) does, not less. Restricting (b) to loopback and a host path does close the
code-injection hole, which narrows the gap, but does not close the lock-budget
one.

**This decision can be deferred.** The script is last in the build order and
nothing earlier depends on it, provided every primitive checks the deadline
and the urgent-work flag on each call. By then there will be evidence about
whether "the loop must branch on what it read, while holding the lock" is a
real need or a hypothetical.

## 8. Propagate the primitives

Build `scroll_until`, `read_text` and the target grammar in
`core/`/`features/ui_nav.py`, then:

1. Replace the permanent workflows' scrolling, starting with the Archaeology
   Upgrades list and the Contracts ladder. Both failed this week in ways a
   multi-condition stop would have caught: the Archaeology reader logs
   `0 scroll(s)` for both "never walked" and "walked and found nothing", and
   the contracts `stop_below_locked` test could not tell a maxed hidden row
   from a row under a locked badge — which silently deleted an entire buying
   pass.
2. Give the existing readers `scroll_top` instead of assuming a top.
3. One implementation, both callers, so a scrolling fix is one fix.

## 9. Invariants

Non-negotiable; breaking one is out of scope. Corrected against
`config/screens.py` — **capture-only is Prestige, Store and Options**
(`:119`, `:125`, `:136`); Cloud and Obelisk are *unreachable*, which is a
stronger and different thing.

- a fresh frame immediately before every tap;
- **no tap on an unconfirmed page**, and never on the mine;
- `no_tap` zones and capture-only pages enforced on **every** target kind,
  including bare `at` — **as a constraint on tap points, not on capture or
  read rects** (§4.6);
- **a page's body is `locked` unless the page is explicitly `mapped`**,
  whatever boxes it lists. v1 inferred this from the box list being empty
  (`agent_jobs.py:182`), so listing one box *unlocked the rest of the page*:
  a partial list was less safe than none, which is the opposite of what
  adding a box looks like. Six pages were exposed this way — Cards (Gild),
  Contracts (the floor button, Auto Complete, the top of Respec), Sell (the
  row locks), Stats (Export Stats), Archaeology (the Idols tab's "Epic Idol"
  button spends fragments; the boxes were drawn from the Upgrades tab), and
  Craft, unchecked for want of a recorded frame. A page with tabs is mapped
  only when every tab is. Mapping is a decision someone makes per page, not a
  side effect of editing a list;
- refusals say why, in words, and save the frame;
- a job yields to urgent work and must be **restart-safe** (it reruns from
  step 1);
- **a job leaves the list where a reader expects it**: a job that dragged a
  list puts it back at its top before it ends, wherever it ended (done,
  inconclusive or failed; a cancelled job does not act, and a job that gave
  way to urgent work warns and leaves it to the rerun, §4.5), and the top is
  the target (not the offset the job found). A `goto` that leaves a page the
  job dragged restores that page first, before it clears the page and walks
  back to the mine (§4.5); the teardown prefers the page the job is on when
  that page is still owed a restore, else the last page dragged. Nothing is
  dragged unless the same page is still up, checked before **every** drag and
  not only the first (a page with no marker is held up by `ui_nav.where`
  alone, and once it closes the drags land on whatever replaced it) — and one
  missed frame is not an answer: the new-floor banner covers a page marker
  for about a second (it does on Contracts), so the check polls
  `SCROLL_MARKER_S` exactly as `_list_frame` does, or the restore would report
  "page closed" on a page that never closed. The same per-drag guard holds
  the `scroll_top` step (§4.5). The restore never raises, is bounded, and is
  reported in `restored` (§4.5); mid-run it puts the job's own deadline and
  budget back, and a failed restore never stops the `goto`;
- jobs wait out an owner pause rather than interrupting it;
- the Auto switch remains the off switch;
- `why` required on every tap;
- gem spend reported on every job;
- **no code crosses the LAN API** (§7);
- the CLI stays standard-library only — **it writes the cut files and the bot
  returns pixels**: every crop, stitch and glyph read happens bot-side where
  `cv2` lives, and the CLI never decodes an image to decide anything;
- **a template to compare with is sent by the caller**, never read from a path
  the caller names: the bot cannot see undeployed templates, and a path would
  let a LAN client probe its disk;
- **the bot returns pixels and text, never a decision**: a job reports what a
  rect said and how confidently; what that means is the caller's to judge;
- no new way to reach a page the owner has reserved.

**v1's "there is no raw tap x y" no longer holds**: §4.1 adds bare `at`, under
the constraints above. That is a deliberate change to a documented promise and
`AGENT_JOBS.md` must be updated to say so.

## 10. Acceptance

Each item needs a **named fixture test** (offline, against
`tests/data/agent_jobs/`) **and one recorded live run**; offline tests do not
prove the game.

1. **The Archaeology card read is one job**: scroll to the section, tap all 15
   cards, return 15 names as text, plus one contact sheet. Today it is four
   jobs, three PIL crops and seven frames read by eye. Preconditions: the
   read rect snapped to the label box (§4.3), `MAX_STEPS` raised, the scroll
   match exported as an anchor. **Bound the lock time** and state it.
2. `--dry-run` on that job with a deliberately ambiguous rectangle refuses at
   the desk and names the ambiguity.
3. `scroll_until` for a maxed-and-hidden row returns
   `{"found": false, "stopped_by": "end_of_list"}` with status `done` and not
   an error, **because the job named an `absent` end marker** — with two twin
   tests: one dropped drag followed by movement does *not* report
   `end_of_list`, and the same job with no end marker returns
   `stopped_by: "no_movement"` with status `inconclusive` instead of claiming
   the row is absent.
4. `tap` with `at` + `verify` taps when the patch matches in place and refuses
   when it does not, with no uniqueness requirement; and bare `at` inside a
   `no_tap` box is refused.
5. The Archaeology Upgrades reader uses the shared `scroll_until`, **and a new
   test tells "never walked" from "walked and found nothing"** — the current
   suite passing proves nothing, since it passes today.
6. A dropped tap is detected by `expect` and reported, not silently read as
   the previous cell's text.
7. A yield mid-sweep is handled and the restart is clean.
8. **The loop closes (§4.7)**: after the investigative job, `probe --unknown`
   reports zero unknown tiles, the Archaeology card reader identifies all 15
   cards **by template rather than by position**, and a test proves it still
   does when a new tier is inserted in the middle of the row — which is the
   failure `CARD_NAMES` had. *Reader and test built 2026-12-26 (cards named by
   the sprite's own pixels). Live: the `arch_read` of 2026-12-26 20:29:33 named
   all 15 cards with no card failures. `probe --unknown` has not run live yet.*
9. Every new primitive has a test that fails when the primitive is reverted
   (wiring) **and** a second test with a different input class (generality).
   Both: on 2026-12-26 a revert-check passed on a coarse grid that silently
   dropped every Luck-25 split, and only a second input set found it. Record
   where the revert run is logged.

## 11. Build order

1. **`probe` + `read_text` + `--unknown` + `--cut` + CLI help + docs + skill.**
   No lock, no game, immediate value, it is the dry-run host, and it closes
   the §4.7 loop on its own for any page whose tiles are already captured.
2. **Target grammar (`anchor`/`at`/`verify`) + `expect` + `MAX_STEPS`.**
3. **`scroll_until` + `scroll_top` + propagation into the workflows (§8).**
   `scroll_top` and the assert-the-top rule should go first within this step:
   they have a live reproduction and four failed runs behind them.
   **`scroll_top` built 2026-12-26; `scroll_until` built 2026-12-27 with its
   round-2 miss-proof rules (inside `list_motion`, `from_end`, `covered`, slow
   drags); the propagation into the workflows is not.**
4. **The job script**, after the owner's §7 decision.

**`scroll_capture` completeness built 2026-12-27 (slice 3c).** A live Cards
scan cut off the first Drones row at the bottom of one frame and started the
next frame at Pets, yet reported `from_top: true` and `end_of_list: true`.
`scroll_capture` now drags with `LIST_DRAG_PX`/`LIST_DRAG_MS` (shared with
`scroll_until`), takes each frame with `_list_frame`, and records `moved_px`
and `overlap_px` on every capture after the first. A pair overlaps when
`moved_px > 0` and `overlap_px >= SCAN_MIN_OVERLAP_PX` (190 px, one Upgrades
row, the tallest row known). The last capture records `complete`: true only
when the first has `from_top` true, `end_of_list` is true and every pair
overlapped. Repeated rows (the "Unlock World 4" rows at the end of Contracts)
give `moved_px: null`, so a full Contracts scan is `complete: false`. Default
`max_frames` is 12 (maximum 16), `max_s` 60 (limit 120 unchanged), and
`--quiet` adds `overlap_px=...` and `complete=false` only when they apply.
`list_at = "end"` after a scan that saw the end is unchanged whatever
`complete` says. First live scan: job 1227-0452-ah2 (`docs/AGENT_JOBS.md`).

## 12. Review log

Settled between the stakeholder and the reviewer, recorded so the owning
session does not relitigate:

- **Locate/aim/verify split (§4.1)** — reviewer's; the first draft's offset
  taps broke `_tap_point`'s "what was checked is what is tapped" rule.
- **No `tap_grid` step (§4.2)** — reviewer's; it is control flow in JSON.
- **`probe` (§4.3)** — reviewer's, and the best idea in the review: the
  stakeholder had forced pure image processing into the locked path.
- **Glyph coverage — three readings, two wrong.** The reviewer claimed the
  `large` set lacks `T`, `N`, `O`, `B`, `f`, `w`; it does not (that is the
  `small` set, mislabelled). The stakeholder then measured 25 of 30 and
  blamed two sub-0.80 glyphs. The owning session's prototype settled it: a
  rect snapped to the label box reads 30 of 30 at 0.882 on the unchanged
  font, so the remedy is in the crop, not the templates (§4.3). Each round
  kept the conclusion "the read fails" and changed the cause; **the symptom
  names the glyph layer and the defect was never there.**
- **Two dropped drags are `inconclusive`, not `end_of_list` (§4.5, §5)** —
  CodeRabbit's, accepted: two consecutive zero-displacement drags are
  indistinguishable from a stopped list, and reporting `done`/`found: false`
  turns a lost drag into "the target does not exist".
- **`expect` must watch where the answer appears, not where the tap landed
  (§4.6)** — CodeRabbit's, accepted: the card tooltip opens above the rows,
  so the default verify rect calls a working tap dropped, and the retry
  closes the tooltip.
- **`no_tap` bounds tap points only (§4.6, §9)** — CodeRabbit's, accepted:
  the Archaeology stat panel is both a `no_tap` box and the thing the reader
  reads, so checking capture rects against it would refuse read-only jobs over
  the most valuable regions.
- **A page body is `locked` unless `mapped` (§9)** — the owning session's
  finding on its first pass, accepted and built as PR 0: v1 inferred the body
  lockout from an *empty* box list, so listing one box unlocked the rest of
  the page. Five pages were exposed, Cards' Gild button among them.
- **`--why` bug** — withdrawn by the stakeholder; it was not reproducible and
  the original report came from a job that passed no `--why`.
- **`expect` per tap (§4.6)** — reviewer's.
- **Convergence with workflow JSON (§3)** — the stakeholder's "merge later if
  it proves easy" was dropped for the reviewer's reason.
- **§7 placement** — the stakeholder objected to a lock session on the
  grounds that it holds the lock across round trips; the reviewer showed v1's
  objection is to *think time*, not latency, and that (b)'s lock budget is the
  weaker one. Recommendation (a), decision deferred to the owner.
