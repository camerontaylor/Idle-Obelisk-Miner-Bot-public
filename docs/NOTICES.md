# Notices

The **notices** workflow saves a game notice before sending one dismiss tap.
Its inbox sits under **More**, remains available while the workflow Auto switch
is off, and survives browser reloads and bot restarts. No OCR. The workflow is
off by default. All operational defaults live in `config/notice_defaults.py`
and appear under Settings > Notices; save settings and restart to apply them.
The inbox toolbar shows the last scan age and status, and the inbox count is
also the **More** tab badge. The count shares the inbox refresh and updates
immediately on local acknowledgement. A failed capture, busy lock or failed
detection does not advance the last-scan timestamp. Scan timestamps reset on
restart.

## Detection and scheduling

The `notice_visible` watcher in `features/watch_list.py` checks the shared frame
every 30 seconds (`needs_mine=False`). A visible notice hits the watcher and
queues the `notices` workflow through its `{"watcher": "notice_visible"}`
trigger (default cooldown 15 seconds; busy/game-absent retries use the workflow
engine). There is no separate timer, worker thread or startup switch. The
workflow's **Auto** switch controls its trigger. The old timing and startup
keys are retired.

The `dismiss_notices` step calls `features.notices.dismiss`. It captures fresh
workflow frames in `WORKFLOWS_OWN_SCREEN_SLOT` (`wf_scr`) and never falls back
to a stale frame. On the first visible notice it calls
`workflows.take_lock()` before saving the archive attempt, so an attempt cannot
be persisted without the action lock; the engine keeps the lock through the
step. Every successful tap requires a fresh follow-up capture after
`NOTICES_POST_CLICK_DELAY_S`. The run stops after at most
`NOTICES_MAX_PER_CYCLE` taps (default 10), including a fresh check after the
last tap; if notices remain, the step queues one follow-up run (expires after
60 seconds) keeping the run origin: a watcher follow-up stops when Auto is off
and a manual run stays manual. It does not hold the lock or spin. An unchanged
image stops without another tap. Turning the workflow Auto off cancels at
execution boundaries; an in-flight ADB call is not interrupted.

Two masked frame variants were derived from supplied 900 x 1600 screenshots:

| Variant | Original crop (x1, y1, x2, y2) |
| --- | --- |
| Level notification | `(0, 772, 372, 895)` |
| Decorated shard notification | `(0, 750, 390, 918)` |

The configurable search ROI defaults to `(0, 740, 390, 925)` to contain both.
The archived crop follows the matched variant, including its icon. Each
`images/Notices/*_frame.png` has a corresponding `*_frame_mask.png`. Zero mask
pixels exclude text, artwork and moving surroundings. Each nonzero label marks
an independent fixed border/background strip. Color squared-error matching
searches within the ROI; every strip must meet the threshold (default 0.96).
Score is `1 - worst_strip_RMSE / 255`, not a probability. Arbitrary resolutions
and unknown frame styles are not automatically supported. The template glob
and threshold are editable.
Reference PNGs retain only pixels selected by their masks; all ignored pixels
are black. This removes player-specific notice text and artwork from source
assets without changing recognition. Sanitize new reference PNGs the same way
before committing them. The separate masks and reference PNGs are both required.
Create additional pairs with `tools/create_notice_template.py`; see the
[template creation guide](../tools/CREATE_NOTICE_TEMPLATE.md) for interactive
selection, known-frame presets, sanitization and validation examples.

**Test detection** uses active settings and the frame loop's newest frame when
it is younger than `NOTICES_SCREEN_REUSE_AGE_S` (default 5 s). It never captures
and never clicks, archives or starts the bot; while no fresh frame is
available it reports that the test screenshot is unavailable (HTTP 503).

## Persistence and acknowledgement

`core/notice_archive.py` stores UUID-named color PNGs in `temp/notices/`. Capture
time and variant are embedded in PNG metadata. PNG publication and the pending
record use atomic replacement; archive instances share an in-process lock.
This directory is excluded from Git. External cleanup of `temp/` also deletes
unread notices: exclude `temp/notices/` from such cleanup.

A durable `pending.json` records the current text-panel identity and whether a
tap was attempted. Moving game surroundings are excluded from identity. The
attempt is persisted before ADB input. An unchanged panel is not rearchived or
tapped again, even after restart or ambiguous ADB failure. Different content or
confirmed absence replaces/clears the identity. Two consecutive pixel-identical
notices cannot be distinguished from failed dismissal and are left for manual
dismissal. Tap counters represent ADB input, not verified dismissal.

Images are ordered oldest first, loaded lazily and shown in batches of 30.
Hover or keyboard focus reveals **Tap to delete**; touch devices show it
persistently. **Enlarge** opens a preview. Acknowledgement deletes only the
chosen PNG, then animates its removal. Failed deletion preserves the card and
reports an error. Visible browsers synchronize within five seconds.
Listing caches verified PNG metadata per archive instance. Refreshes stat the
files but reread/verify only new or changed files, including changed corrupt
files. Deleted files are removed from the cache; unreadable-file counts and
entries are returned as one locked snapshot. External additions/replacements
remain visible without a process restart. Polling frequency is unchanged.
Reduced-motion preferences disable animations. Acknowledgement and detection
testing never send game input.

The storage limit (default 100 MiB) stops saves and taps instead of deleting
unread images. Saving must succeed before a tap. Corrupt PNGs are preserved and
reported without hiding healthy entries. Corrupt pending records block input
with a visible error. Crashing between PNG and pending-record publication can
leave an extra preserved entry, but cannot cause a tap before storage succeeds.

## Integration and verification

Action and watcher check: `features/notices.py` (`check(frame)` and `dismiss`);
workflow step `dismiss_notices` in `features/workflows.py`; trigger `notices`
in `config/config_workflows.py`; watcher `notice_visible` in
`features/watch_list.py`; helpers: `core/notice_detection.py` and
`core/notice_archive.py`. The `web/notices_api.py` blueprint uses the existing
Flask LAN/origin policy. Validated IDs prevent arbitrary client file paths.
UI: `web/static/js/dashboard-notices.js`, dashboard template, stylesheet and
settings editor. Regression coverage: `tests/test_notices.py` and
`tests/test_dashboard_notices.cjs`, using simulated game access only.

Before real-game acceptance, confirm the target device, 900 x 1600 resolution,
English game language and both frame variants. Verify one notice per tap,
animation settling time and empty scenes without false positives. Supplied
images and simulated tests do not establish reliability across all game scenes.
