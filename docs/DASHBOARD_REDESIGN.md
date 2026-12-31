# Dashboard redesign

Status: design and plan final, 2026-12-31. All six PRs are built (2027-01-01).
The clickable mockup is
[mockups/dashboard-redesign.html](mockups/dashboard-redesign.html): open it in a
browser from this checkout. It uses the icons in `web/static/images/game/`, holds
sample data and sends no request.

## Owner decisions (2026-12-31)

1. Pause may be smaller: "Presence is key, but doesn't need to be extreme."
2. Resources goes under More. "Biggest value of resource feature is that it
   populates target displays", so amounts belong on the targets.
3. Preact on Targets: "It's the model I think in."
4. The star tag widget needs refinement, not a component library.

## What is wrong today

Measured in `tools/dashboard_preview.py` at 390 x 844 with a replay of the live
state. Targets was measured with the live list, which the preview does not load
by itself (fixed in PR 1).

| View | Height in screens | Controls | Under 40 px high or 32 px wide | Text under 12 px |
|---|---|---|---|---|
| Home | 3.4 | 42 | 21 | 78% |
| Targets | 2.9 | 244 | 81 | 55% |
| Workflows | 3.0 | 55 | 18 | 77% |
| Resources | 5.4 | 1 | 0 | 36% |
| Settings | 2.1 | 30 | 10 | 96% |
| More | 1.4 | 16 | 13 | 95% |

1. **Too many places.** Eight tabs do not fit: "More", which carries the notice
   badge, is cut off.
2. **Home is a control panel.** Most of its 42 controls are settings that rarely
   change. It does not name the current target.
3. **Targets hide amounts the bot knows.** `tgtCosts` prints only names until some
   "need" was read, although "have" is there. Live, five of the seven targets
   that are switched on and not done showed no amount.
4. **Internals show through.** "last: if template_visible('pins/craft_pin_tpl'
   thr=0.9)", "roman_vein_spawn_rate needs unlock_roman_veins 1 first",
   `veins_unlocked_to`, `target_veins`.
5. **No visual system.** Almost 40 font sizes, more than ten corner radii. Orange
   means Run, paused, restart and ordinary log lines.

## The design

### Places

A bottom bar with Pause in the middle replaces the tab row and the pause dock.
From 1100 px it is a left rail with Pause at its foot.

| Place | Holds |
|---|---|
| **Now** | floor and why, the active target's cost bars, strategy, bomb row in use, next targets, what the bot did |
| **Plan** | Run (activities), Targets, Bombs, Archaeology |
| **Activity** | Workflows, Log, Report |
| **More** | Resources, Notices, Settings, Workflow editor, Diagnostics, Restart |

An unread notice puts a badge on More. Old hashes (`#targets`, `#log`,
`#resources`, ...) open the matching place.

### Interaction rules

- **Lists show, sheets edit.** A row is one tap target. Tapping it opens a bottom
  sheet (native `<dialog>`; centred on a wide screen).
- **One saving rule.** A control on a page applies at once. A sheet applies on
  Save and sends only the fields that changed.
- **One control per activity.** An activity expands to its own settings, so the
  switch sits beside them. The Targets page keeps its copy.
- **Pause** is 116 x 52 px, amber, on every view; green Resume while paused. The
  header says when it pauses or resumes. Pausing and Offline stay distinct.

### Target rows

| Known | Shown |
|---|---|
| have and need | icon, `202e12 / 447e12`, green when met; bars on Now and in the sheet |
| have only | icon and have; the sheet says the cost is read when the target comes up |
| only an old reading (stale, or before the last prestige) | the last value, dimmed, with its age |
| nothing (Warfront veins, MVPD-1988, Ransomite today) | the name |

Done and Off targets fold into one line each. Dragging the number still reorders,
and the arrow keys still work on it.

### Star priority widget

The value, the API and `tagListApply` stay as they are. Refinements:

- Names and icons instead of keys: "Zone a target needs", not `target_veins`.
- The position number leads each chip; "earlier" and "remove" stay on the chip.
- **Add** opens a sheet with the groups as buttons. Several tags can be picked in
  order, numbered as picked, and saved once, so the bot does not change floor
  between two taps.
- A hint when an order tag has something after it: "Cheapest star nearly always
  decides. What follows only breaks ties." ([STAR_PRIORITY.md](STAR_PRIORITY.md))

### Visual system

| Token | Values |
|---|---|
| Text | 12, 14, 16, 20, 30 px; system font, tabular figures; monospace only in the raw log |
| Radius | 8, 14, full |
| Tap target | 44 px |
| Colour | green on or met, blue can be pressed, amber pause or waiting, red destructive |
| Icons | Lucide for actions (ISC, some MIT; only those used, as inline SVG); game pixel art for things |

## Libraries

| Choice | Decision |
|---|---|
| Own tokens and components | Yes |
| Preact with hooks and htm | Yes, for Targets first, then new views |
| Component library (Web Awesome, Tabler, Bootstrap, shadcn/ui, ...) | No: it restyles the same structure, and React ones need a build step |

**How Preact is loaded.** One vendored file, `htm/preact/standalone.umd.js` from htm
3.1.1 (13 KB, 5 KB compressed). It defines `htmPreact` with `html`, `render` and
the hooks. No JSX and no build step. It contains Preact 10, not 11; there is no
need for 11 here. It loads in Node's `vm`, so tests keep their current form.

**Tested on 2026-12-31** in Chrome with a small page that redraws like the 5 s poll:

- The focused field, its focus and the pressed button survive a redraw and a
  reorder. Today's code needs guards for each of these.
- Typed text does **not** survive: an input bound to the server value went from
  "7" back to "5". Every field therefore keeps a local draft until it is saved.
- Rows can still move under a finger. The pointer guard stays.

**Conventions.** Logic without markup lives in a store file (requests in order,
drafts, stepper delay, busy guard); components only draw and call it. Lists use the
upgrade id as `key`. No `dangerouslySetInnerHTML`.

## Plan

One PR per step, in this order. Each works alone and can be deployed alone.

### PR 1: say what is known (built 2026-12-31)

- `features/targets.py` `cost_status`: add `last` and `age_s` for a value that
  `game_data.balance` rejects. Display only; no decision reads them.
- `dashboard-targets.js`: show have without need, and the last value.
- `features/target_queue.py` `waits_for`: the label from the catalogue, not the id.
- `features/workflows.py` `_note_hit` for a matched branch: the dashboard says
  "ran"; the log keeps the condition.
- XP: "39% through level 254". The eighth tab fits.
- Socket.IO client in `web/static/` instead of cdnjs.
- `tools/dashboard_preview.py --from` also copies `/api/targets`.
- Tests: `test_targets`, `test_dashboard_targets.cjs`, `test_dashboard_status.cjs`,
  `test_dashboard_resources.cjs`, `test_dashboard_shell.cjs`.

Done when every live target that is on shows an amount for each resource the bot
has read since it started (the balances are not kept across a restart; gold and gems are).

### PR 2: visual system (built 2026-12-31)

- Tokens in `dashboard.css`; font sizes and radii mapped to them; colour meanings
  applied; shared switch, button, row and sheet; Lucide icons.
- No change of layout or behaviour.

Done when the stylesheet has only the token sizes and each view was compared
before and after at 390 and 1440 px.

As built: the tokens and shared classes are listed at the top of `dashboard.css`;
`dashboard-icons.js` has the icons (`icon('name')`), `dashboard-sheet.js` the sheet
(`openSheet`, `closeSheet`); `tests/test_dashboard_visual.cjs` holds the rules.
Differences from the text above: 11 of the 17 Lucide icons come from Feather and are MIT, so
the file carries both licences; `--s3` is a little lighter than in the mockup so
that a grey button shows on a row. A toast is drawn under an open modal
sheet (the browser's top layer): a sheet shows its own save error.

### PR 3: Targets in Preact (built 2027-01-01)

- Vendor `standalone.umd.js` with its licence.
- Split `dashboard-targets.js` into `dashboard-targets-store.js` and
  `dashboard-targets-view.js`: rows, sheet, Add sheet, Off and Done folds.
- The API does not change, except that a sheet sends one PATCH with several fields.
- Keep every rule the current file documents: changes in order, steppers flushed
  before Mark as done, no redraw while a finger is down.
- Tests: the existing cases run against the store. New ones: a draft survives a
  poll, Save sends only changed fields. Add new test files to the Windows list in
  `.github/workflows/tests.yml`.

Done when it passes with real pointer events in the preview: drag, type during a
poll, one tap on Save. **Decision point:** if it reads better than what it replaced,
Now, Run and Bombs are also written in Preact. Otherwise they stay plain.

**As built.** The stepper delay is gone: steppers exist only in the sheet, where Save
sends. While a number is dragged the rows shift with a transform, because moving their
elements would end the pointer's hold; the order changes on the drop.

**Result of the decision point: use it for Now, Run and Bombs.** It is not shorter:
386 lines became 499, with the sheets, the search and the new drag. It is easier to
follow. Gone are the per-row markup cache, the hand-written matching of rows to
elements, the check for a field being edited, the stepper timers and their flush, the
list of values on their way and the 100 ms retry of a redraw. Left are the finger hold and
the request order, both in the store and tested without a browser. The gain comes from
drafts and changing lists, so Bombs profits most, Run less, and Now mainly because it
shares the target components. Views that only show text (Log, Report, Resources) gain
nothing and should stay as they are.

### PR 4: navigation and Now (built 2027-01-01)

- Bottom bar, rail, hash redirects, header status line, Now.
- Now reuses the target components of PR 3.
- "What it did" comes from the hits the workflows already record.
- `test_dashboard_shell.cjs` changes with the shell. Pause tests stay as they are.

**As built.**

- The cards moved to their places unchanged; PRs 5 and 6 rework them. The status tiles and
  the game screen of the old Home are under More.
- Navigation is links with a hash per view. Back returns to the view and to where it was left.
- "What it did" has one line per workflow, its latest hit and today's count. The bot stores
  only that, so it is not a history. A true history needs a change in the bot.
- The header gives the time of the automatic resume while paused. It cannot say how long the
  current action still takes: "finishing the current action".
- On a phone held sideways the bar is 52 px high and Pause 44 px.
- Pause drops a second tap within 0.6 s: with a fast bot the second tap of a double tap
  resumed. The two-button dashboard had the same fault.

### PR 5: Run, stars and Bombs (built 2027-01-01)

- Activities that expand; the star widget refinements; bomb rows with sheets,
  including the floor steps, which the mockup does not draw.
- `strategies.LAYOUT` stays the source of names and order.
- Labels and icons for tags come from the registry payload, not from the script.

**As built.** 2189 lines in four files became 1453 in seven (`dashboard-ui.js` is shared
with Targets). `LAYOUT` is now a list of rows with their settings instead of sections, so
each control is on the Run page once. The live settings have plain names and texts of
their own (`registry.QUICK`). What differs from the preset is one list under the
strategy, not a mark on each row. The bomb past the last vein floor is set in the
defaults sheet only.

### PR 6: Activity, Settings, More (built 2027-01-01)

- Workflows, readable log with a switch to the raw one, report.
- Settings by name with the key in the detail; only "needs a restart" is marked.
- Diagnostics on their own page; Reset statistics moves away from the add button.
- The workflow editor and the incident viewer get the new style, no rewrite.

**As built.**

- Workflows is Preact with a sheet per row. Each shipped workflow has a sentence of what it
  does (`config/workflow_summaries.py`); one made in the editor shows its own description.
- Names of settings are in `config/setting_names.py`, for registry and hand-written sections alike.
- On a phone Resources opens only the newest world of ores; the others are one tap away.
- The log shows the latest result per workflow, not a history, and says so.
- Gone: the Gem and Actions buttons of the statistics card, which only hid parts of it, and
  folding the report, statistics and notices cards.

## Result

Measured like the table at the top (390 x 844, replay of the live state). Controls are
counted without the bar and the header. "Under 40 px" on Run is three number fields inside
steppers whose buttons are 44 px.

| View | Height in screens | Controls | Under 40 px high or 32 px wide | Text under 12 px |
|---|---|---|---|---|
| Now | 1.7 | 9 | 0 | 0% |
| Run | 2.1 | 31 | 3 | 0% |
| Targets | 1.3 | 54 | 0 | 0% |
| Bombs | 1.2 | 11 | 0 | 0% |
| Archaeology | 2.3 | 15 | 0 | 0% |
| Workflows | 3.0 | 89 | 0 | 0% |
| Log | 1.4 | 4 | 0 | 0% |
| Report | 1.7 | 10 | 0 | 0% |
| More | 1.0 | 6 | 0 | 0% |
| Resources | 2.9 | 5 | 0 | 0% |
| Notices (5 saved) | 1.7 | 7 | 0 | 0% |
| Settings | 1.9 | 29 | 0 | 0% |
| Workflow editor | 2.8 | 154 | 0 | 0% |
| Diagnostics | 1.0 | 6 | 0 | 0% |

Workflows is as tall as before because a row has three lines to read; its controls are
the row, Run now and the switch of each workflow.

### Later, separate: costs of waiting targets

Costs are read when the bot opens the page for a target. While the page is open,
the same screenshot may show rows of other listed targets, and reading them too would
fill in "need" without a tap. This changes the bot, not the dashboard: check on
saved page crops first, then give it its own PR.

## Rules for every step

- Pause sends `automation_pause` / `automation_resume`, never a toggle, and waits
  for the state to confirm.
- Rows never move or redraw under a finger. Leaving a field never redraws the
  button being pressed.
- Prestige, restart, Remove and Mark as done ask for confirmation.
- Existing settings, their keys and the APIs keep working.
- Check with `node --test tests/*.cjs` and the preview at 390 and 1440 px. Never click
  on the live dashboard. Deploys that restart the bot are agreed with the automator.
