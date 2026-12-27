---
name: obelisk-agent-jobs
description: Look at any screen of the live Idle Obelisk Miner game without pausing the bot. Use when you need a screenshot, a stat, a price or "what is new" from a game page (Archaeology, Cards, Stats, Pets, Drones, ...), or before asking the owner to pause the bot.
---

The bot can run your clicks and captures for you. A job joins its normal queue
and takes the same action lock as everything else, so the bot keeps playing
before and after; it is not paused. Design and internals: `docs/AGENT_JOBS.md`.

**Every live job holds the bot's action lock and may cost contracts (not
established, no figure).** Ask for saved captures and run `--dry-run` first,
combine the questions into one job, and keep it short. Longer queue waits and
exit code 3 are normal while Craft + Buy runs every 60 s.

Work from the bot's checkout (`~/repos/Idle-Obelisk-Miner-Bot` on saturn).
Plain `python3` is enough; the CLI uses no third-party packages.

## 1. Has the bot already got it?

```bash
python3 tools/agent_job.py pages archaeology
```

It prints the page's named taps, whether it may be tapped at all, and any
reader that already saves this data. The hourly stats export alone has 283
values (`temp/stats_export/latest.json`), and Archaeology is read into
`temp/archaeology/latest.json`. Read the file instead of taking new pictures
when it is fresh enough; `read` re-runs a reader:

```bash
python3 tools/agent_job.py read arch_read --why "level 50 rows"
```

## 2. Otherwise, look

```bash
python3 tools/agent_job.py look archaeology --tap idols --scroll \
    --why "what is new on the Idols tab"
```

It waits and prints JSON with a path per capture. Open those paths with your
image reader. `--tap` repeats and runs in order, with a capture after each.

Going deeper is a second `look`: every job starts from the mine and replays
its way in, so there is no session to keep open.

For something with no name of its own -- a tab or a row nobody has listed --
frame it in a rectangle from your last capture:

```bash
python3 tools/agent_job.py look archaeology \
    --seen "1225-0951-k3f/archaeology:480,1375,570,1425 the Idols tab"
```

The bot taps it only if that rectangle is still there and is the only one of
its kind on the screen. Frame enough to tell it from its neighbours: a row cut
out bare looks exactly like the row below it and is refused. Add `@x,y` inside
the rectangle to tap somewhere other than its centre.

Except on Cards, only a page's header and tab strip can be tapped this way:
the body of every other page is locked until someone has checked its buttons
on every tab and marked it `mapped` in `config/screens.py`.

### Several things at once: `run`

`look` covers one page with a few taps. For anything more, write the steps, and
let the bot read text for you instead of opening pictures:

```bash
python3 tools/agent_job.py run --quiet --why "first upgrade row" \
    --step '{"type": "goto", "page": "archaeology"}' \
    --step '{"type": "tap_named", "name": "upgrades"}' \
    --step '{"type": "read_text", "rect": [170, 320, 650, 460], "name": "row1"}'
```

`look ... --print` prints the job it would send, which is a good start for a
file: `run job.json`. The step types are in `docs/AGENT_JOBS.md`, "Job format".

A list may still be scrolled down from an earlier job or reader. Put
`{"type": "scroll_top"}` before anything that needs the top (a read or a
capture of the first rows): it drags to the top, confirms it with the scrollbar
thumb, checks the page is still up before every drag (so a page that closes
mid-step fails the job with `the page '<page>' closed while scrolling to the
top after N drag(s)` instead of blind-dragging) and stops the job if the top
cannot be confirmed. **The engine puts the list back for you at the end of a
job that scrolled it**: a job that issued a drag drags the list to its top
before it ends (done, failed or inconclusive), and a `goto` that leaves a page
the job dragged restores that page first, so a job that scrolls two pages puts
both back (a restore that fails there is logged and the `goto` still happens,
and the job keeps its own deadline). A job does not need a trailing `scroll_top`
of its own just to leave the page clean, and `scroll_top` is still what a
bottom search needs (it is what proves `from_end`). The top is what is restored,
not the offset the job found. The teardown restores the page the job is on when
that page is still owed one, else the last page it dragged. The result's
`restored` says what happened (`not needed`, `true`/`false`, `unconfirmed: ...`
on a page with no scrollbar track, or `skipped: ...` / `failed: ...`), and
`unrestored` names any page still left scrolled; a restore that was needed and
did not succeed logs a WARNING line. A job that gives way to urgent work
drags nothing and leaves the page owed to the rerun. An `unconfirmed` restore
does not warn: the drags went up, but a page with no track cannot show its top.
Budget for it: a restore can drag 16 times at 1.5 s each (24 s), and that comes
off `max_s`, which is absolute from the job's start. A job that scrolls more
than one page pays it per page, because a `goto` restores the page it leaves as
well as the teardown, and can then run out of time on a later step. Raise
`--max-s` (120 s is the ceiling) or submit one job per page.
`scroll_capture` does
the same check first and marks its first capture `from_top`; false in
`--quiet` output means the scan could not be confirmed to start
at the top, null that the page shows no scrollbar the bot can read.
A scan can still skip a row: in a live Cards scan the first Drones row was cut
off at the bottom of one frame and the next frame started at Pets. So read the
last capture's `complete`: true means the scan started at the top, saw the end
and every pair of frames overlapped (no row can be missing); false means a row
could be (a pair did not overlap, its distance was unknown on repeated rows, or
the scan did not start at the top or reach the end). `--quiet` adds
`overlap_px=...` on a capture whose pair did not overlap and `complete=false`
on the last; treat such a scan as a sample, not the whole list.

To find a picture in a list without knowing where it is, use `scroll_until`:

```json
{"type": "scroll_until", "toward": "bottom", "name": "section",
 "why": "find the Archaeology section",
 "found": [{"capture": "1225-0951-k3f/cards", "rect": [50, 708, 218, 736]}]}
```

Conditions are pictures only (`capture` and `rect`). Shape and colours must both
fit, so bars that differ only in colour are told apart. For a card, frame the
picture inside it, never the whole card: an upgrade changes the frame, and the search
then says `found: false` for a card that is there. Independently, the frame is
animated: a whole-card picture differs from itself between two sightings by up to
54.7, which both weakens a tap's colour check and makes `scroll_until` quietly miss
a card that is there (7 of 110 true matches exceed its limit of 45). A `tap` checks
its anchor's colours too (limit 70, measured for whole cards), so give it an anchor
with something unique in it. It checks the starting
frame, drags toward `bottom` or `top` (1 to 20 drags, default 12; the same
575 px / 450 ms drag `scroll_capture` uses), and
stops on the first match; each condition rectangle must stay in the list area
(x2 at most 888). `found: true` saves the matched frame under `name` and the
job goes on. The saved name is not an anchor or a condition capture: a later
`tap` uses the condition's capture and rectangle as its `anchor`, just as in
the example. Every result has `from_end` (a `scroll_top` right before it proved that the search began at the top) and `covered` (each moved step had proven motion and no
condition could fit in an unseen gap). `found: false` ends the job `done` (exit
0) only for an `absent` match, or for `end_of_list` when both `from_end` and
`covered` are true. Otherwise `end_of_list`, `no_movement` and `max_drags`, or a near match
(`nearest`: a picture in view can score just under the limit, or be there in other colours), give
`found: null` and `inconclusive` (exit 1): the bot could not prove the
target is not there, so never report it as absent. Put `scroll_top` before a
bottom search, or a bottom miss is inconclusive (`--dry-run` warns).
**Check an answer against `places` and `rejected` before believing it.**
`rejected` is the best-scoring place in the wrong colours, so a hit says what
it refused. `places` counts the grey candidates in the frame that answered.
Both cover every `found` picture of the step, not only the one that answered: a
`not found` over a dozen of them means the picture is framed on something
every row shares — card chrome matched 26 places where a tightly framed
sprite matches 4 to 8 — and that reads as absence without being it. Details
and examples: `docs/AGENT_JOBS.md`, "scroll_until".

### Ask the capture before you queue another job

Text and uniqueness can be read from a capture you already have. This takes no
lock and does not touch the game:

```bash
python3 tools/agent_job.py probe 1225-0951-k3f/archaeology --read 170,320,650,460
python3 tools/agent_job.py probe 1225-0951-k3f/archaeology --find 480,1375,570,1425
```

`--read` returns the text and its doubtful letters. A "?" usually means the
rectangle is wrong, not the font. Check the crop it saves when the text
matters: a letter the font lacks can read as another one without a "?".
`--find` shows the second-best place; if it scores within 0.05 of the best, a
`--seen` tap on that rectangle will be refused.

One of many look-alikes (a card in a row): use a `tap` step in `run`, with a
unique landmark as `anchor` and the card as `at`. `--seen` is refused there.
Prefer it to `at` alone, which checks only that the right page is open. When you
read something after a tap, add `expect` with the region that must change, or a
dropped tap gives you the previous text. The region must stay still when nothing
is tapped: keep it out of the new-floor banner (x 20-335, y 100-306) and off the
mine background. For a card use `"expect": {"changed": [40, 310, 870, 400]}`. If a
read under the banner returns "?", read again.

Before a job with a `tap` or `--seen` tap, run it with `--dry-run` (`run FILE
--dry-run`). It names what would be refused and queues nothing. Read `unchecked`
too: those taps are not verified, although `valid` is true. They use a capture the
same job makes, or come after the limit of 40 image checks. Refusals include a
condition or tap that uses an earlier `scroll_until` name instead of its
condition capture, and a `scroll_until` name that shadows an earlier capture;
warnings
include a `scroll_until` whose starting point nothing proves.

New pictures the bot does not recognise: `probe ... --unknown` lists the cells
of a grid that match no template in a folder, and `probe ... --cut RECT --as
NAME` saves one as a template. Work in a worktree, not in the bot's checkout.
Tap an unknown thing once to learn its name, cut it, and nobody has to tap it
again. Details: `docs/AGENT_JOBS.md`, "From a look to a template".

## 3. Read the answer

- `status` `done` (exit 0), `failed` or `inconclusive` (exit 1), refused before queueing (2),
  **still waiting (3)**, bot unreachable or answering with an error (4).
- `inconclusive` means the job ran without error but could not answer (for
  example `scroll_until` `found: null`); read `stopped_by`, and do not report
  the thing as absent.
- **To check an uncertain reading, arrive at it differently; waiting, or
  repeating the same steps, is not a re-check.**
  Repeating a job that opens the page and drags the same way reproduces the
  same pixels: 81 of 85 card sightings in two jobs five hours apart were
  byte-identical to each other (2026-12-27). A second run of the same steps is
  therefore not a second opinion, and a reading that was wrong once is wrong
  again with the same confidence. The re-check must differ in **how it
  arrives**, not only in where it ends: a different number of drags, a
  different start, or approaching the target from the other direction.
  `scroll_top` followed by the usual drags is the same path, and reproduces
  the same pixels. This is a rule about *static* screens, so do not carry it
  blindly: repeating a measurement over fresh game state (one run per
  prestige, say) is a real second sample. The test is the same either way —
  could these two measurements have disagreed? — and a page that cannot
  change answers no.
- **Exit 3 is not a failure.** Run `python3 tools/agent_job.py wait <id>`
  later. Never submit the job again: it is still in the queue. If the bot is
  paused, the owner is probably playing by hand — leave it queued and say so.
- `ended_on` must be `mine`. Anything else means the bot was left in a menu:
  tell the owner at once. `gems_delta` must not be negative; if it is, say so
  at once and name what the job tapped.
- `page_confirmed: false` means the page has no marker of its own, so the bot
  can only say that *a* menu page opened where it tapped. Treat the capture as
  evidence, not proof, and do not plan taps on it.

## Rules

- **Plan the captures and put them in one job.** The bot mines poorly while a
  job holds the lock; a job may hold it for at most 45 s by default.
- **Jobs look, they do not spend.** Buy buttons, the Store, Cloud and
  the obelisk are out of reach by design: a tap whose point lands on a price is
  refused, when you submit it or just before the tap. If you
  want something bought, say so to the owner or use the build targets.
- **Never send adb taps or swipes of your own while the bot runs**, even with
  the lock free. That is what this tool is for. A pause is only for what a job
  cannot do.
- Say who you are and why in `--why`: it goes in `bot.log` beside the captures.

## When a page or tap is missing

`pages` lists what exists. A page with no marker cannot be tapped, and a tab
that is not listed cannot be named. Both are entries in `config/screens.py`:
add the page's marker (cut it from your own capture) or its tap, with a test
in `tests/test_agent_jobs.py`, and the next job can use it. Record game facts
you learn in `docs/DEVELOPMENT_NOTES.md`.
