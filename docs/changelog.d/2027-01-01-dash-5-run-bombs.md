### Run, stars and Bombs in Preact (feat/dash-5-run-bombs, PR 5 of DASHBOARD_REDESIGN.md)

- Problem: the switches were spread over seven cards on Home, most of them shown twice. The star
  priority was a list of keys, and a combo row was edited in place among the other rows.
- Run: the strategy, then one row per activity. Its switch and opening its settings are separate buttons.
  `strategies.LAYOUT` lists rows with their settings instead of sections. Live settings have plain names
  ("Climb to floor" is `STAR_CHASE_FROM_FLOOR`, "Bombs to spare" is `stocks.excess`); keys and values are unchanged.
- Star priority: names and icons from the registry (`TAG_DETAILS`), several tags picked in one sheet and
  saved once, and a hint when an order makes what follows it nearly useless.
- Bombs: four rows to read, each with a sheet, a draft and one Save. The defaults for all rows and the saved
  combos have a sheet each. The API and the decisions of the bot are unchanged.
- Behaviour that changed: nothing can be edited while a save is on its way (before, a newer edit was kept);
  a typed number of clicks above the limit is refused on Save instead of being cut to 12; the bomb past the last vein
  floor is saved with the other defaults, not on the tap; closing a sheet with Cancel drops its draft.
- New: a row changed elsewhere while it is being edited says so, and an answer asked for before a change
  can no longer show the old rows.
- Now uses the same stores: its strategy select and the row in use are the parts of these pages, and a tap on the row
  opens its sheet there. `nowStore` keeps only the bot's state and the XP.
- An open sheet covers the Pause button on a phone: a tap beside the sheet closes it first (the draft of a bomb row is kept).
- Replaced `dashboard-strategy.js`, `dashboard-run.js` and `dashboard-combos.js`.
- Verified: named Python tests, all JavaScript tests, and real touch events in the preview at 390 px (switching and
  opening, steppers, tags, the Prestige question, typing during a poll, a failed and a repeated Save, Undo,
  Escape, Cancel, the strategy, a bomb row and a target on Now, Pause around an open draft); no overflow at 360, 390, 1100 and 1440 px.
- Not verified: a real phone (Safari) and the live bot.
