# Design: agent jobs (ad hoc game reads through the workflow queue)

Status 2026-12-25: **live.** PR 1 is deployed and its first job ran against the game at 16:30. Requested by the owner
2026-12-25: agents should queue their own clicks and captures in the bot's
normal queue and lock, instead of asking for a pause and tapping by hand. The
owner answered all three decisions below with yes the same day ("submit when
needed/useful", "new tabs fine, can adjust and experiment as needed", and
paused operation stays separate: "this allows seamless interop"). "Build plan"
below says what is built.

## Summary

- An agent describes a short **job** (go to a page, open a tab, capture it) and
  submits it with one command. The command waits and prints the file paths.
- A job runs as an ordinary workflow run: same queue, same action lock, same
  pause rule. The bot keeps playing before and after it.
- **One new workflow, `agent_jobs`, with one step that works through a list of
  jobs.** `target_upgrade` already works this way for the build targets.
- **Jobs look; they do not buy.** An agent can tap named buttons, or "the thing
  I saw at this spot in that capture". The one exception is
  `tap` with `at` alone, which checks only that the right page is open.
- Every job always ends with the bot back on the mine, or says that it did not.

## Why not a pause

| | Pause and tap by hand | Agent job |
| --- | --- | --- |
| Automation stopped | Until someone resumes. All four pauses in the log of 24-25 Dec ran the full 15 min to auto-resume | Only while the job runs. A full `arch_read` (menu, popup, list, cards) took 20 s |
| Wait to start | Up to the end of the current action, then a request to the owner | Queue wait of 928 triggered runs, 24-25 Dec: median 0 s, 90% at most 4 s, longest 38 s |
| Wrong-screen taps | Relies on the agent checking first (12 Dec: a tap meant for the bag hit the speaker button) | The engine checks before every tap |
| Left in a menu | Possible | The engine closes it |

### No interactive session

The other obvious shape is "take the lock, let the agent look and tap, then
release". It is rejected: the lock would be held while a model thinks, often
longer than the taps take. Instead, **each job starts again from the mine and
replays its way in**. Navigation costs a few seconds, so exploring is a series
of short jobs, and the bot plays between them.

## What an agent does

The CLI is `tools/agent_job.py`. It uses only the Python standard library, so
`python3 tools/agent_job.py ...` works on every host. It must not need `uv run`:
in the live checkout that can sync the running bot's environment.

**Before a live job.** Every live job holds the bot's action lock and may cost
contracts (not established, no figure). Ask for saved captures and `--dry-run`
first, combine the questions into one job, and keep it short. Longer queue
waits and exit code 3 are normal while Craft + Buy runs every 60 s.

```text
run FILE | - | --step JSON    one job of several steps: the main command
run ... --dry-run             check that job now, without queueing it
probe CAPTURE --read RECT     the text in a rectangle of a capture you already have
probe CAPTURE --find RECT     is that rectangle unique in the capture?
probe CAPTURE --unknown GRID  which cells of a grid match no known template?
probe CAPTURE --cut RECT      save a rectangle as a template in your checkout
pages                         pages, their named taps, and readers with the age of their data
look PAGE [options]           shorthand for the common job: go to a page and capture it
read READER                   run an existing reader (arch_read, currency_panel, stats_export)
wait ID | list | cancel ID
```

`look` options: `--tap NAME` (a named tap), `--seen CAPTURE X,Y --why TEXT` (see
"Tapping something new"), `--scroll` (capture a whole list). Both taps repeat,
with a capture after each: first every `--tap`, then every `--seen`, whatever
their order on the command line. Use `run` to mix them. `--print` shows
the job it would submit, as a start for a `run` file. `run --print` does the
same for a job built from `--step`.

`--quiet` (on `run`, `look`, `read` and `wait`) prints the status, then one line
per text and per capture: the name, a tab, the value. A `scroll_top` result is
one line (`at_top`, `why`, `drags`, and the thumb when one was seen). A
`scroll_until` result is one line:
`scroll_until<TAB>name found=... matched=... stopped_by=... drags=...
from_end=... covered=...`, with `box=` and `score=` when there is a match and
`nearest=` for the best score that was no match. A
scan whose first capture has
`from_top` false or null prints `from_top=false` or `from_top=null` after its
path. A capture whose pair did not overlap prints `overlap_px=...` after its
path, and a last capture with `complete` false prints `complete=false`; a good
scan prints nothing extra. It still prints `error`, an `ended_on` other than
the mine, and a negative `gems_delta`.

### Example: one job, several answers

Open a page, choose the tab, read a line and keep the picture. Plan the steps
together: every job starts again from the mine.

```text
$ python3 tools/agent_job.py run --quiet --why "row costs on Upgrades" \
    --step '{"type": "goto", "page": "archaeology"}' \
    --step '{"type": "tap_named", "name": "upgrades"}' \
    --step '{"type": "read_text", "rect": [170, 320, 650, 460], "name": "row1"}' \
    --step '{"type": "capture", "name": "upgrades"}'
done
row1      Max Stamina +2, | Stamina Mod Chance +0.05% | +2/+0.05% > +4/+0.10%
row1      /Users/.../temp/agent_jobs/1226-1810-a1c/01_row1.png
upgrades  /Users/.../temp/agent_jobs/1226-1810-a1c/02_upgrades.png
```

A `why` inside a job file wins over `--why`.

### Example: find the Archaeology section, then tap a card

The capture `1225-0951-k3f/cards` from an earlier job supplies the section
label. `scroll_top` puts the list at a known start (without it a bottom miss is
inconclusive). `scroll_until` drags down until the section appears and saves
that frame as `section`. The tap does **not** use `section` as its anchor: the
`scroll_until` name is only the saved frame, and nobody knows its pixels before
the job runs. Both the condition and the tap anchor use the earlier job's
capture and the same rectangle.

```text
$ python3 tools/agent_job.py run --quiet --why "open the Archaeology section" \
    --step '{"type": "goto", "page": "cards"}' \
    --step '{"type": "scroll_top"}' \
    --step '{"type": "scroll_until", "toward": "bottom", "name": "section", "why": "find the Archaeology section", "found": [{"capture": "1225-0951-k3f/cards", "rect": [50, 708, 218, 736]}]}' \
    --step '{"type": "tap", "why": "open the Archaeology section", "anchor": {"capture": "1225-0951-k3f/cards", "rect": [50, 708, 218, 736]}, "at": [116, 851], "verify": {"rect": [80, 798, 153, 904]}}'
```

### Texts in the result

Every `read_text` step adds an entry to `results`: `step`, `name`, `text`,
`worst_score`, `unknown` (the number of "?"), `doubtful` (letters read as "?" or
with a lead of less than 0.10 over the second-best letter) and `crop`, the path
of the picture. Texts read before a later step failed are kept. A job that gave
way to urgent work starts again, and only the last attempt's entries remain.

A `scroll_until` step adds an entry to `results` with the same keys in every
outcome: `step`, `type`, `name`, `found` (true, false or null), `matched`
(`found[0]`, `absent[1]` or null), `box`, `score`, `stopped_by` (null,
`absent`, `end_of_list`, `no_movement` or `max_drags`), `drags`, `from_end` and
`covered` (both booleans), `moves` and `nearest`. `found: true` saves the matched frame as the named
capture and the job goes on. `found: false` (`absent`, or `end_of_list` when
`from_end` and `covered` are both true) means the list was seen to its end: the
job ends `done` and later steps do not run. `found: null` (`no_movement`,
`max_drags`, `end_of_list` without `from_end` and `covered`, or any miss after a
near match, see `nearest` [below](#scroll_until)) ends it
`inconclusive`, never `done`, because "not seen" must not read as "not
there"; the last frame is saved. `absent` is the caller's own statement and
is false/done regardless of coverage, unless a near match came before it.

A `scroll_top` step adds an entry to `results`: `step`, `type`, `at_top`
(true, false, or null when the page has no scrollbar or no thumb was seen),
`why` (`thumb`, `drag limit`, `not moving` or `no scrollbar`), `drags` and `thumb` (the
thumb's top and bottom y, or null). **The result of the job itself** also has
`restored` and `restored_on` for the list restore (at the teardown, and before a `goto` leaves a page the job dragged) (above):
`restored` is `not needed` (no page the job dragged is still owed one), `true` (the top was confirmed), `false` (it dragged and could not confirm the top), `unconfirmed: ...` (the drags went up on a page with no scrollbar track, so the top cannot be shown either way — recorded, and deliberately NOT warned about, or the warning would fire on every job on such a page), or `skipped: ...` / `failed: ...` in words; `restored_on` is the page the restore last tried (mid-run at a `goto` or at the teardown), or null.
`dragged` lists the pages whose lists are still owed a restore (empty when
nothing is), and `unrestored` is what was left of that when the job ended —
non-empty there is what the WARNING names. The first capture of a `scroll_capture`
also has `from_top` with the same true, false or null. Its last capture has
`end_of_list`: true when the thumb stayed at the bottom of its track (on a page
without a known scrollbar: when two views were alike), false at `max_frames` or
when the list did not move twice with the thumb elsewhere. The second case may
still be the end: the Archaeology Upgrades rows stop with the thumb half way.
Every capture of a `scroll_capture` after the first also has `moved_px` (how
far the list moved since the frame before, null when `core/list_motion.py`
cannot tell) and `overlap_px` (list area height minus `moved_px`, null). Its
last capture has `complete`: true only when the first has `from_top` true, the
last has `end_of_list` true and every pair of frames overlapped by at least
190 px (one Upgrades row, the tallest row known); otherwise false. The view at
the end is saved once more unless its pixels show that the list did not move.

### Ask a capture first: `probe`

A question about a capture already on disk needs no job. `probe` takes no
action lock, never touches the game and does not wait in the queue, so it also
answers while the bot is paused.

```text
$ python3 tools/agent_job.py probe 1226-1539-fac/05_cards.png --read 52,190,850,390
{"op": "read", ..., "read": {"text": "Standard Tier 2 Legendary Arch Card\nCard Bonus:\n...",
 "worst_score": 0.93, "unknown": 0, "snapped": true, "lines": [...]},
 "crop": "/tmp/obelisk-probe-x7k2m/1226-1539-fac_05_cards_52-190-850-390.png"}
```

- `CAPTURE` is `<job id>/<name>`. When a job used one name for several
  captures, give the file name; a name that fits more than one is refused.
- **`--read`** finds the dark label boxes inside the rectangle and reads each
  line, so a loose rectangle is fine. The output lists doubtful letters: "?" or
  a lead of less than 0.10 over the second-best letter (`--glyphs` lists all).
  A "?" usually means the rectangle, not the font: tighten it first. A letter
  the font lacks can still win by a clear lead, so compare with the crop when
  the text matters.
- **`--find`** cuts the rectangle out and looks for it in the same capture. The
  best match is the rectangle itself; `second` is the answer. `tap_seen`
  refuses a rectangle whose second place is within `unique_margin` (0.05).
- The bot sends the pixels and the CLI writes the crop, to `--out` or a new
  private temp folder. The bot itself writes nothing.
- One probe runs at a time. `--read` takes at most 300,000 px, `--find` at most
  460x460.
- **Load on the live bot, measured 2026-12-26 20:28-20:30:** none that shows in
  the frame loop. New frames kept coming every 0.43-0.44 s (median; p95 0.50 s)
  when idle, with one probe a second, and with probes without a pause (460 reads
  or 703 finds in 16 s). The longest gap was 0.73 s with one read a second and
  0.66 s when idle. A read of a tooltip-sized area took 34-41 ms, a find 22-27 ms.
  Not covered: a faster frame rate, how fast a star is tapped, and `--unknown`,
  whose slowest request was only timed offline (0.3 s).
- A read is mostly Python time and holds other Python work up. In a simulated
  100 ms frame loop the worst single frame was 95 ms at a host load of 11, so
  avoid long runs of reads while stars matter.

### From a look to a template: `--unknown` and `--cut`

A picture the bot does not know yet should cost one investigation, not a tap
every time. Ask which cells are new, find out what they are, cut them, and the
next question answers itself:

```text
$ python3 tools/agent_job.py probe 1226-1539-fac/05_cards.png \
    --unknown 80,798,820,1029:9x2 --cell 73x106 --count 15 --against images/cards
$ python3 tools/agent_job.py probe 1226-1539-fac/05_cards.png \
    --cut 340,935,394,985 --as cards/leg2-standard
```

- The grid is the rectangle around all cells, then columns x rows. `--cell` is
  the size of one cell; `--count` stops early in a last row that is not full.
  Cells are spread evenly, so the spacing need not be a whole number.
- The result lists `unknown` cells with their two nearest names, and `known`
  ones. Known means a score of 0.95 or better (`--min-score`). The bot only
  returns scores; the CLI applies the threshold.
- **Cut the art, not the whole tile.** Different Archaeology cards score up to
  0.98 against each other as whole tiles, because the frame dominates. The art
  with its tier numeral, x 10-64 and y 12-62 of the 73x106 tile, keeps
  different cards at 0.89 or below.
- **A card that levels up becomes unknown again.** Its frame and background
  change, and the same art then scores only about 0.82-0.93. So a template
  belongs to one card at one level; put both in its name. The nearest name
  usually says which card it is. Cut it again at the new level.
- `--cut` writes `images/NAME.png` in the checkout you are in, and a line in
  `provenance.tsv` beside it: job, capture, rectangle, date. It refuses to
  replace a file without `--force`, and refuses the live bot's checkout (branch
  `runtime`). It also refuses what `--unknown` could not use: a rectangle over
  460 px on a side, or one of a single grey value. Commit both files.
- Templates come from your disk (`--against DIR`), so new ones can be tried
  before they are deployed. Limits: 60 cells, 100 templates, 2 MB in all,
  and 20 million search pixels over all cells and templates (0.1 to 0.4 s): 60
  card-sized cells fit about 37 templates.

### Check a job before you queue it: `run --dry-run`

A refused tap costs a whole visit to the game. `--dry-run` finds most refusals
first. It queues nothing, takes no lock and writes nothing:

```text
$ python3 tools/agent_job.py run job.json --dry-run
```

It answers with `valid` and three lists; each entry has the step's number,
counted from 1, and a text:

- `problems`: the job would be refused. Exit code 2. These are the submit rules
  (only the first one broken is named), then for each `tap` and `tap_seen` that
  uses an earlier job's capture: the capture exists and is a full frame, the
  patch is not flat, and the anchor or rectangle is unique in that capture.
  Each `scroll_until` condition is checked the same way: the capture exists and
  is a full frame, the patch is not flat, and it is unique in the capture
  inside the list area. Submit rules also refuse a condition rect whose right
  edge is beyond the list area (x2 > 888, it can never match), a `tap`,
  `tap_seen` or later `scroll_until` condition that uses an earlier
  `scroll_until` name as a bare capture, and a `scroll_until` name that equals
  an earlier capture name in the same job.
- `warnings`: allowed, but look again. A bare `at`; a tap without `expect` before
  a `read_text` or `capture`; a named tap without a marker before a `read_text`;
  a region under the new-floor banner; a `scroll_until`
  whose start nothing proves (toward `bottom` without a `scroll_top` right before
  it, toward `top` without a `scroll_capture`), because a miss is then inconclusive; and the
  job's own waits against `max_s`.
- `unchecked`: what could not be checked. A capture this same job will make has
  no pixels yet, and one dry run does at most 40 image checks.

The checks are the ones the run itself uses, on the capture instead of the live
screen. So `valid` does not promise that the job succeeds: the list may have
scrolled or a badge may cover the anchor by then. A capture name used twice in
one job is a problem here, while the run takes the first; name the file
instead (`1226-1539-fac/05_cards.png`).

### Example: what is new in Archaeology?

```text
$ python3 tools/agent_job.py pages archaeology
archaeology  taps: digsite, upgrades, idols, stats_popup
             reader: arch_read, last run 07:51 (2 h ago) temp/archaeology/latest.json

$ python3 tools/agent_job.py look archaeology --tap idols --scroll \
      --why "new idol rows since level 50"
{"id": "1225-0951-k3f", "status": "done", "ended_on": "mine",
 "waited_s": 3.1, "lock_held_s": 9.4,
 "captures": [
  {"name": "archaeology", "path": "/Users/.../temp/agent_jobs/1225-0951-k3f/01_archaeology.png"},
  {"name": "idols-1", "path": "/Users/.../temp/agent_jobs/1225-0951-k3f/02_idols-1.png"},
  {"name": "idols-2", "path": "/Users/.../temp/agent_jobs/1225-0951-k3f/03_idols-2.png", "end_of_list": true}]}
```

The agent then opens the PNG paths with its image reader.

`status` is `done`, `failed`, `cancelled`, `expired`, `lost` or
`inconclusive`. `inconclusive` means the job ran without error but could not
answer (for example `scroll_until` with `found: null`).

### Output and exit codes

Stdout is one JSON object. Progress goes to stderr.

| Exit | Meaning | What the agent does |
| --- | --- | --- |
| 0 | Done | Read the captures. A `scroll_until` with `found: false` is `done` and exits 0 |
| 1 | The job ran and failed or was `inconclusive` (`error`, `failed_step` and a capture of the failing screen are included for a failure; `inconclusive` means it ran without error but could not answer) | Look at that capture, fix the job. For `inconclusive`, read `stopped_by`: do not report the thing as not there |
| 2 | Refused before queueing (unknown page, invalid step) | Fix the job |
| 3 | Still queued or running after `--timeout` (default 100 s, below the usual 120 s shell limit); `reason` says why, e.g. "paused by the owner" | `wait ID` later. Do not submit it again |
| 4 | Bot not reachable, or it answered with an error (500, 503 while it restarts) | Report it |

Exit 3 matters most: without it an agent reads a slow queue as a failure and
submits the job twice. Exit 1 also covers `inconclusive`: the CLI prints that
the job could not answer, not that the thing is absent.

## Job format

`look` and `read` only write this JSON; `run` accepts it directly.

```json
{
  "by": "claude: archaeology planning",
  "why": "new idol rows since level 50",
  "max_s": 45,
  "expires_s": 900,
  "steps": [
    {"type": "goto", "page": "archaeology"},
    {"type": "tap_named", "name": "idols"},
    {"type": "scroll_capture", "name": "idols", "max_frames": 8}
  ]
}
```

| Step | Does |
| --- | --- |
| `goto` | Mine -> main menu (or HUD button) -> page. Waits for the page's marker; fails if it does not appear. A page with no marker opens unconfirmed (see Pages) |
| `tap_named` | A tap listed for the current page. Waits for that tap's marker |
| `tap_seen` | Taps a rectangle an earlier capture shows, if it is still there and is the only one of its kind (below) |
| `tap` | Taps a point found from a landmark, or a fixed one, after checking it in place (below) |
| `capture` | Fresh full-colour frame to a file. Optional `name`, and `rect` to save only that part. A part cannot be the source of a later tap: that needs a full frame |
| `read_text` | Reads the text in `rect` of a fresh frame and saves that part as a capture. Optional `font` (`auto`, `large`, `small`) and `name`. Taps nothing, so it also works on unconfirmed pages |
| `scroll_capture` | Scrolls to the top (confirmed with the scrollbar thumb and recorded as `from_top` on its first capture), then captures and scrolls until the list stops moving or `max_frames` (1 to 16, default 12). Its drags leave the list where it stopped, usually at the bottom, **until the job ends**: the engine drags a list a job scrolled back to its top before the job finishes (see "Scroll position" below and `restored`). Its last capture says `complete`: true only when the scan started at the top, saw the end and every pair of frames overlapped; see below |
| `scroll_top` | Drags the list to its top and confirms it with the scrollbar thumb: the thumb top at one of the page's list tops, and one more drag that leaves both ends still. Stops the job unless the top is confirmed. Checks the page is still up before every drag (the same guard the restore uses), so a page that closes mid-step fails the job with `the page '<page>' closed while scrolling to the top after N drag(s)` instead of blind-dragging |
| `scroll_until` | Drags a list toward `bottom` or `top` until a picture condition matches or the list is seen to its end. `found`/`absent` are lists of 1 to 4 `{"capture", "rect"}` conditions, checked in the list area only; `max_drags` is 1 to 20 (default 12). Result `found` is true (goes on), false (`done`, later steps do not run) or null (`inconclusive`). A later tap's anchor uses the condition's capture and rect, not the saved name. See [`scroll_until`](#scroll_until) |
| `call_workflow` | An existing reader only: `arch_read`, `currency_panel`, `stats_export` |
| `wait`, `wait_stable` | The existing steps |

`scroll_until` ran live for the first time on 2026-12-27; see
[its section](#scroll_until).

**Scroll position outlives the job, so the engine puts the list back.** The
game keeps a list's position after a job ends: on 2026-12-26 a list left at its
end made five `arch_apply` runs fail (past its last row the Upgrades list draws
no rows at all). A reader must therefore still scroll to the top before it
checks what is on the page (PR #195), and this is now paired with a restore:
**a job that dragged a list drags it back to its top before the job ends**
(done, inconclusive or failed), before
the bot goes back to the mine (owner, 2026-12-27: "Restore if scrolled. Also
fix readers."). A `goto` that leaves a page the job dragged restores that
page first, before it clears the page and walks back to the mine, so a job
that scrolls two pages puts both back; the restore there uses the same
per-drag page check, keeps the job's own deadline and budget (only the drags
run on the restore's 30 s), gives way to urgent work without dragging (the
page stays owed), and if it fails the `goto` still happens. The teardown
restores the page the job is on when that page is still owed one, else the
last page it dragged. The target is the **top**, not the offset the job
found. A job does not need a trailing `scroll_top` of its own to leave a
page clean; `scroll_top` is still what a bottom `scroll_until` needs,
because it is what proves `from_end`. The restore drags only when a fresh
frame confirms the page it scrolled is still up (its marker when it has one,
else `ui_nav.where` a menu page; never the mine, the main menu or an unknown
screen), checked before every drag (the `scroll_top` step now uses the same
check), never raises, and is bounded (16 drags at most, plus 30 s of its own
time if the job ran out).

**Budget a restore into `max_s`.** A restore cannot be cut short by the job's
own deadline -- it runs on `RESTORE_TOP_S` (30 s) of its own -- but the wall
clock it spends still comes off the job's remaining time, because `max_s` is an
absolute deadline from when the job started. Sixteen drags at 0.9 s plus a
0.6 s settle is **24 s**, so one worst-case restore eats 40% of the default
`max_s` of 60 s. A job that scrolls SEVERAL pages pays that more than once: the
engine restores a page when a `goto` leaves it as well as at the teardown, so a
three-page scan can spend most of its budget putting lists back and then fail a
later step with `out of time (max_s 60)`. Give a multi-page scrolling job a
larger `--max-s` (the ceiling is 120 s), or split it into one job per page.
Three outcomes drag nothing: a **cancelled** job, a job that **gave way to
urgent work**, and urgent work that arrived during the job's **last step**
(there is no next step to yield at, so the restore would otherwise make it
wait). The first is correct; the other two leave the list where the job
scrolled it, say so with a WARNING, and hand the restore to the rerun — the
pending pages travel in the job record, so the rerun puts the list back even
when it finds what it wanted without dragging.
`restored` in the result says what happened: `not needed` (no page the job dragged is still owed one), `true` (the top was confirmed), `false` (it dragged and could not confirm the top), `unconfirmed: ...` (the drags went up on a page with no scrollbar track, so the top cannot be shown either way — recorded, and deliberately NOT warned about, or the warning would fire on every job on such a page), or `skipped: ...` / `failed: ...` in words; `restored_on` names
the page the restore last tried and `unrestored` every page still owed one. Every restore
that dragged leaves a `list restore:` line in the job's log, and one that was
needed and did not succeed logs a `WARNING` line naming the page, because the
next reader has no other way to know. `scroll_top` goes
to the top and confirms it with the scrollbar thumb; `scroll_capture` starts
with the same check and records `from_top` on its first capture.

**What `complete` means in `scroll_capture` (2026-12-27).** In a live Cards
scan the first row of the Drones section was cut off at the bottom of one frame
and the next frame started at Pets: no frame showed that row whole, though the
scan said `from_top` and `end_of_list` both true. A scan that skips a row still
says `from_top` true and `end_of_list` true, so read `complete`:

- `complete: true` means no row can be missing: the scan started at a
  confirmed top, saw the end of the list, and each frame moved the list less
  than the list height minus 190 px, so consecutive frames overlap by at least
  one Upgrades row (the tallest row known). Then "not in the scan" means "not in
  the list".
- `complete: false` means a row could be missing: a pair of frames did not
  overlap, or moved by an unknown distance (repeated rows, such as the "Unlock
  World 4" rows at the end of Contracts), or the scan did not start at the top
  or did not see the end (it hit `max_frames` or stopped moving twice).
  A capture whose pair did not overlap is marked in `--quiet` with
  `overlap_px=...`; with `complete: false` treat the scan as a sample.

`scroll_capture` drags as `scroll_until` does (575 px over 450 ms, settle
0.6 s after each drag), which moves the list about 515 px. The first live
scan (Cards, job 1227-0452-ah2, 8 frames, 14.7 s of lock) used 650 px and moved
528 to 618 px. All pairs overlapped, but the check can measure at most 600 px on Cards, so
that scan said `complete: false`. With 575 px (job 1227-0510-mj3, 9 frames,
17.6 s of lock) the moves were 493 to 560 px and the scan said
`complete: true`.

Anything else is refused at submit. In particular `tap_xy`, `click_template`,
`trigger_workflow` and all buying, bomb and floor steps are not available.
`max_s` is at most 120 (default 60) and binds between steps, inside a scroll and inside
every wait; a job whose own waits add up to more than it is refused. The one
step it cannot cut short is `call_workflow`: a reader runs to its own end
(`arch_read` takes about 20 s). At most 10 jobs may be pending.

## Pages

`config/screens.py` holds one entry per page, as data:

- how to open it: a main-menu tile, a HUD button or a tab;
- its marker template, which proves the page is open;
- its named taps and each tap's marker;
- its scroll strip;
- its scrollbar track and list tops, where the page has a scrollbar: the y
  range the thumb travels in (Contracts, Cards, Challenges, Archaeology) and
  the thumb's top at the list's top (Archaeology has two, one per tab). Pages
  without them read as "no scrollbar";
- its **no-tap zones** (buy columns, stat +/- buttons, Respec).

All main-menu tiles can be opened from the first version, including pages the
bot has never used (Pets, Fishing, Construct). Tile templates can be cut offline
from `tests/data/archaeology/main_menu.png`.

**A page without a marker of its own is never reported as that page.** The tile
tap is only known to have opened *some* menu page (`ui_nav.where` = `menu_page`,
the shared X); the game opens the page the tile belongs to, but nothing on the
frame proves which one, and a mis-hit tile would look the same (CodeRabbit on
PR #155). Such a page is `"page_confirmed": false` in the result and in every
capture of it, the job's named taps and `tap_seen` are refused on it, and the
step after `goto` may only capture and scroll. To work on the page, add its
marker to `config/screens.py`; the first capture of the unconfirmed page is
where the marker is cut from. A page whose marker is listed but not found is a
failure, not an unconfirmed page.

Markers that already exist: Contracts, Craft, Sell, Upgrades (`PAGE_MARKERS`),
Archaeology and Cards (`features/archaeology.py`), Currencies and Stat Pages
(`features/ui_nav.py`).

Special cases:

- **Store**: capture only, no scroll and no `tap_seen`. A Store scroll opened a
  Google Play purchase on 2026-12-11.
- **Cloud**: not reachable (it leads to Delete Cloud Save).
- **Prestige**: capture and scroll in the right margin only; a drag that ends on
  the button arms it. No `tap_seen`.

## scroll_until

First live run on 2026-12-27 (Cards, job 1227-0511-3os): it found the Drones
heading after 3 drags. A search for something that is not there ended
`inconclusive`, because one pair of frames could not be measured. Which one was
not recorded then; `moves` and the gap frames below are there for that.

**A match is not certain, in either direction** (measured on two Cards scans):

- *A target in view can score low.* Lists are drawn at fractions of a pixel, so
  thin text changes from frame to frame: headings in view scored 0.859 and up. So the
  limit is 0.85 here, not the 0.90 of a `tap`. `nearest` names the best score that was no match, and
  where it was, in every result. At 0.82 or more a miss is never `found: false`,
  not even at an `absent` landmark.
- *A look-alike can score high,* because matching is done in grey. The bars on
  Cards share one shape and differ only in colour (up to 0.98 for a wrong bar), and
  whole cards look alike too (up to 0.99). So the colours at the place must fit as
  well: `colour_diff` (of a hit, and in `nearest`) is the largest colour difference
  of any small patch, and 45 is the limit. Right places measured at most 30, wrong
  ones at least 60. A `found` picture seen in other colours is no hit and no proof of
  absence either (the card may be gilded or locked now), so the miss is
  `inconclusive`. An `absent` picture in other colours is simply not seen: it says
  nothing about what you search for.
- *Never search for a whole card to learn whether it is there.* An upgrade (gold to
  rainbow, say) changes the frame and the background, and the strip at the bottom fills up.
  On two cards seen before and after, the whole card then scored only 0.69 to 0.71: no near
  match, so `found: false` for a card that is there. The picture inside scored 0.90 and 0.91,
  in other colours, which gives `inconclusive`. So frame the picture inside the card. After
  such an `inconclusive`, a `scroll_capture` shows the card's new look.
- *One character is too little to tell two labels apart.* With one letter of
  "Archaeology" swapped, 86 of 108 labels were still a hit. Where that matters ("World 3" or
  "World 4"), read the text on the saved frame (`probe --read`) before you use the hit.

Both `scroll_until` and a `tap`'s anchor look at colours. A `tap` still matches its
`anchor` in grey at 0.90, and the colour difference at the match must then be at
most 70 (`TAP_COLOUR`): uniqueness does not catch a row that has scrolled out of
view, because one look-alike left on the screen is not two, so the search looks more
confident, not less. 45, the `scroll_until` limit, is calibrated for a sprite-sized
picture; a whole card's animated frame differs from itself by up to 54.7, so 45
would refuse 7 of 110 real anchors. A difference that cannot be measured is refused
too, and the result names it as `colour_diff`. After a hit that scored less, it
refuses with "anchor not found" and taps nothing; give it a lower `min_score` only
for an anchor that has no look-alike, such as a heading. On a bar or a whole card,
frame something unique with it, inside the card rather than the whole card.

Each result also has `moves`, one entry per drag in order: how far the list moved
in px, 0 when the pixels show no movement, null when that could not be measured. The first pair
of frames that may have skipped something (not measured, not forward, or too far)
is saved as `<name>-gap-before` and `<name>-gap-after`.

When look-alike rows allow more than one distance, the scrollbar chooses between
them, on pages where the px of list per px of thumb is known (`px_per_thumb` in
`config/screens.py`; only Cards so far). On other pages such a move stays null.

The step takes `toward` (`bottom` or `top`), `why`, `found` and optional
`absent` (each 1 to 4 picture conditions `{"capture", "rect"}`), `max_drags`
(1 to 20, default 12) and `name`. Conditions are pictures only: no text or
repo-template condition. Each condition rectangle must stay in the list area
(x2 at most 888; beyond that is refused at submit), and a condition or tap
must use an earlier or same-job capture, never the bare name of an earlier
`scroll_until`, because that name is only the frame it saves. A `scroll_until`
name also may not equal an earlier capture name in the same job. It searches
the current frame before the first drag; `found` wins if both match.

It drags in both directions with the drag `scroll_capture` uses (575 px over
450 ms, settle 0.6 s; see the game fact in
[DEVELOPMENT_NOTES.md](DEVELOPMENT_NOTES.md)) and checks cancel and the time
limit before every drag. The thumb rules are shared with `scroll_top` and
`scroll_capture`: at
the bottom of the track is `end_of_list`; at the top requires the shared
two-view confirmation; two still views in a row are `no_movement` (on a page
without a track, alike views are never the end here).

Consecutive frames may not overlap. Every drag between two moved-thumb frames
is checked with
`core/list_motion.py`: repeated 120 px horizontal bands (60 px step, x 60-600,
score at least 0.9, minimum grey std 10, at least 3 bands agreeing within
2 px) give the distance. It is unknown when repeated rows allow several
distances, or when fewer than 70% of the bands still in view match at it.
The last rows of Contracts are identical ("Unlock World 4"), so a miss there is
always `inconclusive`: use the "World 4 Upgrades" heading as an `absent`
condition. A distance of 0 contradicts a moved thumb. `covered` starts true and
stays false if any moved step has no proven motion distance, a nonpositive
distance, or a distance plus the tallest condition rectangle taller than the
list area (a condition could fit in the unobserved gap). `from_end` says the search
provably began at the opposite end: toward `bottom` after a `scroll_top`, toward
`top` after a `scroll_capture` that saw the end, with nothing that moves the list
in between, and the thumb still there. One frame is not proof: within a few px
of the end the thumb looks the same, and 1 px of thumb is several px of list.

`found: true` saves the match as `name` and goes on. `found: false` is `done`
and stops later steps: always for an `absent` match, and for `end_of_list` only
when `from_end` and `covered` are both true. Otherwise `end_of_list`,
`no_movement` and `max_drags` end `inconclusive` with `found: null`. Every
result has `from_end` and `covered`, so a miss that was not proven says so.
For a bottom search put `scroll_top` right before `scroll_until`; `--dry-run`
warns when it is missing. A later tap's
`anchor` uses the condition capture and rectangle, not the `scroll_until`
name.

## Tapping something new

New content has no template yet, so named taps alone would stop an agent at the
first unknown tab. `tap_seen` covers that: **the agent frames a rectangle in a
capture it already has, and the bot taps it if that rectangle is still there.**

```json
{"type": "tap_seen", "capture": "1225-0951-k3f/archaeology",
 "rect": [480, 1375, 570, 1425], "at": [525, 1400],
 "why": "the Idols tab"}
```

`capture` is a capture of this job (`"archaeology"`) or of an earlier one
(`"<job id>/<name>"`). `rect` is the thing to find, in screen pixels. `at` is
where to tap and must lie inside the rectangle, so what was checked is what is
tapped; it defaults to the centre. From the CLI:
`--seen "archaeology:480,1375,570,1425 the Idols tab"`.

The engine cuts that rectangle out of the capture, takes a fresh frame, and
finds it again. This is the "fresh screenshot before every tap" rule, done by
the engine; the tap follows the rectangle if the page has scrolled under it.
A tap goes out only when all of this holds:

| | |
| --- | --- |
| It is still there | the rectangle matches at 0.9 or better, within 40 px of where it was |
| It is the only one | no second place on the whole frame scores within 0.05 of the best |
| It is the same one | the match being tapped is the whole frame's best, so a nearer lookalike cannot stand in for it |
| The place is allowed | the tap point is not in a no-tap box, the page proved which page it is, and a locked page's body is avoided |
| The job said why | `why` is required and goes in the log beside the tap |

Anything else stops the job, and the frame that caused the refusal is saved
as a capture called `refused`, so the agent can see the page as it is now
rather than guess.

### `tap`: aim from a landmark, or at a fixed place

`tap_seen` needs a rectangle that is unique, so it cannot press one card in a
row of fifteen. `tap` (built 2026-12-26) splits the job into three parts:

```json
{"type": "tap", "why": "the first Archaeology card",
 "anchor": {"capture": "1226-1539-fac/cards-5", "rect": [50, 708, 218, 736]},
 "at": [116, 851], "verify": {"rect": [80, 798, 153, 904]}}
```

| Key | Meaning |
| --- | --- |
| `anchor` | A landmark. It is searched in the whole frame, however far the page has scrolled; it must be the only one of its kind, and must match in colour too (`TAP_COLOUR`) |
| `at` | The point to press, in the capture's own pixels. It moves by as much as the anchor moved |
| `verify` | A rectangle around `at`, compared **in place** just before the tap. Default: 60 x 60 px around `at` |

Leave parts out for the simpler cases. The result says which form was used:

| Form | Checked | `verified` |
| --- | --- | --- |
| `anchor` | the anchor; its centre is pressed | `anchor` |
| `anchor` + `at`, or `capture` + `at` | the patch around `at` | `patch` |
| `at` alone | only that the right page is open: **the weak form** | `page` |

Every form takes one fresh frame, needs the page's marker on it, and obeys the
place rules below at the final point. On top of that:

- `min_score` (0.8 to 1.0, default 0.9) and, with an anchor, `unique_margin`
  (0.01 to 0.5, default 0.05) can be set per tap.
- A rectangle of nearly one grey value is refused: it matches everywhere.
- A match with less than 0.8 or more than 1.25 times the contrast of the capture
  is refused: the page is dimmed behind something, or the button is in another
  state. The score alone cannot see this; a dimmed page still scores 1.00.
- An anchor match whose colours are another row's is refused (colour difference
  over 70, or no colour verdict possible), and the result names the difference as
  `colour_diff`. This is what catches a look-alike row when the row the anchor
  was framed on has scrolled out of view (docs/AGENT_JOBS_V2.md 4.1).
- `identity: "position"` in the result means another place looks as much like the
  target (`second`), so only its position says which one was pressed. Normal in a
  grid. Read the page afterwards to be sure.
- A tap is not proof that the game reacted. Say what should change (`expect`).

Bare `at` means the old promise "there is no raw tap x y" no longer holds. It
works only on a page that proved itself, never on the mine, and in the body only
where that page is `mapped` (today: Cards).

### `expect`: did the tap do anything?

The game sometimes drops a tap. In a sweep over cards the next read then returns
the *previous* tooltip, a wrong answer that looks right. `tap` and `tap_seen`
take an optional region that must look different afterwards:

```json
"expect": {"changed": [40, 310, 870, 400], "timeout_s": 1.5}
```

- **Name the place where the result shows**, not the button: a card's tooltip
  opens above the row, and the card itself only gets a yellow outline, drawn over
  the moving mine. With an anchor, `"relative": true` moves the region along
  with it.
- **Keep it clear of the new-floor banner** (x 20-335, y 100-306 on every menu
  page, about 1 s per floor) and of the mine showing between cards. While the bot
  climbs, the whole tooltip panel (y 170-410) changed by 8,700 to 31,800 px
  between frames with nothing tapped, so a dropped tap would pass there. The part
  in the example, below the banner, changed by 0 px in 25 frames, and the two most
  similar cards still differ by 216 px in it. `--dry-run` warns about an overlap.
- `effect` in the result is `changed`, `none`, `unknown` (the job's time ran out
  while it waited) or `not checked` (no `expect`).
- `settled: false` beside `changed` means the region was still moving when
  `timeout_s` ended. The job goes on, but a read of that region may be wrong.
- `none` stops the job. The tap is never repeated: a second tap on a card closes
  the tooltip.
- 30 changed pixels are enough, because neighbouring cards can differ in one
  digit (103 px). A still panel differs by 0 px between live captures.
- A region that already moves before the tap is refused: frame it tighter.
- `timeout_s` (0.2 to 5) counts towards the job's `max_s`.

It shows that something changed there, not that the right thing did.

### Why a rectangle and not a point

An earlier draft took a point and cut a fixed 80 x 60 px patch around it. That
is the wrong way round: the crop then holds whatever happens to lie near the
target, and for a row in a list that is nothing that says *which* row. Measured
on `tests/data/archaeology/upgrades_open.png`:

| Rectangle | Best | Second place | |
| --- | --- | --- | --- |
| A row cut out bare, 180 x 70 | 1.00 | **0.99** | refused: two of them |
| The same row framed with its surroundings, 280 x 140 | 1.00 | 0.77 | tapped, and it follows an 8 px scroll |
| The Idols tab | 1.00 | 0.36 | tapped |

So the agent, which can see the capture, chooses what makes the target
unique - and the engine refuses when nothing does, instead of tapping the
wrong row. The owner proposed the rectangle (2026-12-25) on the grounds that
the bot verifies taps this way everywhere else: `click_template` and the
`expect` conditions are the same idea with a shipped template file, and
`core/vision.find_template_detail` already measured the runner-up for the
recognition inspector.

**A colour check cannot replace the place rules.** The bot's lit-Buy test
(`targets.buy_lit`) was tried on the same frames: it calls the harmless Drones
and Relics tiles and Card Odds "lit".

### The first live taps (2026-12-25 22:42)

Two jobs, on a bot that had just come back from an owner pause:

| | |
| --- | --- |
| `tap_seen` on the Idols tab, from the job's own capture | matched 1.00, moved 0 px, tapped; the next capture shows the Idols tab open. 1.5 s of lock |
| `tap_seen` on a rectangle that only exists on the Idols tab, while the job was on Upgrades | best 0.25, refused, frame saved as the capture `refused`, back on the mine. 0.8 s of lock |

Both ended on the mine with `gems_delta` 0. The first job also showed the pause
rule working: it was submitted at 22:32 while the owner was playing, waited
588 s in the queue, and started itself when auto-resume came at 22:42.

These runs are also what exercised `core/vision.find_template` with a template
held in memory rather than loaded from a file, live.

### The place rules

1. Never on the mine: a tap there acts on the miner or a rock.
2. Never in a no-tap box of the page (`config/screens.py`): the buy columns,
   the stat "-"/"+", the bottom button bars.
3. Never on a page that could not prove which page it is.
4. On a page whose entry is `body="locked"` (the default), only the header
   (y 100-215) and the tab strip (y 1360-1470), however many no-tap boxes it
   lists. To tap its body, list every button in its `no_tap` and set
   `body="mapped"`; only Cards is mapped. Archaeology is locked because its
   boxes fit the Upgrades tab only, and nothing on the frame says which tab
   is up: on Idols, a button that spends fragments lies between them.

Rules 2 and 4 are checked twice: when the job is submitted, so the agent is
told at once, and again at the tap, against the page the job is really on and
the place the rectangle moved to.

**What remains possible:** a page could have a buy button in its header or
tab strip, and `tap_seen` would press it. Every job
therefore reads the HUD gem count before and after and returns `gems_before`,
`gems_after` and `gems_delta`; a fall is logged as
`GEMS FELL ... check what it touched`. **The count only exists on the mine**,
so a job that did not get back there reports `gems_after` and `gems_delta` as
`null` rather than a guess, and an unreadable count does the same; a job that
gave way and ran again keeps the baseline from its first attempt. A null delta
is not "nothing was spent", it is "not measured" — and a job that did not end
on the mine is worth looking at anyway. Each `tap_seen` is recorded in the
result with its `why`, where it landed and how far the rectangle had moved.

Spending is out of scope. Purchases stay with build targets, workflows and the
owner.

**A tap allowlist, if one is ever added, must keep the Archaeology cost
buttons and the stat "-"/"+" out of it.** PR #157 gives that authority to a
plan file that someone writes and switches on, with its own verification per
tap (noted by its author, 2026-12-25). Two paths to the same buttons, one of
them general-purpose, is how an agent spends fragments by accident.

## How it runs in the bot

**A pause does not cancel queued jobs.** They wait, and run the moment the pause
lifts. On 2026-12-26 a waiting job moved the game off the Digsite at 21:42:31,
just when the owner wanted that screen to stay. Before a time when the screen
must not move, check `list` and `cancel` what is waiting.

New module `features/agent_jobs.py` (list, files, step) and one shipped workflow:

```python
'agent_jobs': {'name': 'Agent jobs', 'triggers': [], 'steps': [{'type': 'agent_job'}]}
```

1. **Submit.** The API validates the job, writes `job.json`, adds it to the list
   and calls `queue_run("agent_jobs", source=by)`.
2. **Queue.** Normal priority, never urgent. Pause, busy lock and missing game
   are handled by the existing trigger queue.
3. **Start.** The step takes the oldest job and calls the existing
   `workflows.take_lock()` *before* marking it running. If the lock is busy the
   run is postponed as usual and the job stays first in the list. It then
   returns to the mine if a page is open.
4. **Run.** The job's steps go through `_run_step_list` in one call, so settle
   waits, cancel and the stuck guard work as in any workflow.
5. **Give way.** Every job sets `yield_urgent`. When Grainbow or another urgent
   workflow waits, the job closes its page, yields and later starts again.
   Restarting is safe because jobs do not buy.
6. **Finish.** Always, also on failure, cancel and timeout: `back_to_mine`, then
   `result.json`, then the lock is released.
7. **Next.** One job per run, so other work gets its turn in between.

Details the implementer must get right:

- **A `pump()` call in `_scheduler_tick`** queues `agent_jobs` whenever jobs are
  pending and no trigger entry exists. The queue merges triggers per workflow and
  one entry has one expiry, so without `pump()` a second job is lost when the
  first one's entry expires, or after the queue's two yield retries.
- **`_LockAtInput` must pass through the step untouched.** The `finally` that
  returns to the mine may only run once the lock is held; otherwise it taps
  without the lock.
- **Timeout and cancel** use a timer that calls `_cancel_if_running`, checked
  against the job id. The return to the mine then needs its own sleep, because
  `_interruptible_sleep` returns at once after a cancel.
- **No automatic incident bundle** for a failed job step. Incidents are rate
  limited, and an agent's typo must not use up a real one's place. Not getting
  back to the mine does write one.
- **Captures** are written with `screen_cache.encode_png_srgb` from the frame in
  memory. Copying the slot's file would race with gRPC's deferred publishing.
- **`user_workflows.json`** replaces the shipped workflows when it exists (it
  does not on saturn today). Submit must then answer "workflow missing".
- **After a bot restart** a job that had not finished is marked `lost`, not run
  again: `submit` writes `result.json` as soon as it queues, so the file's own
  status decides, not its existence. A repeated submit of an id that already
  ran answers with what it did. If the id belongs to a *different* job, the
  submit is refused: two random ids can match, and the second agent would
  otherwise read the first one's answer.
- **The workflow's Auto switch is the off switch** for the whole mechanism, so
  `agent_jobs` reads it itself: a feature-origin trigger does not pass the
  engine's Auto check. Off refuses a new job at submit (the agent sees the
  reason at once) and leaves a queued one waiting until it expires.

If a job cannot get back to the mine, `status` is still what the steps achieved,
but `ended_on` names the screen, the log line says ERROR and the existing overlay
guard is the backstop.

### Files and log

```text
temp/agent_jobs/<id>/job.json        as submitted
temp/agent_jobs/<id>/result.json     what the CLI prints; written atomically
temp/agent_jobs/<id>/01_<name>.png   captures in order
```

```text
[JOB 1225-0951-k3f] queued by "claude: archaeology planning": new idol rows since level 50
[JOB 1225-0951-k3f] started after 3.1 s
[JOB 1225-0951-k3f] capture idols-1 -> /Users/.../temp/agent_jobs/1225-0951-k3f/02_idols-1.png
[JOB 1225-0951-k3f] done in 9.4 s, back on the mine, 3 captures -> /Users/.../result.json
```

Each capture in `result.json` also has its time, page, floor and level. The
first capture of a `scroll_capture` also has `from_top`: true when the
scrollbar thumb confirmed the list was at its top, false when it did not, null
when the thumb could not be read, and the log line says so. A `scroll_top`
step adds its entry to `results` (above). The newest 200 jobs are kept, at most
500 MB (a frame is about 0.26 MB). `temp/` is ignored by git.

### API

| Route | |
| --- | --- |
| `POST /api/agent_jobs` | Submit. 202 with the id, 400 with the reason. The CLI chooses the id, so a repeated POST does not queue twice |
| `GET /api/agent_jobs` | Pending and recent jobs |
| `GET /api/agent_jobs/<id>?wait=25` | State; answers early when the job ends |
| `POST /api/agent_jobs/<id>/cancel` | Cancel, also while running |
| `POST /api/agent_jobs/probe` | `{"op": "read", "capture", "rect", "font"?}`, `{"op": "find" or "crop", "capture", "rect"}`, `{"op": "unknown", "capture", "grid", "templates"}` or `{"op": "dry_run", "job"}`, at most 4 MB. 400 bad request, 404 no such capture, 503 another probe is still running |
| `GET /api/agent_jobs/<id>/files/<name>` | One capture; only names listed in the result |
| `GET /api/agent_jobs/pages` | Pages, taps, readers and data ages |

The existing origin and LAN checks apply. This gives a LAN client less than the
workflow editor API already does. With `--url` pointing at another host, the
paths a job prints are on that host; fetch a capture through the files route.

## Dashboard

Nothing new is needed at first: "Agent jobs" is a normal workflow row with its
state, last run and log. A list of recent jobs with thumbnails could follow.

## Build plan

| PR | Content | State |
| --- | --- | --- |
| 1 | `config/screens.py`, `features/agent_jobs.py`, the `agent_jobs` workflow and its `agent_job` step, `web/agent_jobs_api.py`, `tools/agent_job.py`, the skill, 59 tests | **live** (PR #159, deployed 16:29, first job 16:30) |
| 2 | `tap_seen` (a rectangle, not a point), the place rules and `gems_delta` | **live** (PR #169, deployed 22:10, first taps 22:42) |
| 3 | Replace the "ask the user to pause" advice wherever it is the advice for *looking* | **done** (AGENTS.md, PROJECT_CONTEXT.md, DEVELOPMENT_NOTES.md, ARCHAEOLOGY.md, GRPC_MODE.md) |
| 4 | A dashboard list of recent jobs with their captures | not started |

PR 1 covers both of the owner's examples: "what is new on the Archaeology
screen" and reading a stat page.

### What PR 1 does differently from the sketch above

- **The job steps are interpreted in `features/agent_jobs.py`**, not translated
  into engine steps and handed to `_run_step_list`. The step list a job may use
  is short and page-aware (`goto` has to know the page table), and
  `features/archaeology.py` already reads screens this way. The engine still
  owns what matters: the step runs inside a normal workflow run, so the action
  lock, cancel, the pause rule and the stuck guard are unchanged.
- **Giving way to an urgent workflow** is checked between the job's own steps.
  The job is then put back in the queue and starts again from its first step,
  at most three attempts in total; the workflow run itself ends normally. This
  avoids a second yield mechanism beside the trigger queue's.
- **Tab taps have no marker.** The Archaeology tab strip is drawn on every tab
  of that page, so a tab template proves the page, not which tab is selected
  (found while testing). Those taps settle and the next capture shows what came
  up. `stats_popup` has a real marker, because the popup only exists when open.
- **The skill is tracked in this repo** at `skills/obelisk-agent-jobs/SKILL.md`
  (`.gitignore` excludes `.claude/` and `.agents/`), and the host links it into
  `~/.claude/skills`.
- **`agent_job.py` takes its options before or after the command**, so both
  `look archaeology --why x` and `--why x look archaeology` work.

### Verified so far

Offline only, 46 tests in `tests/test_agent_jobs.py` (recorded frames, no
device): each step type; the return to the mine after a failure, a cancel, a
timeout and a yield; one job per run and in order; a job that waited too long;
a restart marking a job lost; refused steps, pages and zones; the file route
refusing anything the result does not list; the six CLI exit codes against a
fake server; and the page table (every template file exists, no listed tap sits
in a no-tap box). The `/api/agent_jobs` routes were also exercised against the
real Flask app.

### The first live run (2026-12-25 16:30)

`look archaeology --tap idols --scroll --max-frames 4`, on a running bot that
was mining floor 67 at level 234:

| | |
| --- | --- |
| Waited for its turn | 0.0 s |
| Held the action lock | 9.1 s |
| Captures | 6, all `page_confirmed: true`, each with floor and level |
| Ended on | the mine |
| The bot afterwards | `star_levels` and `floor_manager` ran their next turn in the same second |

The Idols tab opened and its capture shows the idol balances, the "N To
Unlock" rows and the Epic idols — the question the mechanism was built for,
answered without pausing the bot. The four scroll frames differ by 94 to 144
in the frame signature (12 is "nothing moved"), so the list really scrolled.

One thing the run exposed: those frames were named `archaeology-1..4` while
the job was on the Idols tab. It took three goes to fix, and the detour is
worth recording:

1. The bot named a scroll after the page. Fixed to use the previous step's
   tap — which missed this very command, because the CLI puts a capture
   between the tap and the scroll (CodeRabbit on PR #162).
2. The page and the tab are now carried through the whole job, so any later
   capture or scroll is named after the tab.
3. The second live run *still* showed `archaeology-1`: the CLI was sending
   `name` on those steps itself, and an explicit name wins over the rule
   (PR #163). The CLI now names only its taps and leaves the rest to the bot.

The lesson for this design: the naming rule lives in one place, the bot, and
a client that helpfully fills in a default defeats it. The first two fixes
passed their tests and the live game still disagreed.

Tests (`OBELISK_NO_DEVICE=1`, recorded frames): each step type; return to the
mine after failure, cancel, timeout and yield; no tap when the lock is busy or
the bot is paused; two jobs where the first expires; restart marks `lost`;
refused steps, pages and zones; `tap_seen` against moved and missing targets;
file route path checks; CLI exit codes against a fake server.

## Skill

`skills/obelisk-agent-jobs/SKILL.md` in this repo, so it changes with the CLI.
It tells an agent to look for an existing reader first, then `look`, how to
read the exit codes (especially 3, "still waiting": wait, never resubmit), and
the rules: one job rather than many, jobs never spend, never send adb taps
beside the bot, and check `ended_on`.

## Decisions (owner, 2026-12-25)

1. **May agents submit jobs without asking first?** **Yes** — "submit when
   needed/useful". Jobs only look; spending stays with the owner, the build
   targets and the existing workflows.
2. **Is `tap_seen` acceptable** with the remaining risk above? **Yes** — "new
   tabs fine. Can adjust and experiment as needed." So the tap rules are a
   starting point to be tuned once agents use them, not a fixed contract.
3. **Jobs while paused stay queued** and expire after 15 min of unpaused time.
   **Yes** — "paused operation would be separate. This allows seamless interop."
   A pause stays the owner's own mode; jobs wait it out rather than running
   through it.
