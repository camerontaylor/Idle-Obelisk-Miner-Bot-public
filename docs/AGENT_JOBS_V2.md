# Agent Jobs v2 — ad-hoc instrumentation (spec, not built)

Status: **reviewed draft**, 2026-12-26. Written by the Archaeology session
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
  a row hides or the list coasts one pitch, an identical cell sits at the same
  spot. The harm is a wrong read reported as verified, not a wrong spend. So
  still compute the runner-up, do not refuse, and report
  `identity: "position"` with both scores.

(`tap_named` takes a *name* from `config/screens.py`, not a template path —
a path is `click_template`, which v1 refuses. The first draft's
`archaeology/idols_tpl.png` example was wrong twice over: the tabs are xy
taps and that file does not exist.)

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

This alone removes the twelve steps the card read cost today, and it is also
the honest home for `--dry-run` (§4.6), because the uniqueness check needs
`cv2` and the CLI is standard-library only and must not `uv run` in the live
checkout.

`read_text` remains as a **job step** for text the job has not captured yet:

```json
{"type": "read_text", "rect": [90, 230, 840, 290], "font": "auto",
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
  two best candidates and their scores. Three times on 2026-12-26 a sub-0.80
  near-miss presented as a total failure — the `6` at 0.796 that blocked every
  plan run, and `d` at 0.749 and `C` at 0.774 in these tooltips — and each
  diagnosis needed a bespoke script.
- `rect` accepts the §4.1 target grammar.

**Precondition for the acceptance test.** Measured against the real frame, the
Cards tooltip is the `large` font and reads 25 of 30 glyphs:
`'Stan?ar? Tier 2 Legen?ary Arch ?ar?'`. Only `d` (0.749, against `h` at
0.745) and `C` (0.774, out-ranked by `L` at 0.784) fail. Cut both with
`tools/cut_arch_glyphs.py` from the fixtures in
`tests/data/agent_jobs/` — and note that new templates need a **bot restart**,
because `mono_text.templates()` caches per font for the process lifetime
(`core/mono_text.py:34`).

### 4.4 `capture` — rectangles, names, contact sheets

```json
{"type": "capture", "name": "tooltip", "rect": [40, 200, 900, 480]}
```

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

Flaky scrolling is the biggest source of failed reads, including two
Archaeology failures today. The step takes **several conditions at once**,
because the honest stopping rules are plural — maxed rows hide, so "it is not
here" is a normal outcome:

```json
{"type": "scroll_until", "toward": "bottom",
 "found": [{"text": "Archaeology", "rect": [0, 150, 460, 1560]},
           {"template": "archaeology/cards_section_tpl.png"}],
 "absent": [{"text": "Misc", "rect": [0, 150, 460, 1560]}],
 "max_drags": 8, "name": "arch_section"}
```

- **One predicate type, shared.** A predicate is a pure function from a frame
  to a match or nothing, in three kinds: a capture plus rectangle, a repo
  template, or text within a named rectangle. `wait_until` and a tap's
  `expect` take the same objects. (Not the workflow engine's condition
  registry, which takes workflow context and bot state.)
- **Flat lists, no combinators.** No `any`/`all`/`not` nesting. Both lists
  mean "any of". If both match on one frame, `found` wins.
- **`end_of_list` and `max_drags` are the primitive's own rules and always
  on**, never caller-supplied conditions — a caller must not be able to omit
  end-of-list detection by leaving it out of a list.
- **`toward: "top" | "bottom"`**, not `direction`: `core/scroll.py:31` means
  finger movement by that word and the inversion is a trap.
- **A dropped drag must not look like the end of the list.** This is the
  actual flakiness. Measure displacement by matching a band of the previous
  frame in the new one; end-of-list is **two consecutive zero-movement
  drags** or a positive end marker. The 18x32 signature has 50 px cells and
  can miss a uniform list that moved one row pitch, so it is not sufficient.
  Measured displacement also gives overlap-free stitching of scroll frames.
- **Re-check the page marker after every drag**, as the Archaeology reader
  does.
- The job must be able to supply the drag strip, or take the page's.
- **Export the match box as an anchor**, or §10 item 1 cannot place its grid.

Returns `{"found": true, "matched": "text:Archaeology", "box": [...],
"stopped_by": null, "drags": 3, "displacement": [0, -412]}`.

**When `found` is false the job stops there with status `done`**, the result
says how many steps ran, and nothing later executes. Steps anchored on a
match that did not happen cannot run, and this is the only implicit branch the
flat format has; it is stated here rather than left to be discovered.

Add **`scroll_top`** (drag to the top and confirm it stopped moving) as its
own step. This is a **fix with a reproduction, not a nicety**: on 2026-12-26
an `arch_read` left the Archaeology Upgrades list scrolled down, and because
the reader locates the stat panel by the "Stat Points:" line near the top,
**four consecutive `arch_apply` runs failed** with "Archaeology Upgrades list
did not show" over 40 minutes. Nothing scrolled back and nothing asserted the
top, so the state was sticky and the error blamed the list. The eventual fix
was to run a `scroll_capture` purely for its side effect.

**Document that `scroll_capture` already scrolls to the top** (six fast drags,
`agent_jobs.py:717`) so a caller does not pay for both. `scroll_top` is for
the case where the top is wanted *without* capturing the list, and
`scroll_capture` should be implemented in terms of it once it exists.

**The rule this implies, which belongs in `AGENT_JOBS.md` as well:** scroll
position is shared mutable state between jobs, with no owner. A job that
scrolls a page can break a workflow that reads it forty minutes later, and no
log connects the two. Every reader must therefore **assert the top when it
starts** rather than hope — asserting is better than restoring on exit,
because the reader that needs the top is the one that should pay for checking
it, and an exit path can be skipped by a failure or a yield.

### 4.6 Smaller additions

- **`expect` on every tap.** Taps are sometimes dropped by the game; the
  workflow engine added `expect` for exactly this
  (`features/workflows.py:331-345`) while `tap_seen` just sleeps 0.5 s. In a
  15-cell sweep a dropped tap makes `read_text` return the *previous* tooltip
  as a confident duplicate — a wrong answer that looks right, which is worse
  than any refusal. Default `expect: {"changed": <the verify rect>}`, reported
  per tap.
- **`wait_until`** — a predicate plus timeout, sharing §4.5's predicates.
- **`dismiss`** — `ui_nav.locate` never taps an unknown screen, so this is
  defined as a **per-page safe point in `config/screens.py`**, confirmed by
  the frame matching the one saved before the opening tap.
- **`--dry-run`** — a `probe` endpoint (it needs `cv2`): step types, required
  keys, referenced captures exist, rects inside the frame and outside the
  page's `no_tap` zones, and `find` rectangles unique **in the capture they
  came from**, which would have caught the card-grid refusal at the desk.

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
             {"step": 5, "type": "scroll_until", "found": true,
              "matched": "text:Archaeology", "drags": 3}],
 "refusals": []}
```

- **Partial results survive a failure**: a job that fails at step 6 still
  returns what steps 1-5 produced.
- `--quiet` prints `status`, then one `name<TAB>path` or `name<TAB>text` line
  per result.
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
  including bare `at`;
- header and tab bands only where no boxes are listed;
- refusals say why, in words, and save the frame;
- a job yields to urgent work and must be **restart-safe** (it reruns from
  step 1);
- jobs wait out an owner pause rather than interrupting it;
- the Auto switch remains the off switch;
- `why` required on every tap;
- gem spend reported on every job;
- **no code crosses the LAN API** (§7);
- the CLI stays standard-library only;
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
   jobs, three PIL crops and seven frames read by eye. Preconditions: the `d`
   and `C` glyphs cut (§4.3), `MAX_STEPS` raised, the scroll match exported as
   an anchor. **Bound the lock time** and state it.
2. `--dry-run` on that job with a deliberately ambiguous rectangle refuses at
   the desk and names the ambiguity.
3. `scroll_until` for a maxed-and-hidden row returns
   `{"found": false, "stopped_by": "end_of_list"}` and not an error — **with
   a twin test** that one dropped drag followed by movement does *not* report
   `end_of_list`.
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
   failure `CARD_NAMES` has today.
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
**
4. **The job script**, after the owner's §7 decision.

## 12. Review log

Settled between the stakeholder and the reviewer, recorded so the owning
session does not relitigate:

- **Locate/aim/verify split (§4.1)** — reviewer's; the first draft's offset
  taps broke `_tap_point`'s "what was checked is what is tapped" rule.
- **No `tap_grid` step (§4.2)** — reviewer's; it is control flow in JSON.
- **`probe` (§4.3)** — reviewer's, and the best idea in the review: the
  stakeholder had forced pure image processing into the locked path.
- **Glyph coverage** — reviewer claimed the `large` set lacks `T`, `N`, `O`,
  `B`, `f`, `w`; it does not (that is the `small` set, mislabelled). The
  measured result replaced both positions: the font is `large`, 25 of 30
  glyphs read, `d` and `C` are sub-0.80 near-misses. **The conclusion stood,
  the reason did not, and the remedy changed completely** — cut two glyphs
  rather than build a set.
- **`--why` bug** — withdrawn by the stakeholder; it was not reproducible and
  the original report came from a job that passed no `--why`.
- **`expect` per tap (§4.6)** — reviewer's.
- **Convergence with workflow JSON (§3)** — the stakeholder's "merge later if
  it proves easy" was dropped for the reviewer's reason.
- **§7 placement** — the stakeholder objected to a lock session on the
  grounds that it holds the lock across round trips; the reviewer showed v1's
  objection is to *think time*, not latency, and that (b)'s lock budget is the
  weaker one. Recommendation (a), decision deferred to the owner.
