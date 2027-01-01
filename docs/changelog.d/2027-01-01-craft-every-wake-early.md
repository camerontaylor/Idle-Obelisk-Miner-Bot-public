### Craft and buy every 5 min, as a live setting; the pulse wakes as soon as the auto-fire slot is back (feat/craft-every-wake-early)

Owner 2027-01-01: "Slow down craft and buy. 5m. Make it an easy to change setting on UI.
Wake up early. No particular reason to delay once it is back available."

**Problem.** On floors 91 and 92 (16:50-17:53) the reactive pulse tagged 96 % of the sets while it
ran, but it ran only 75 % and 62 % of the time. `craft_and_buy`, every 60 s, took about 105 s of that
hour. 10 of 18 "auto-fire is off" stops coincided with a lootbug dialog and 3 with a galactic rainbow
(inferred: they cover the Stop button); the worker then slept its fixed 2 s.

**Change.**
- New live setting `CRAFT_EVERY_MIN` (default 5, was 60 s), on the Run page, card Settings:
  "Craft and buy every (minutes)". `config/workflow_timers.py` reads it at every scheduling. Lowered,
  it does not wait the old time out. It replaces `every_s` of `craft_and_buy`, also one saved in the
  workflow editor, which now names the setting instead of a number field.
- `transmute_hold._react_wait` ends a wait for the auto-fire slot on the first frame that shows
  the decision's bomb there (`_slot_back`, the same test as the gate).
- Back from a long menu visit: a decision older than 90 s is refused, and off the mine nothing
  refreshes it, so the pulse waited for the next `floor_manager` timer (up to 30 s; "no fresh decision", 13
  times in the four log files). The worker now queues that check as soon as a frame shows the mine
  (`_ask_decision`, at most every 10 s, and only with the workflow's Auto on). The 90 s limit stays.

**Verified.** Tests `test_triggers`, `test_pulse_react` and the settings and dashboard tests.
**Not verified.** The gain in pulse time; the cost of buying upgrades less often (contracts and
pickaxe levels come from these passes, the reason for 60 s on 2026-12-26).
