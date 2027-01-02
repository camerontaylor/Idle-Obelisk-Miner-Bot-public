### An idle with the game in the launcher: an Android home swipe, not the bot (docs, runtime)

**Problem.** The bot sat idle 17:24-17:58 on 2027-01-02 with pid 65689 alive and
0 tracebacks, and the owner's incident bundles (`auto_overlay_stall`,
`auto_wf_freebies_step1_claim_freebies`) came in. `[RUNNING] state change: True
-> False (score=0.366)` at 17:24:29, `[OVERLAY] game not running for 60s;
screen: foreign_window, focus com.google.android.apps.nexuslauncher` 17:25:34,
one Back key, `stalled: game not running for 5 min ... not touching it`
17:29:40, back at `False -> True` 17:58:24 and `game visible again after 33.9
min` 17:58:25.

**Cause (logcat on `emulator-5554`).** 17:23:45.209 `ShellRecents
startRecentsTransition`, 17:23:45.218 `Channel [Gesture Monitor] swipe-up
(server) is stealing touch from com.checkbox.minershminer/.RunnerActivity`,
`RecentsController.finishInner toHome=true`: an Android home swipe, a touch
starting in the bottom gesture strip. Not the bot: its only inputs were the
transmute pulse taps, gRPC swipes of zero length at (655-661, 1410-1416)
(`inputs.jsonl` of the 17:23 bundle), the last at 17:23:44.557, 186 px above
the bottom edge, and nothing at 17:23:43-45 besides it. The return at
17:58:22.918 was `START u0 {MAIN/LAUNCHER ... RunnerActivity
bnds=[43,48][182,252]} ... from uid 10161`: a tap on the home screen's Obelisk
Miner shortcut, i.e. a human at the emulator window (a two-finger trackpad
scroll over that window reads as a bottom swipe too). The bot resumed by itself
when the game was in front again; no bot action brought it back.

**Change.** Documentation only: `docs/AUTOPLAY.md` "When the game goes to the
launcher" (signs, how to tell a human swipe from automation by the logcat
`from uid`, and that the bot has no relaunch path: `emulator_restart.py` is
BlueStacks/Windows only, off by default). Nothing in the bot changed.

**Verified.** The logcat lines, the bot.log lines quoted above and the bundle's
`inputs.jsonl` were read directly; no bot change to test.

**Unverified / open.** An `am start -n com.checkbox.minershminer/.RunnerActivity`
relaunch after N minutes of "not running" is proposed, not built (offered to
the watcher; needs settings, UI, tests).
