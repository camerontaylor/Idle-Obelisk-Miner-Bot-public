# The Archaeology Plan: Buying Upgrades and Setting Stats

Built 2026-12-25 (owner request: "Create the ability to adjust stats and do
upgrades according to a plan or schedule ... It should be able to be
configured or run by an agent simply").

The bot does not work out what to buy. Whoever does the maths —
`tools/arch_optimizer.py`, an agent, the owner — writes a **plan**, and the
bot enacts it: it sets the stat split and buys the listed upgrade rows when
the fragments are there. The research behind the numbers is
[ARCHAEOLOGY.md](ARCHAEOLOGY.md); this file is the mechanism.

| Piece | Where |
|---|---|
| The plan and its checks | `config/arch_plan.py`, `config/arch_plan.json` |
| The taps | `features/arch_actions.py` |
| The workflow step | `arch_apply` (`features/workflows.py`) |
| The workflow | `Archaeology: enact the plan` (`config/config_workflows.py`) |
| The API | `GET/PUT/PATCH /api/arch/plan` (`web/arch_api.py`) |
| The command line | `tools/arch_plan.py` |
| The result of each run | `temp/archaeology/apply_latest.json` (+ 20 timestamped copies) |

Reading the same screens is the older, separate `arch_read` workflow
(`features/archaeology.py`), whose geometry and readers this builds on.

## The plan

`config/arch_plan.json` (git ignores every JSON file; the plan is local, like
`build_targets.json`). It is read again whenever it changes — no restart, no
reload. A file that does not validate is **not used**: the last good plan
stays active and the error shows in `GET /api/arch/plan` and in the log.

```json
{
  "help": "docs/ARCH_PLAN.md",
  "plan": {
    "enabled": true,
    "dry_run": false,
    "allow_gems": false,
    "split": {"Str": 18, "Agi": 8, "Per": 1, "Int": 0, "Luck": 23},
    "max_buys_per_run": 25,
    "min_interval_s": 1800,
    "max_interval_s": 43200,
    "note": "level 50 plan, 2026-12-25",
    "buys": [
      {"row": 22, "level": 8, "cost": {"currency": "epic", "amount": 68}, "note": "Flurry"},
      {"row": 29, "level": 3, "cost": {"currency": "legendary", "amount": 33}},
      {"row": 36, "level": 20, "cost": {"currency": "mythic", "amount": 38}, "note": "the mythic sink"}
    ]
  }
}
```

| Field | Meaning |
|---|---|
| `enabled` | Nothing is enacted while this is false. Default false. |
| `dry_run` | Read and log what it would tap, tap nothing. |
| `allow_gems` | Required before a gem row (3, 4, 5) may be listed at all: gems are a currency the rest of the bot spends too, so a plan that wants them says so explicitly (owner 2026-12-25). |
| `split` | The five stats, or `null` to leave the stat points alone. |
| `remainder` | Optional, one of `Str`/`Agi`/`Per`/`Int`/`Luck`: the stat that takes every point the split does not name, so the plan spends the account's whole total rather than the total it was written for. A plan's split is absolute and the point total is not - a level-up grants a point and the owner spends points by hand - so without this the granted point stays unspent forever, and a point the owner placed by hand is tapped back out because that stat now exceeds its target (owner 2026-12-28). The surplus is the plan's choice, not wherever the point was dropped: a hand-placed point is kept where it agrees with the plan and moved where it does not. Requires a `split`. `null` (the default) is the older behaviour, a surplus left unspent. **Nothing bounds it**: the bot cannot read a stat's cap off the screen, so if the remainder stat is already at its cap the plus button is dark and the run records `stat X: the plus button is dark at N` and carries on - the points stay unspent and the failure says so. Pick a stat with room. |
| `buys` | Ordered `{row, level}`: buy that engine row up to that level. The order is a **priority** order: `allocate()` reserves each row's fragments before the rows below it, so the first row in the list gets the currency. `row` is the engine numbering of `features/archaeology.ROWS`, the same numbers `tools/arch_optimizer.py` uses; `level` may not exceed the row's cap. |
| `cost.from_level` | Optional, inside `cost`: the level `amount` was costed **from**. Give it whenever you know it. `amount` covers the whole ladder the plan was written for, so once part of that ladder is bought the row's remaining levels are each over-priced - the same total spread over fewer levels. Row 30's 1040 over five levels, after three are bought, prices the fourth at **473 instead of 241**, and the row waits for fragments it does not need. With `from_level` the original ladder is rebuilt and the bought levels dropped off the front. A `from_level` that cannot be true (at or above the target, or implying fewer levels than are actually left) is ignored rather than trusted. |
| `cost` | Optional: what the remaining levels are expected to take **altogether**, not per level; the bot splits it across the levels along the row's own 1.2x (gem rows 1.05x) ladder. It is **never** used to decide what to pay — the game's own buy button decides that — but it is used for two things: working out when to look again, and reserving that currency for this row ahead of the rows below it. A row with no `cost`, a zero `amount`, or a currency the Upgrades header does not show (gems) takes part in neither: it bypasses the reservation and is limited only by the run budget and its own lit button. |
| `max_buys_per_run` | Levels bought in one run, default 25. |
| *(the prestige guard)* | Not a plan field: the accrual tick also defers for `arch_actions.PRESTIGE_QUIET_S` (150 s) after a prestige, because the game resets to floor 1 and the menus are unreachable while it happens. A manual Run ignores it. |
| `min/max_interval_s` | The floor and ceiling on the wait between accrual checks (30 min and 12 h by default). |

## How it runs

Two ways in, one workflow:

* **On demand** — the dashboard's Run button, `wf_run:arch_apply`, or
  `tools/arch_plan.py run`. The plan is enacted at once.
* **The accrual tick** — the workflow's half-hourly trigger. It does nothing
  until the income measured since the last run that actually read the
  balances says the cheapest unfinished buy can be afforded by now. That is
  `baseline()`, not simply the last run: a run that failed before it could
  read the header saves `balances: {}`, and comparing against that yields no
  rates at all, so the 00:49 failure on 2026-12-26 left the 02:35 run timing
  itself off a flat hour instead of its income. A changed plan is always due — the
  revision hashes the schedule fields too, so arming a dry run or shortening
  an interval is not held back by the deadline the previous run worked out. The
  gate costs no screenshot and no lock: when it is not due the step returns
  before it touches the game.

A run: mine → main menu → Archaeology → Upgrades → scroll to the top → set
the split → one pass down the list that only looks (what is there, at what
level, affordable or not) → the run budget handed out **in plan order**, so a
cheap row near the top cannot spend a budget the plan meant for a row further
down → a second pass that buys → back to the mine. It takes the in-game
action lock like any workflow and gives way to "Pause after current". Either
pass stops as soon as there is nothing left to look for, so a plan whose rows
sit near the top costs no further drags.

The workflow has no `close_menu` step before the `arch_apply` step: that
would capture the screen and tap before the accrual gate had a say. The step
gets back to the mine itself, after its guards.

`arch_apply` is in `config_workflows.RESTORED_WORKFLOWS`, so an install whose
saved `user_workflows.json` predates it gets the shipped definition back at
load time (a saved definition is left exactly as saved).

### Why it cannot run away

Every tap is checked against the frame it was decided on, and verified
afterwards:

* a row is bought only when its own panel was identified in that frame, and
  only through the buy button at `(730, panel top + 83)`;
* the button's **mean red** says whether the cost is affordable — lit
  144–161, dark 78–93 on the frames of 2026-12-25, the same `LIT_MIN_RED` of
  125 that `features/targets.py` uses for the game's other Buy buttons. A
  dark button is left alone, so the bot never taps a purchase it cannot pay
  for;
* the plan's **order binds for any row that carries a `cost` in a currency
  the header shows**, because `allocate()` reserves the fragments as well as
  the run budget. It walks the plan in order and takes each row's cost
  estimate out of that currency's purse, so a row further down gets only the
  levels the purse still covers and is otherwise recorded as "the fragments
  are spoken for by a row higher up the plan". A row without a positive
  estimate, or one whose currency the header cannot report, is not reserved
  for and does not reserve — it is held back only by the run budget and its
  own lit button, exactly as before. The estimate covers the row's whole
  remaining ladder, and a level costs **1.2x** the one before it (1.05x on a
  gem row), so `level_costs()` recovers the individual levels from it rather
  than splitting it evenly: the allocator only ever asks "can I afford the
  next single level", and on row 30's five levels for 1040 legendary the
  average of 208 is nowhere near level 16's real 140. The even split refused
  that row at 123 legendary on 2026-12-26 02:35 with its button nearly
  within reach, and overstated row 36's next level by 2.1x, the distortion
  growing with the length of the ladder. Without this the
  order did nothing: the buying pass walks the list top to bottom, so on
  2026-12-25 21:22 row 20 (last in the plan) spent 230 of the 308 epic and
  row 21, which the plan put first and which would have maxed the row for
  160, came back "cost not affordable". The estimates only reserve — the lit
  button is still the only thing that spends — so a high one delays a row to
  a later run and a low one only returns the old behaviour;
* the buy press is held for `BUY_HOLD_MS`, **320 ms**. These buttons do not
  take the adb minimum of 100 ms, which is what `TAP_HOLD_MS` 30 is raised
  to: the first live run pressed a lit button with 222 epic against a cost
  of 19 and bought nothing, and the 21:16 run bought on the 320 ms retry
  after the normal press had again done nothing
  (`temp/archaeology/apply_frames/20261225_211639/note.json`). So the proven
  hold is the first press and no level pays for one that cannot work. The
  **stat +/- buttons are not affected** — the 21:34 run moved a point on one
  plain press;
* a row that still does not take is pressed once more, longer again
  (`BUY_RETRY_HOLD_MS`, 640 ms), and then left alone. The frames of both
  attempts are kept under `temp/archaeology/apply_frames/<time>/` with a
  note — when the longer press is what bought it, too, because that is the
  answer to the first live run. Each attempt has its own frame budget and
  always keeps the frame that decided it;
* if the screen after a press is not the Upgrades list any more — a popup, or
  anything the reader does not know — the run stops there with its frames
  saved, rather than pressing on across a dialog;
* after a buy the level box must show one more (or the row must have vanished
  from the frame at its cap, which is how the game hides a maxed row — a row
  still on screen whose level cannot be read is never counted as bought). A
  tap that changes nothing **stops that row** instead of being repeated;
* stats: points are freed with the minus buttons before any are spent, a plan
  asking for more points than the account has is refused whole, each tap must
  move the value by one, and a dark button or a tap that does nothing stops
  that stat;
* the Archaeology page is re-checked before every tap, there is a per-run buy
  budget, and the run always tries to end on the mine.

Worst case for a wrong assumption is therefore one wasted tap on a known
button, and a failure line in the result file.

Every attempt saves a result — including a switched-off plan, an empty one
and a run that never reached the Archaeology page — so `apply_latest.json` is
never an older run in disguise, and the records of what was already bought or
set survive a run that is cut short. `tools/arch_plan.py run` exits non-zero
when the result lists failures.

## The Archaeology tab

Since 2026-12-28 the dashboard has an **Archaeology** view
(under Plan, `#arch`)
(`web/static/js/dashboard-arch.js`, `web/arch_api.py`) for the four things
that used to need an agent and a terminal. It polls `GET /api/arch/plan` only
while it is on screen; one answer carries the plan, the builds and what the
optimizer is doing.

**Stat build.** Two buttons, *Farming* and *Deep delve*. Each sets the plan's
`split` to a named build and queues `arch_apply`, so it happens now rather
than at the next accrual tick. Each also sets `remainder` to `Str`: a build
is worked out for the points the account had when it was calculated, so
without it a later level-up leaves points unspent and a point the owner
placed by hand is tapped back out. The build the plan already names is
marked, and its button says *Re-apply* - after a respec by hand that is the
one press that puts it back. The card also shows whether the plan is on,
whether it is a dry run, and whether the tick is due.

**Archaeology.** The account as `temp/archaeology/latest.json` last saw it:
level, highest stage, max stamina, unspent points, the five fragment tiers,
and the upgrade rows still worth buying (the reader stores only those; the
maxed ones go to `assumed_max`). *Read now* queues `arch_read`. When that
read did not name every card the card says so in red, because a card the
reader cannot see is a card the engine is not given.

**Crosshairs.** *Run* for `arch_crosshairs_fast` and `arch_crosshairs`, with
each one's enabled state and last result. The fast row also has the workflow's
Auto switch: on, the mode starts by itself while the Digsite is open by hand
(watcher `digsite_open`, PROJECT_CONTEXT "Archaeology crosshairs, instant").

**Recalculate builds.** Runs `tools/arch_optimizer.py search` itself; see
below.

### The named builds: `config/arch_builds.json`

`config/arch_builds.py`, a separate store from the plan. Two builds, both
optional:

| Build | Optimizer target | What it is for |
| --- | --- | --- |
| `farming` | `mythic` | most of the fragment tier still being spent |
| `depth` | `reach` | most likely to enter a stage past the highest reached |

Each holds `split`, the `rates` it was measured at (per minute, for display),
the `points` it was worked out for, `target`, `note`, `source` and
`updated_at`. Same contract as the plan: re-read whenever the file changes, a
file that does not validate is not used and `error()` says why.

They are deliberately **not** fields of the plan. A build is a candidate, not
policy - and a plan with an unknown field is refused whole, which stops both
the stat setting and the buying. Adding `remainder` to the plan file before
its code was deployed would have done exactly that (2026-12-28), and a
separate file cannot.

### Running the optimizer: `features/arch_search.py`

The *Calculate* button starts `tools/arch_optimizer.py search` as its own
process: `nice -n 19`, a small `--jobs` (4 by default, 8 at most), both
targets in one pass, and `--json` so nothing has to parse the human table.
One run at a time.

It sends the **cheap recipe** of [ARCHAEOLOGY.md](ARCHAEOLOGY.md) step 5 and
gives every pass its size (`arch_search.command`): `--step 2 --runs 15`, then
`--radius 2 --refine-runs 200`, then `--top 10 --final-runs 20000`. A flag
left out takes the tool's default, and those are the exhaustive ones: the
first live press of the button (2026-12-28) sent neither `--step` nor
`--runs`, which at 66 points is 511,070 splits x 60 runs, and was stopped
after 2 h 21 min with the first pass unfinished. Measured with the flags, at
67 points on 4 jobs beside the running emulator: **39 minutes** (2,358 s: 14
for the first pass, 25 for the other two).

Two of those sizes are there because the builds are written without anyone
reading the table first:

* The finalists run 20,000 times each, the count `compare` uses, not the
  tool's 3,000. `reach` was 0.1% of runs that night, three runs in 3,000: one
  split led another 0.267% to 0.034%, and 20,000 runs put them at 0.11% and
  0.12%. Ten finalists per target instead of forty pay for it.
* `--target floor` is searched too, though no build is named after it. At 15
  and 200 runs almost every split scores 0 on `reach`, so the deep builds
  only reached the final pass by luck; mean deepest stage is measurable at
  those counts and carries them there, where `reach` is then measured.

What it does **not** do is compare the winner with the split in use. A winner
inside the 1% tie band of the current one is still written as the build
(2026-12-29: `21/5/16/0/25` over the live `22/5/15/0/25`, +0.7%). Pressing
*Set* on it would move two points for nothing; `compare` the two first.

* It is **deterministic** - fixed seeds per pass - so no judgement is
  delegated. The judgement is which target to live by, and that is the two
  buttons.
* It is most of an hour of pure CPU **on the same Mac as the emulator**,
  which is why it runs nice and on few cores: a starved emulator misses taps.
* It runs in its own session, so a bot restart does not kill it half-done.
  `status()` collects a finished run instead of a thread waiting on it, and
  is idempotent (`applied_at`).
* A result file older than the run that was started is **not** that run's
  result; a failed search must not report the previous winners.
* **macOS and Linux only.** The command is `nice -n 19 python3 ...` and
  `start_new_session` is a POSIX idea; none of it exists on Windows, which
  this repo also ships installers for. A Windows install gets an Archaeology
  tab whose other three cards work and whose Calculate button says why it
  does not, instead of a `FileNotFoundError` from `nice`. The check is the
  last one `start()` makes: everything else is about the request, and this is
  about the machine.
* A pid alone does not prove a search. After a restart there is no `Popen`
  left, so the pid is checked against `ps` before it is believed: a recycled
  pid would otherwise read as a search that never ends, and `cancel()` would
  SIGTERM that process's whole group.
* A search is refused on a read that did not name every card, unless
  `force`. At level 65 the missing 16th card understated the depth tail by
  about half.
* `reach` is the share of runs that pass the highest stage. When nothing in
  the grid manages it that share is 0.0 for every finalist and their order
  says nothing, so the deep build falls back to the mean deepest stage.

When it finishes, the two winners are written to `config/arch_builds.json`.
It never touches the plan: the bot keeps the split the plan already names
until a button is pressed.

| Route | What it does |
| --- | --- |
| `GET /api/arch/read` | the saved read, trimmed for display |
| `PUT /api/arch/builds` | replace the named builds |
| `POST /api/arch/build/<name>` | set the plan's split to that build |
| `POST /api/arch/search` | start the optimizer (`jobs`, `radius`, `force`) |
| `DELETE /api/arch/search` | stop it (the whole process group) |

## Using it from an agent

```bash
# what the plan is, when it is next due, the last read and the last run
uv run python tools/arch_plan.py show

# write a plan (replaces the buy list)
uv run python tools/arch_plan.py set --split 18/8/1/0/23 \
    --buy 22:8:epic:68 --buy 29:3:legendary:33 --buy 36:20:mythic:38 --enable

# enact it now and wait for the result
uv run python tools/arch_plan.py run --wait 300
```

The scheduled loop an agent runs is:

1. `curl -s -X POST localhost:6001/api/command -d '{"cmd":"wf_run:arch_read"}'`
   (owner-authorised) and wait for `temp/archaeology/latest.json`;
2. `uv run python tools/arch_optimizer.py --from-game ...` to work out the
   split and the upgrade order;
3. `tools/arch_plan.py set ...` to write what it decided;
4. `tools/arch_plan.py run` to have it enacted, or leave the accrual tick to
   do it when the fragments are there;
5. read `temp/archaeology/apply_latest.json` (or `GET /api/arch/plan`) and
   report.

`GET /api/arch/plan` answers with the plan, its revision, whether the tick is
due and why, the last read and the last run; `PUT` replaces the plan, `PATCH`
changes single fields (`null` restores a default).

## The first live run (2026-12-25 20:21)

One level of row 22 (Flurry), 19 epic against 222 on hand, `max_buys_per_run`
1, no split change. **The buy did not take**, and the design held: zero levels
bought, nothing else touched, ended on the mine, and the result file said why.
An agent-job capture straight afterwards confirmed row 22 still at 5/10 and
its neighbours (21 at 19/20, 28 at 10/15) untouched, so the press did not land
on another row either.

Ruled out from that capture: the coordinate (the tap went to 730,490; the
button's red box was x 658-801, y 445-541, centre 729,493), the lit test (mean
red 141, and epic 222 against a cost of 18.66), and the list still moving (it
had been still for ~1.5 s). Navigation taps in the same run worked, so it is
specific to that button. An Archaeology run was in progress at the time (Stage 21, abilities on Auto),
but that is not a candidate: the owner confirms a dig is always running and
buys these rows by hand while it is.

Still unknown, and what the next run's saved frames should settle: whether the
press was simply too short (the adb minimum is 100 ms; a hold-to-buy button
would want more) or whether the press opened something the reader does not
know. Note that a plain tap does buy on other screens — `star_levels` buys a
star level with one — so whatever this is, it is particular to these rows. Until a live buy is confirmed, treat the buy path as unproven; the stat
path has not been tried at all.

## Open items

* No dashboard view yet: the plan is edited through the API, the CLI or the
  file. The Targets tab is the model to copy if one is wanted.
* Gem buying is built and tested but not authorised: no plan sets
  `allow_gems` yet (owner 2026-12-25: "The initial setup will not include
  gems just yet").
* `cost` is written by hand (or by the agent) from the row's buy button. The
  bot does not read the cost text, only whether the button is lit.
* The accrual estimate uses the fragment balances of two consecutive runs. It
  is a rough rate: a run that spends fragments shows no income for that
  currency, and the estimate then falls back to an hour.
* `features/archaeology.py` has no entries for the stage 28/30/32 rows
  (37/38/39), so a read — and therefore a plan naming them — is not possible
  until they are added.
