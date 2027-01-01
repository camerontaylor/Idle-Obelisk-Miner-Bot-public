### Event collect skips "The Event Is Over!" (rooster)

- 2027-01-01, the Christmas event at the month rollover: the Fight page shows the dialog "The Event
  Is Over! Claim any rewards you've earned before it resets with the new month." Its panel spans
  x 170-730, y 722-912 and covers exactly the six slots at (250/650, 747/827/907), so
  `occupied_slots()` read them as ore on every visit while the Fight tab and the field outline still
  passed `on_fight_page()`. From 10:00:08 to 11:01 the hourly watcher counted 210 dud-round warnings:
  each visit clicked the panel 36 times in 6 rounds, cleared nothing and cost 3.1 s of a 100 s
  interval. Nothing was lost and the clicks were fine; the ores were gone.
- Change: `features/event_collect.py` gains `event_over(gray)`, a template match on the dialog title
  (`images/workflows/event/event_over_tpl.png`, ROI (150, 650, 750, 900)). `collect()` checks it
  before `on_fight_page()` and returns `(True, 0)` without a tap, so the workflow's one retry on a
  missed page is not queued either. One log line per 10 minutes (`EVENT_OVER_LOG_EVERY_S`):
  "[EVENT] the event is over (\"The Event Is Over!\" dialog on the page) -> nothing collected; the
  ores are gone until the next event".
- Verified: unit tests `tests.test_autoplay` (four new cases: the dialog is recognised and the other
  event frames are not, the six slots read as ore without the guard, `collect()` taps nothing and
  logs once, the line is rate-limited) and the live frame
  `tests/data/event/event_over.png` (saved by the bot at 11:01:28). The template scores 1.00 on all
  35 frames from 10:02:03 on and 0.35 on the 10:00:08 one (still drawing); at most 0.29 over every
  other event fixture. Not yet seen live: the next visit after the deploy.
