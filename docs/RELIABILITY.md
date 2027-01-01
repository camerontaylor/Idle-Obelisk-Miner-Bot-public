# Reliability, Configuration and LAN Access

Updated: 2026-10-23. Supplements [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md).
Existing feature flows and local configuration files
are preserved.

## Success and Statistics

`core.tapper.tap()` confirms that an ADB command completed without a reported
error. It does not confirm receipt of an in-game reward. Freebies, Founders,
the initial Lootbug click and workflow click steps check this return value.
A failure does not increment the failed action's counters or trigger dependent
actions. Workflow click failures abort the workflow. `optional` still permits
missing image matches, but does not permit an ADB click failure.

Freebie-Gems remain estimates calculated from submitted claim clicks and
`FREEBIES_DIAMONDS_PER_CLAIM`. The dashboard and logs explicitly label them as
such. A successful claim click remains counted if the subsequent close click
fails; the overall cycle then reports failure. Founders clicks each detected
bundle once and checks a fresh frame for further bundles within its chain cap.
The Lootbug Buy retry flow remains unchanged.

Freebies checks its activation generation before further game actions, so OFF
or OFF/ON during a capture, match or wait cancels the old cycle. An in-flight
ADB call completes and a successful claim stays counted, including in statistics
if it was sent before pause. Cancellation sends no automatic cleanup taps; an
already opened menu can remain open for manual handling. Existing blocking
action-lock acquisition and the central command dispatch behavior are retained.

Scheduler wake events no longer shorten workflow waits or repeat intervals.
Only master cancellation or stop can shorten these action waits. Reload still
applies at execution boundaries. For If template conditions, `fail_wf` aborts
on a nonmatch (including an unavailable template) or unavailable screenshot;
the default policy retains ordinary visible/not-visible branching. Repeated
workflow swipes intentionally continue after a failed swipe and report the
combined failure afterward.

Actual reward verification requires a reliable, agreed visual indicator in the
game. No additional image search or balance measurement has been introduced.

## Verified Taps (experiment, branch `exp/verified-taps`)

A successful ADB tap can still be dropped by the game (2026-12-05 01:04
incident: the main-menu tap after a Grainbow run left the screen unchanged
1.1 s later and the Contracts step ran on the mine). `click_template` and
`tap_xy` steps take an optional `expect`:

- a condition (any registered kind or `all`/`any`/`not` combinator, e.g.
  `template_visible` of the tile the next step taps), or
- `"changed"`: the 18x32 grey signature (`core/stuck_guard.signature`) of
  `expect_roi` (blank = full screen) differs from the frame before the tap
  by at least `STUCK_GUARD_SAME_DIFF` (12) grey levels in some cell.

After the step's taps the engine checks fresh frames of the workflow slot
about every 0.3 s for up to `expect_timeout_s` (default 2). Unmet, it taps
again up to `expect_retries` times (default 1, at most 5); `click_template`
re-locates its template on a fresh frame first (if the template is gone and
the expectation still fails, the step fails). Right before every re-tap
(both step types) the expectation is checked once more; met late, there is
no re-tap (`expectation met late, no retry`), so a menu that opened just
after the timeout is not toggled closed. Only the built-in main-menu open
steps use `expect`; no confirm or other destructive tap (e.g. Prestige +
Confirm) is ever re-tapped (pinned by a test). Each retry logs
`[WF] tap not taken: retry n/m`. Still unmet: the step fails; `optional`
on a `click_template` turns that into a functional miss (`last_step_failed`)
and `on_error: "continue"` applies as for any failure. Either way an
automatic flight-recorder bundle `wf_<slug>_tap_not_taken` is requested
(recorder rate limits apply). A failed capture never counts as met, and a
cancellation during the wait stops without retry. Without `expect` nothing
changes (no extra capture). Validation rejects anything but `"changed"` or
a valid condition, and `use_prev_screenshot` anywhere inside it.

## JSON Saves on Windows

`config/json_store.atomic_write_json` replaces the target with `os.replace`.
Windows refuses that (`PermissionError`, WinError 5) while another process
briefly holds the file open (virus scanner, indexer). The replace is retried
up to six times with short waits before the error is raised; the original
file stays intact and the staging file is removed either way. This was the
cause of the intermittent `test_gem_statistics`/`test_secret_key` failures.

## Global Pause

**Pause after current** sets `state.automation_paused`. Each feature checks it
directly before taking the action lock for new work and postpones instead;
the action that already holds the lock finishes normally, so a pause never
interrupts a workflow, a feature cycle or a Lootbug purchase halfway. A
pause therefore never leaves a menu open by itself. The `stars` watcher takes
no action lock but also stops tapping while paused. Tests:
`test_workflow_safety.py` (queue kept, running flow finishes, resume continues)
and the per-feature pause tests.

The dashboard button sends `automation_pause` or `automation_resume`, whichever
the shown state calls for; both are idempotent (`[PAUSE] already paused`).
`automation_pause_toggle` still works for scripts. A toggle sent twice (double
tap, two browsers, a resend after a reconnect) would undo itself, so the
dashboard never sends it; it also ignores further taps until the bot confirms
the change in its state.

**Who paused it is in the log** (owner 2026-12-26). The dashboard's buttons
emit over Socket.IO (`on_command`); a script, tool or agent POSTs to
`/api/command`. These are two different endpoints, so the distinction is
structural rather than a guess from headers or the user agent. Both producers
queue `(command, source)` and `_dispatch` names the source in every `[CMD]`
line and in the pause lines:

```text
[PAUSE] automation paused after the current action - requested by dashboard button at 192.168.0.12
[PAUSE] automation resumed - requested by API request from 127.0.0.1
[PAUSE] automation resumed - requested by auto-resume (AUTO_RESUME_PAUSE_MIN)
[PAUSE] already paused - API request from 127.0.0.1 asked again, nothing changed
```

An unattributed `[CMD] automation_pause` at 21:30:40 on 2026-12-26 cost four
sessions an evening of clearing themselves one at a time. Tests:
`test_dashboard_security.py`.

**A restart pauses the bot itself, so a deploy always leaves a pause in the
log.** `obelisk-bot restart` runs `pause_bot` before stopping the process, so
the current game action finishes instead of being killed mid-menu, and that
sends one `automation_pause_toggle` from `127.0.0.1` about three seconds after
the command. The pause is re-applied afterwards only if the bot was *already*
paused when the script looked (`WAS_PAUSED`), so a deploy that found the bot
running leaves a pause with no matching resume in the log. It is normal. On
2026-12-26 one of these was investigated for an evening as an unexplained pause
and the owner was asked twice whether it was theirs. Anything reading the log
for a pause that a restart cleared must exclude this one by its attribution tag
-- a real click reads `dashboard button at <ip>` -- because a check keyed on
`automation_pause` alone fires on every single deploy.

**A pause does not stop queued work; it accumulates it.** Queued workflow runs
and agent jobs stay queued until resume and then fire at once, so the longer a
pause lasts the larger the burst behind it. On 2026-12-26 a two-second
resume/pause cycle released an agent job that had waited 515 s, which navigated
the game off the page a human was working on. Before a pause that exists so
the bot stays quiet, drain or cancel the queue (`tools/agent_job.py list`, then
`cancel ID`) rather than trusting the pause alone.

**A guard that tests current state cannot protect a window that needs the
state to persist.** `auto_resume` (`AUTO_RESUME_PAUSE_MIN`, a `LIVE_KEYS`
setting) is the only actor that changes pause state with no command behind it,
so a pause expires on its own. `deploy_phase.sh` aborting when it sees a pause
protects against acting *while* paused and is blind to a pause that lapses
mid-operation. Any operation needing a lasting pause must extend the timer,
not merely check the pause once.

**With a positive `AUTO_RESUME_PAUSE_MIN`, raising it is the only way to
lengthen a pause that is already in force.** Pressing *Pause* again does
nothing: `_dispatch` returns at
`want == state.automation_paused` before `auto_resume.note_pause` runs
(`bot_app.py`), so the timer is not renewed and the automatic resume still
arrives at its original time, with only an "asked again, nothing changed" line
in the log to say so. *Resume* then *Pause* does restart the clock, because the
second command really does change the state, but it leaves the bot running in
between: that is the gap which released a 515 s-old agent job on 2026-12-26 and
walked the game off the page a human was working on. The expiry is recomputed
live from the pause start plus the setting, so for a positive setting raising
it extends a pause in progress and lowering it shortens one (reverting 40 to 15
while paused would have expired the pause in the past).

Two edges follow from `due()` comparing against the pause *start*
(`features/auto_resume.py`), and both have a sign opposite to the intuition:

- **0 is off, not short.** `due()` returns `None` for `limit <= 0`, so setting
  the timer to 0 gives the pause no expiry at all, and raising it from 0 does
  not extend anything -- `automation_paused_since` was recorded when the pause
  began whatever the limit was, so a pause already older than the new limit
  resumes on the very next tick.
- **The limit covers the whole pause, not the rest of it.** A pause that began
  14 minutes ago, given a 20-minute limit for a 10-minute operation, expires
  6 minutes into the operation. Set the limit to **elapsed pause time plus
  remaining operation time**, and read `pause.paused_s` from `/api/state` to
  find the elapsed part rather than guessing it.

Put the revert in the script that ends the operation so it cannot be forgotten.

A second tap within 0.6 s of the first is ignored: the bot can confirm between the
two taps of a double tap, and the second would undo the first.

The button stays usable while the dashboard reconnects (a phone freezes the tab
whenever it is left). The page carries the bot's state, a page that comes back
into view reconnects at once, and a command given before the socket is up waits
for it. *Offline* appears only after 8 s without a connection
(`OFFLINE_AFTER_MS` in `dashboard-core.js`) or when the server refuses it.
A waiting command is dropped with a message once it is older than that same
8 s, whether or not *Offline* is showing: on the failed deadline, when the page
comes back into view, and before a reconnection flushes the queue. When
*Offline* appears, every waiting command is dropped, however recent. So a pause
never arrives unexpectedly later, and a dropped pause or resume also clears the
button's pending state. Tests: `test_dashboard_connection.cjs`.

## Settings Without a Restart

`POST /api/config/settings/patch` takes `{section: {key: value}}` with only the
keys to change. Under one lock it merges them into `user_settings.json`,
validates the merged document as a whole (nothing is written or applied when
any value is invalid), writes it atomically and then sets the changed
**live** settings (`config/registry.py` `LIVE_KEYS`) on the settings module.
The response lists `live` (key, old, new) and `restart` (keys saved but not in
use). Because only posted keys are touched, a form loaded earlier cannot write
stale values over a change made elsewhere (the Run page, a second browser, a
hand edit). `GET /api/config/pending` compares the file with the settings
module and lists what a restart would change. The patch route is the only way
to save: `POST /api/config/settings` (whole document) was removed on 2026-12-30
(S4 of [SIMPLIFY_PLAN.md](SIMPLIFY_PLAN.md)) and answers 405. Its body became
the entire file, so a partial body wiped every other saved setting
(2026-12-10).

The combo rows (the Bombs page, `/api/combos`) are read from
the strategy store on every check, so a saved row applies at the next check
without a restart. There is no switch between them and older rules: the rows
are the only bomb, pulse and suit decision (the switch `COMBO_ROWS_ACTUATE`
went on 2026-12-30). When the rows cannot be read the check decides no bomb
and the slot keeps what is firing.

## Configuration Protection

`config/validation.py` validates API input and loaded local settings: object
structure, allowed fields, boolean/numeric/string types, finite numbers, value
ranges, ordered ROIs, relative image paths, and workflow steps and conditions.
Actively used subworkflow targets must exist. Disabled steps
may contain incomplete drafts; supplied fields remain type-checked.

Existing Founders/Lootbug migrations are preserved. The older editor value
`area: [0]`, representing the default scroll area, is normalized to `null` in a
copy. The editor now produces `[]` for blank ROI fields. A valid empty workflow
object `{}` removes all workflows, including after restart, except `founders`,
`lootbug`, `freebies` and `notices`: the loader adds a missing one of these four
back (their Auto switch turns them off). A missing file, or an invalid file at
startup, selects all built-in definitions.

`config/json_store.py` first writes the complete settings or workflow document
to its own temporary file in the destination directory, calls `flush` and
`fsync`, and publishes it using `os.replace`. On failure, the previous file is
preserved and the temporary file is removed. Reads and writes share an
in-process lock, including for Windows file-sharing compatibility. Concurrent
saves use the last successfully saved whole document; edits from multiple
devices are not merged automatically. The lock does not coordinate separate
bot processes or external editors.

Invalid API input returns HTTP 400 with a field path; write failures return
HTTP 500. Invalid local settings are rejected with a warning and defaults are
used. Invalid local workflows leave the built-in defaults active at startup.
The invalid files are not overwritten. A failed reload retains the previously
active workflow definitions.

## Safe Workflow Reload

`reload_cfg` only requests a reload. The workflow worker loads and validates the
new definitions at an execution boundary. A running parent workflow and all its
subworkflow calls keep the same definition generation. Results and counters are
recorded before the swap. Other queued manual requests are retained if their
workflows still exist: manual clicks and triggered runs share the trigger
queue and entries for removed slugs are dropped. A new request arriving during
loading remains pending as another request. Reload never shortens running
waits.

Definitions and their runtime metadata are published together under
`state.workflows_lock`. Existing activation flags, counters and timestamps are
retained for surviving slugs; removed slugs are cleaned up. The lock protects
only brief metadata accesses and is not held over game actions or waits. The
dashboard exposes `pending`, `applied` or `error`, including an error message;
logs distinguish the request from completion. **General settings still require
a process restart.**

## Changing a workflow timer

Owner, 2026-12-27: "it should be simple to configure the timers for workflows,
on the UI and from an agent tweak. That kind of tweak is the entire reason we
have a 'runtime' branch." A timer change is a number, not a design decision, and
it should not cost a PR, a CI wait or a review. There are two routes; they are
not equivalent, and the difference is not about effort.

**The route in use: a `runtime` commit.** Edit the workflow's `triggers` in
`config/config_workflows.py`, commit to `runtime`, deploy, and PR it back to
`main` afterwards. The shipped definitions stay the single source. This needs a
**process restart, not `reload_cfg`**: `load_workflow_definitions()` reads
`config/user_workflows.json`, and with no such file it falls back to the
already-imported Python module, so a reload re-reads the same objects.

**An exception:** `craft_and_buy` takes its timer from the live setting `CRAFT_EVERY_MIN`
(Run page, no restart; `config/workflow_timers.py`).

**The dashboard editor route.** The workflow editor has an `every_s` field per
trigger, and `POST /api/config/workflows/full` plus *Reload* applies it without
a restart. Since 2026-12-31 (docs/SIMPLIFY_PLAN.md S7) that endpoint writes only
the workflows that differ from the shipped ones to `config/user_workflows.json`
(`config_workflows.saved_form`: `{"format": 2, "workflows": {...}, "removed":
[...]}`), and `load_workflow_definitions()` lays them over the shipped
definitions (`full_collection`). So one edit to one number saves that one
workflow: it alone stops following code-side changes, and every other workflow
keeps receiving shipped step fixes, new watchers and retired steps. A file saved
before that date has no `format`; it is the whole collection and loads as it
did (every workflow in it is frozen, a shipped workflow it lacks stays
deleted) until the next Save rewrites it. The live bot has no such file; the
`runtime` commit stays the route for a change that should last in the repo.

## Stuck Guard (experiment, branch `exp/stuck-guard`)

`core/stuck_guard.py` adapts AzurLaneAutoScript's click record and stuck
timer (`module/device/device.py`: 12 clicks on one button or 6 each on two
of the last 15 raise `GameTooManyClickError`; a timer on awaited buttons
raises `GameStuckError`). Settings section **Stuck Guard**
(`STUCK_GUARD_*`, restart required), mode `observe` by default.

Inputs, all without ADB: `core.tapper.tap` reports each sent tap with a
name (a workflow template or `tap_xy(x,y)`/`buy_rows:<row>`, a feature label
such as `lootbug:<what>` set with `stuck_guard.name_next`, a registered
`features/floors.py` button, else `<scope>@x,y` on a 60 px grid). The scope
is the workflow step type (`with stuck_guard.scope(stype)` around each step)
or the worker thread name. `screen_cache.capture_screen` hands every decoded
capture; only an 18x32 grey signature is kept. Workflows report each step,
each step failure and each completed run.

| Rule | Default | Fires when |
| --- | --- | --- |
| `same_target` | 6 taps / 60 s, cell diff < 12 | one name tapped that often while every frame after the first tap differs from the last frame before it by less than 12 grey levels in every signature cell. Without such frames the rule does not fire. |
| `click_loop` | 12 / last 15 taps, 180 s | ALAS's rule: one name 12 times, or two names 6 each. A workflow that completes removes its taps from the history (ALAS clears its record once a page is reached). |
| `step_loop` | 30 entries / 60 s | one workflow step (slug, depth, index, type) entered that often. |
| `step_abort_loop` | 3 aborts / 15 min | one workflow step aborted its workflow that often. |
| `no_progress` | 5 min | automation active (game running, not paused, not emulator-restarting) and the monitor (every 15 s, `frames.latest(max_age=CHECK_S * 2)`, `ui_nav.where`) saw neither the mine HUD nor a known menu while the action lock was held. Auto off does not suppress recovery in `act` mode when no workflow runs. |

Legitimate repeats are recorded but never counted (`EXCLUDED_SCOPES`, tested):
the star catcher's passive taps, event collection holds and paths
(`event_collect`), taps 2..n of a step's own `count`/`clicks`
(`step_repeat`, e.g. craft_and_buy's `tap_xy` count=20) and the guard's own
recovery taps.

Response, once per reason per 10 min and only in a running bot: a
`[STUCK] <reason>: <detail>` line and a flight recorder incident bundle
(`stuck_<reason>`, always an automatic bundle: written only with the
recorder and `FLIGHT_RECORDER_AUTO_DUMP` on, in the automatic quota, so it
never evicts a manual bundle). Mode `act` also asks the running workflow to
stop at its next step boundary: it returns "error" after
`ui_nav.back_to_mine`, which re-checks the screen after each tap and never
taps an unknown screen. Taps, step responses and abort requests are keyed on
the top-level run (`run_started`/`run_ended`), so steps of a nested
`call_workflow` see the request too; every run end, whatever its result,
drops a request left for that run.
A `no_progress` with no workflow running is recovered by the monitor under
the action lock (it checks "Pause after current" first and skips when the
lock is busy). Click loops from feature workers outside workflows are only
logged.

`tools/stuck_replay.py bot.log.3 bot.log.2 bot.log.1 bot.log` replays a
log through the same detectors (read-only). A log has no frames, so
`same_target` is listed as unverified candidates; unlogged taps (floors,
targets, ui_nav) are missing; `no_progress` uses level scans, floor banners
and star catches as mine evidence. Tests: `tests/test_stuck_guard.py`.

The monitor reads only the frame loop's `core.frames` store, never captures.
When the newest frame is 60 s old it logs one `[STUCK] no new frame for 60 s`
warning, re-arms when a fresh frame returns, and resets during an emulator
restart; `act` recovery still captures its own fresh `stuck_scr` frames.

## Windows Left Over the Game (overlay guard)

Owner 2026-12-12 ("add hardening"), after the 2026-12-11 23:20 stall: a
Freebies scroll opened a Google Play purchase, Play showed an error sheet,
the sheet hid the running check, and every feature skipped "game not running"
for 35 minutes until it was cleared by hand.

- `features/overlay_guard.py` (setting `OVERLAY_GUARD`, on by default, live):
  once the game has looked "not running" for 60 s (not while paused), every
  10 s it takes a fresh frame (`overlay_scr`) and, with the action lock (never
  waited for):
  - **another app in front** (`dumpsys window` `mCurrentFocus` is not
    `EMULATOR_GAME_PACKAGE`, e.g. `com.android.vending`'s billing sheet;
    automator note 2026-12-12) gets the **Back key** once per stall. If the
    focus cannot be read, an **Android sheet** stands in (rows 1100-1600 at
    least 50 % near-white; 0.80 on the Play error sheet, at most 0.02 on every
    full game frame in `tests/data`, snow floors included). Back only cancels
    or dismisses, nothing inside such a window is ever tapped, and Back is
    never sent while the game itself has the focus. A game menu found under
    it is then closed;
  - a **game menu, the main menu or the floor panel** left open is closed with
    `ui_nav.back_to_mine` (known close buttons only), at most three times;
  - **anything else** gets no input. After 5 minutes of stall one
    `[OVERLAY] stalled: ...` line and an incident bundle (`temp/incidents/`)
    report it for the watcher.
  The guard only starts when the running check fails, and game menus never
  make it fail: the top-left running icon scores 1.00 on every menu page, the
  main menu and the floor panel in `tests/data` (0.42 under the Play sheet).
  So a menu opened by hand is never closed by it.
  Frames of each new screen kind go to `temp/overlay/`. Logs: `[OVERLAY] game
  not running for Ns; screen: <kind>`, `... -> Back key (n/2; never a tap
  inside it)`, `closed menus -> <page>`, `game visible again after N min`.
- **Freebies** closes whatever its visit left open (`freebies._visit` ->
  `_leave_store`), also after a failed or aborted visit, while it still holds
  the action lock, with the same `back_to_mine`.

## Access from Multiple Devices on the Home Network

The server continues to bind to `0.0.0.0:6001`. Phones, tablets and other
computers open the bot's address, such as `http://192.168.178.50:6001`, or a
hostname resolvable on the home network. Each browser sends API requests to the
server address it opened. A client-device list or permission to use client IPs
as origins is not required. Existing Windows Firewall rules were not changed.

HTTP and Socket.IO validate the origin's scheme, host and port. Other private
origins, different ports and `Origin: null` are rejected. Engine.IO uses the
same validation for polling and WebSocket upgrades instead of wildcard CORS.
Direct LAN clients are checked using their actual peer IP; Tailscale peers
(100.64.0.0/10, fd7a:115c:a1e0::/48; since 2026-12-04, owner request) count
as trusted like the LAN, so the dashboard opens at
`http://<saturn tailnet address>:6001` from any tailnet device; `X-Forwarded-For`,
`X-Forwarded-Host` and `X-Forwarded-Proto` do not grant exceptions. A reverse
proxy requires a separate, explicitly configured integration: the environment
variable `OBELISKBOT_TRUSTED_ORIGINS` (comma-separated exact origins, e.g.
`https://obelisk.wedrifid.dev`, set by `obelisk-bot` on saturn since
2026-12-06) accepts those browser origins in addition to the server's own; the
peer-IP restriction still applies to the proxy (Caddy on ceres, a LAN/tailnet
address), and the proxy's own vhost limits clients to the tailnet.

Local scripts without an Origin header remain supported. Mutating HTTP
requests without an Origin require `Content-Type: application/json`; a supplied
foreign Referer or `Sec-Fetch-Site: cross-site` is rejected. This is not user
authentication: devices on the trusted LAN can control the bot. A mandatory
password was not added, consistent with the agreed usage. The existing
`OBELISKBOT_ALLOW_PUBLIC` environment variable still disables only the IP
restriction, not origin validation; it is not required for home-network access.

## Automated Verification and Manual Acceptance

Without starting the bot or performing real ADB/game actions:

```text
python -B -m unittest discover -s tests -v
node --test tests/test_dashboard_connection.cjs tests/test_dashboard_editors.cjs
```

In addition to the existing tests, `test_action_results.py`,
`test_config_safety.py`, `test_workflow_safety.py` and
`test_dashboard_security.py` cover click failures, counters, API validation,
atomic file operations and failures, concurrent readers/writers, nested
workflows, cancellation, reload and LAN-device access. JavaScript tests cover
connection handling and editor serialization. `.github/workflows/tests.yml`
runs the checks on Ubuntu with Python 3.13 and Node 22: the Python suite in
four parallel shards (`tools/ci_shard.py`, split by test count; `--list` prints
a shard's files) and all `tests/*.cjs` in a job of their own
(`all_pythons` on a manual run adds 3.10 and 3.14). It runs for PRs and pushes
to `main` and `runtime`; other branches need a manual run. A change that only
touches `docs/` or Markdown files starts no run, and a new push to a PR cancels
the run before it. Windows, the installers' platform, runs the whole suite
nightly and on request (`gh workflow run tests.yml --ref BRANCH -f
windows=true`); it took about 13 minutes per run there, which is why it left
the PR path on 2026-12-31. When a PR may merge is in `AGENTS.md`, "Merging". A local test
run does not confirm that the workflow has already run on GitHub.

After an intentional restart, check manually:

1. Open the dashboard on the bot PC and a second LAN device; status and
   connection must appear. Fully reload the page if the browser caches old
   scripts.
2. Save settings: the notice must require a restart. Save a workflow and
   request reload: the request and completion must be distinguishable.
3. Start an approved flow containing a subworkflow and request reload while it
   runs: verify completion of the running flow before the update is applied.
4. Check Freebie, Founders and Lootbug flows on the specified emulator. Failure
   cases are simulated automatically; verify actual rewards separately.

These manual game and device checks were not triggered by automatically
starting the bot as part of this change.
