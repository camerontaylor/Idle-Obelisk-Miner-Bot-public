### One Follow stars switch with three rules, and activities in the owner's order (beefy-insect)

- Request (owner 2027-01-01): "Park on star buffs" and "Follow star floors" become one switch, "Follow stars",
  with the rules Super star buff, Star spawn rate buff and Always; any match is enough, the switch has to be on.
  Activities are only what the bot takes up as its current main task, and can be dragged into an order that is
  their priority. What acts beside them (sell, prestige, buying) is apart from plain settings.
- Store version 10: `activities.star_park` is the switch, `activities.star_park.super_star`,
  `activities.star_park.spawn_rate` and `activities.star_follow` the rules, `activities.order` the order (per
  strategy). Older stores are translated on the read; only "follow on, park off" reads differently, as Always alone.
- Claims: `activities.ranked(order)` replaces the fixed sequence. `floors.target_yield()` asks the claim table
  (`activities.outranking`) instead of repeating its rules; `star_floor_ready` is gone with it. Deep Delve waits
  only for what ranks above it.
- The two buff icons have a time each (`state.star_buffs_seen`), so a park starts, moves and ends with a buff
  the strategy goes for. The prestige hold, the log and the metric still follow either one.
- Run page: the groups Activities, Routines and Settings. The drag of the Targets page is now `useDragOrder` in
  `dashboard-ui.js`, used by both.
- **Behaviour that changed.**
  - With Always on, a star floor now beats an armed target between buffs (before, the target won). This applies to
    every strategy with Always on: Deep run and Platinize as shipped; Pets and Happy-Bot only when they do not
    prestige. The live Deep run has Always off, so nothing changes there. Drag Build targets above Follow stars
    for targets first, which then also beat a star buff.
  - After "Climb first", a buff is enough without Always (before, the buff park stopped at the climb floor).
  - A strategy with "Keep moving during a buff" and "Climb first, then stars" both off now opens the floor panel to
    find a star floor when a buff starts. Before, it never looked, so its park had nowhere to go (the shipped
    Prestige runs strategy).
  - Contract farming no longer waits for a star buff that no rule can use: Always alone, while "Climb first"
    keeps it from applying.
  - With the switch off, no strategy opens the floor panel to look for stars.
- Cold start: the order and the rules come from the store on every check and the buff times start empty, as before.
  The saved target hold is restored first and the first claim uses the saved order.
- **Going back** to a build before this one: it does not know store version 10 and would read the store as an
  unversioned one. Keep a copy of `config/user_settings.json` from before the first start and restore it.
- Verified: `tests/test_activity_order.py` compares the old rank with the new one over every set of switches and
  the belief grid (they differ only in the first two points above and the fourth) and tries all 24 orders; the golden floor-mode
  parity is unchanged; the related Python files and all JavaScript tests pass. In the preview (headless Chrome)
  a touch drag, a mouse drag and the arrow keys each saved the new order, and a target still moves by its
  number; no overflow at 360, 390, 1100 and 1440 px.
- Live data, read only: the old and the new code give the same claim on all 1,625 decisions of two finished
  `temp/decisions.jsonl` files (Deep run, Always off). A copy of the live store went from version 9 to 10 with the
  active strategy unchanged; only Prestige runs is written differently (follow on, park off became Always alone).
- Not verified: the live bot, a real phone (Safari), and telling the two buffs apart in the game beyond the saved
  frames in `tests/data/hud`.
