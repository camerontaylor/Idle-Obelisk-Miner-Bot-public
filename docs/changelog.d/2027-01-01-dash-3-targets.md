### Targets in Preact (feat/dash-3-targets, PR 3 of DASHBOARD_REDESIGN.md)

- Problem: the Targets view had 244 controls, drew its markup as text and needed a guard for every way a
  redraw could disturb a tap or a typed value.
- Change: `dashboard-targets.js` became `dashboard-targets-store.js` (rules, no markup) and
  `dashboard-targets-view.js` (Preact components). A row is one tap target with game icons; it opens a sheet
  with a draft and one Save. Off and Done fold into a line each. Add is a sheet with search. The switch
  of a target moved from its row into the sheet.
- Kept: changes go out in order, a goal in the draft is sent before "Mark as done", nothing moves under a
  finger. New: a poll asked before a change can no longer show the old list, an order that was refused goes back
  at once, and a target removed by someone else says so in its open sheet.
- Typed numbers are read from text fields: a number field reports "2." as empty, which would have
  reset the value to its default.
- Status texts: "held for World 3 Monument (...)" instead of the id, and "bought its levels for this turn"
  instead of "done (id)" for a target that takes turns. Both are display and log only.
- Vendored `htm/preact/standalone.umd.js` from htm 3.1.1 with the licences of htm and Preact; a test checks the hash.
- Verified: named Python tests, all JavaScript tests, and real touch, mouse and key events in the preview (drag,
  arrow keys, typing during two polls, a failed and a repeated Save, Escape, a tap on the padding and beside
  the sheet, removal by another client, Mark as done, switching off, adding).
- Not verified: a real phone (Safari) and the live bot.
