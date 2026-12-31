### Balances off the mine once a second (feat/live-balances)

- Owner 2026-12-31: "Add a watcher that detects the resource update notifications from the top right
  of the screen and uses them to update the recorded resource totals. Applies to ores, bars, veins,
  stars and super stars. Can limit to 1 detection/update per second. [...] The 6 that fit clearly are
  plenty. Make gold, gems, xp and level update on the same timing, write only changes."
- The `resource_panel` watcher already read these rows, but only into `temp/resource_panel.csv`. It now
  also records the totals of the top six rows in `state.currency_panel`
  (`resource_panel.note_totals` -> `game_data.note_totals`), so the Resources tab, the targets, the
  World 2 sale and the star levels see them. `RESOURCE_PANEL_LOG` off stops the log only.
- One timestamp per value (`state.currency_panel_value_ts`), next to the one per tab: a live value is
  fresh by itself and does not make the rest of its tab look fresh. A scan of the tab, a purchase
  (`invalidate`, which also shuts out frames captured before it) and a prestige forget it. An equal total is not written, only confirmed.
- A total counts when the icon matches the library at a distance of 10 or less (live icons: 0.0 for
  their own crop, 22.7 or more for any other) and two reads in a row agree within a factor of 2
  (`core/two_reads.py`). In 141,773 logged reads 4 were wrong, each for one read and by more than
  100 times: something covered the leading digits.
- `resource_panel.ICON_SLUGS` maps the icons named by their looks to the resource. 12 icons the live
  bot had learned but could not name were added (Demonite, Lunarium, Twinklestone, Obsidian bar,
  VR-Demonite bar, Draco, Scorpio, second looks of the Runite bar and Meteorite). The owner then
  visited the last ones without an icon (Tin, Lapis, Crabrock, VR-ERROR), so 11 more were added, three
  of them second looks (Thunderstone, VR-Demonite and Quartz bars): every ore, bar, vein and star of
  `currency_panel.TAB_ROWS` has one now.
- `level` runs every second, and the new watcher `hud_balances` reads gold, gems and XP every second,
  with the same two-read rule. In memory only.
- Kept as they were: `run_tracker.note_level` gets one level every 5 s (three low readings in a row
  are a prestige, and at one a second a sprite over the digits for two seconds would be one), and the
  joined sample in `temp/metrics.csv` stays at once a minute (the XP rule and `tools/xp_rates.py` need
  that spacing, and every metric written costs an fsync on the frame loop's thread).
- Star levels: a live star total is a balance and can open the Stars page without a Currencies read
  first. It does not feed the income rate, which would read too high while that star is collected.
- Verified: unit tests; the new code on 26 live screenshots (read only, 30 s): 6 totals, gold, gems, XP
  and level read, median 17.5 ms per frame for the three watchers together.
- Not verified: the running bot with this change (not deployed). A resource unlocked later needs
  its icon labelled first; the watcher saves it when it sees it.
