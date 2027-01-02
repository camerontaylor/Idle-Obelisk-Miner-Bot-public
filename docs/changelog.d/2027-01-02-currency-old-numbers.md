### Currencies panel: old numbers read as new (fix/stale-currency-read)

- Problem: a target counted 5.45e6 Warfront veins right after a scan (19:45:52) while the
  mine showed 14.71e6.
- Cause, filmed over the emulator's gRPC frames in 7 openings: every tab first draws the
  numbers of the last time it was shown and redraws them 0.2 to 0.83 s later. The row boxes
  do not move, so `settled_frame` passed such a frame, and the old balance got a fresh timestamp.
- Change: `REDRAW_S` (1 s) between a tab showing and the frame that is read. A scan of all
  five tabs takes about 5 s longer (every 15 min), one of a single tab 1 s.
- Verified: `tests/test_currency_panel.py` (fails without the wait).
