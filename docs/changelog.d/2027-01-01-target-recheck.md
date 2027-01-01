### Build targets: move on when the farmed cost is covered, no "?" balances, W3 levels from the export (fix/target-recheck)

- Problem (owner 2027-01-01 16:49): Workshop W3 Hamburger Bonus stayed on floor 95 with 954e12 of
  36.1e12 Manhattite while Dynamite was short, and Dynamite showed "? / 48.1e12".
  - The floor: a target farms the last missing cost of the row (owner 2026-12-19), so Manhattite came
    before Dynamite. That order is unchanged. But the costs were only looked at every 300 s, and a
    farm on these floors covers one in under a minute.
  - The "?": balances are in memory only, and the bot restarted at 16:44. At 16:42 a toast ("+2 Item
    Chests") lay over the amounts, so none were stored; the look at 16:45 therefore went to the page,
    which decides by colour and never read the Currencies panel. The mine shows only what the floor
    drops, so Dynamite stayed unknown.
  - The level: one level was bought by hand between 16:42 and 16:45. The bot said 0 (now 1, really 2),
    because Hamburger Bonus and Turns Ores Gold (19, really 24) had no place in the stats export.
- Change:
  - `features/targets.py`: `_check_due` also looks at the next tick (60 s) once the balance of the
    farmed cost covers its amount; once per amount, so a misread one cannot open the page every tick.
    The same for a bar on the Upgrades page. `_read_missing_balances` reads the Currencies tabs of
    costs without a balance after a page visit. `check_page` reads amounts it could not read once
    more after 2 s, only while Buy is not lit.
  - `game/upgrade_catalog.py`: export places `workshop_array[20]` and `[22]`.
  - Ransomite and MVPD-1988: rows of the Currencies panel, dashboard icons and mine readout icons.
    Without them Plenty Bomb Multi could never know its MVPD-1988 balance.
- Verified: `tests.test_target_recheck` (new), the target, currency, resource and game data tests. The
  export places against an export of 16:50 and the row crops; the panel fixture is a live frame of
  16:52; the four mine icons are live crops that show the same art as the panel.
- Not verified: the early look in the live game. Balances of targets that are not armed still show
  "?" after a restart until the next `currency_panel` run (every 15 min).
