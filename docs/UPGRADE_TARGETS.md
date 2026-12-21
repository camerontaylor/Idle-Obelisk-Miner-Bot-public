# Upgrade Targets: Farm and Buy a Run Upgrade to a Level

Design (owner request 2026-12-16) and build (`feat/upgrade-targets`, built
2026-12-16). First use: buy **Triple Contract Chance to level 15** (owner
decision 2026-12-16: the target is 15, not 20) once the run reaches floor 72,
before any contract has been bought: about 1.8e10 Rafflenium Bars and 5.13e12
gold from 0, ~9 h on floor 65 at ~2e9 bars/h. Later uses: other key run
upgrades, for example the World 2 Pickaxe Damage and Bomb Damage rows.
Second target (owner 2026-12-17): **Rainbow Vein Chance to level 15**, farmed
on floor 70 (section 5).

## 1. Cost of Triple Contract Chance 0 -> 20

### Inputs

| Fact | Value | Source |
| --- | --- | --- |
| Row | "Triple Contract Ch.", +0.5 % per level, max 20, unlocks at player level 175, costs Rafflenium Bar + gold | wiki [Upgrades](https://shminer.miraheze.org/wiki/Upgrades) (read 2026-12-16, v2.2.61) |
| Cost formula | levels 1-10: base x N; level 11 on: base x 1.3^(N-10) x N | same page, "Upgrade Cost" |
| Level 13 price, read in game | 2.27e9 Rafflenium Bars + 685e9 gold | Upgrades page, 2026-12-12 ~04:53 (shared memory note "Triple Contract Chance costs") |
| Bar cost multiplier, no contracts | `bar_upgrade_cost_reduction` 0.85 | stats export 2026-12-08 (contracts all 0) |
| Bar cost multiplier, Upgrade Bar Cost contract level 1 | 0.8075 = 0.85 x 0.95 | stats export 2026-12-10 (contract row 7 at 1) |

The 2026-12-12 price was read in the deep run, which bought Upgrade Bar Cost
at its unlock (one level), so it carries the 0.8075 multiplier. Without
contracts the bar costs are 0.85 / 0.8075 = 1.053x higher. Contracts do not
change gold prices (the World 1 row "Upgrade Gold Prices" does, and it is
bought out long before level 175, so it is in both cases).

Derived bases: bars 8.37e7 (no contracts), gold 2.40e10.

### Per level (no contracts)

| Level | Rafflenium Bars | Gold | Bars so far | Gold so far |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 8.37e7 | 2.40e10 | 8.37e7 | 2.40e10 |
| 2 | 1.67e8 | 4.80e10 | 2.51e8 | 7.20e10 |
| 3 | 2.51e8 | 7.20e10 | 5.02e8 | 1.44e11 |
| 4 | 3.35e8 | 9.59e10 | 8.37e8 | 2.40e11 |
| 5 | 4.18e8 | 1.20e11 | 1.25e9 | 3.60e11 |
| 6 | 5.02e8 | 1.44e11 | 1.76e9 | 5.04e11 |
| 7 | 5.86e8 | 1.68e11 | 2.34e9 | 6.72e11 |
| 8 | 6.69e8 | 1.92e11 | 3.01e9 | 8.63e11 |
| 9 | 7.53e8 | 2.16e11 | 3.76e9 | 1.08e12 |
| 10 | 8.37e8 | 2.40e11 | 4.60e9 | 1.32e12 |
| 11 | 1.20e9 | 3.43e11 | 5.80e9 | 1.66e12 |
| 12 | 1.70e9 | 4.86e11 | 7.49e9 | 2.15e12 |
| 13 | 2.39e9 | 6.85e11 | 9.88e9 | 2.83e12 |
| 14 | 3.35e9 | 9.59e11 | 1.32e10 | 3.79e12 |
| 15 | 4.66e9 | 1.34e12 | 1.79e10 | 5.13e12 |
| 16 | 6.46e9 | 1.85e12 | 2.43e10 | 6.98e12 |
| 17 | 8.92e9 | 2.56e12 | 3.33e10 | 9.54e12 |
| 18 | 1.23e10 | 3.52e12 | 4.56e10 | 1.31e13 |
| 19 | 1.69e10 | 4.83e12 | 6.24e10 | 1.79e13 |
| 20 | 2.31e10 | 6.61e12 | 8.55e10 | 2.45e13 |

**Total 0 -> 20: about 8.6e10 Rafflenium Bars and 2.45e13 gold.** Levels
1-12 are under 9 % of it; the last three levels are 61 % (5.2e10 bars,
1.5e13 gold).

**Owner target 2026-12-16: level 15.** From the table, 0 -> 15 is 1.79e10
Rafflenium Bars and 5.13e12 gold (~1.8e10 bars, ~9 h on floor 65); levels
16-20 are not bought. `level` accepts any value 1..cap; the step "Triple
Contract Chance 15" in `config/config_workflows.py` uses 15 (enabled
2026-12-16 after the calibration in section 4).

**Buy control confirmed in game 2026-12-16 11:20:50:** the tap at (760, row
top + 48) bought level 16 (recheck read 16/17). Right after a buy the row is
briefly not found, so the confirm polls the whole wait window.

**Owner target raised to 17 (2026-12-16 ~10:30)** after level 15 was reached
at 10:20:50: levels 16 and 17 cost about 8.2e9 and 1.13e10 Rafflenium (table x
1.27), ~1.95e10 together, ~10 h on floor 65. Step "Triple Contract Chance 17".

**Measured in the 2026-12-16 run (level 177, row at 2/20):** level 3 cost
318e6 Rafflenium Bars and 72.0e9 gold. The gold matches the table exactly
(7.20e10); the bars are 1.27x the table (2.51e8). The formula holds, but this
run's bar multiplier is higher than the 0.85 derived from the stats exports
(cause unknown). Scaled: 0 -> 15 is about **2.3e10 bars (~11 h on floor
65)**, 0 -> 20 about 1.1e11. Treat the table's bar column as a lower bound.

Time: the floor 65 hold gained ~2e9 Rafflenium Bars per hour (2026-12-12,
Transmuter hold `long`), so ~9 h of farming for level 15 (~43 h for all 20).
Gold was not measured on floor 65. Owner 2026-12-16: gold is **not** a
constraint; the spending guard in section 3 exists to protect the target's
bars from Buy All spending Rafflenium on other rows, not to stop gold running
out.

### Contract Upgrade Bar Cost first

Contract row 7, Upgrade Bar Cost (-5 % per level, 5 levels, 220 contract
points for all five, about 18 contracts) cuts every bar cost above. At 5/5 the
bars drop to about 6.4e10 (if the levels add to -25 %) or 6.6e10 (if they
multiply), saving ~2e10 bars, ~10 h on floor 65. Only level 1 has been
observed (0.95), so the stacking is unverified. Recommendation: buy
Upgrade Bar Cost 5/5 before the Triple Contract farm starts, unless the
"no contracts" order is itself the goal.

## 2. What exists

- `target_upgrade` (`features/targets.py`, [AUTOPLAY.md](AUTOPLAY.md)):
  one row of the Workshop or Construct (permanent upgrades). Waits for
  Plenty + Transmuter charges, arms (holds prestige), climbs to the best
  floor for its unmet bars (`ore_map.best_floor`), holds it with the
  Transmuter on auto-fire, switches Craft + Buy to pickaxe-only, opens the
  page every `check_every_s`, taps a lit Buy, counts purchases in
  `temp/targets.json`. The activity is `target_farm` in the strategy. Since
  2026-12-16 it also accepts `page: "upgrades"` (section 3).
  Since 2026-12-21 also `page: "stargazing_upgrades"` (main menu ->
  Stargazing -> Upgrades tab; a row by its title template, the red cost box
  is the button, the level box shows a purchase; first step "Super Star 10x
  Chance 10", owner).
- `features/upgrade_rows.py`: reads the Upgrades page (This Prestige).
  Finds rows by their red frame, names each by its icon + bar icon against a
  library, reads the "n/cap" level box and both cost lines ("have/need" for
  the bar and for gold). Used today for the Dwarf quest data
  (`read_upgrade_rows`). Since 2026-12-16 it also has `Library.get(name)`
  and `named_row_top(img, crop, below=None)` for the target scan.
- `features/upgrades_nav.py` (2026-12-16): the shared Upgrades list
  navigation (`same_list_view`, `to_top`), extracted from
  `workflows._upgrades_to_top` without changing `read_upgrade_rows`.
- `DEEP_HOLD_FLOOR` (the 2026-12-11 manual floor 65 hold for this same
  upgrade): a plain floor hold; the owner bought the levels.

## 3. Built: `target_upgrade` page `upgrades`

One more page kind for the existing step, not a new mechanism. The farming
half (arm, hold prestige, farm floor from `ore_map`, Transmuter, pickaxe-only
Craft + Buy, star-buff yield, restart restore) is reused unchanged; the page
half is new because a run upgrade differs from a Workshop row in four ways:
it has levels, it resets on prestige, its costs read as numbers, and gold is
one of them.

### Step fields

```json
{"type": "target_upgrade", "name": "Triple Contract Chance 15",
 "page": "upgrades", "row": "w2_triple_contract",
 "level": 15, "costs": "Rafflenium", "arm_floor": 72,
 "min_charges": 1700, "check_every_s": 300}
```

| Field | Meaning |
| --- | --- |
| `row` | The `upgrade_rows` library name (icon + bar icon crop under `images/workflows/menu/this_prestige/upgrades/rows/`). `w2_triple_contract`, `w2_fuel_save_chance`, `w2_rainbow_vein_chance`, `w2_rainbow_floor_multi` (2026-12-18, live 4/40, Pinnaclite) and `w3_pickaxe_damage` (2026-12-20, World 3 row 1, green frame, Omeletite) are committed. `all_upgrade_pickaxe` is the All Worlds Upgrade Pickaxe row: it has no icon crop, is found under its "All Worlds Upgrade" heading, and has one bar cost and no gold (`upgrade_rows.pickaxe_row_top` / `pickaxe_cost_at`). Its bar changes every few levels through all resources (owner 2026-12-21): the bot reads it off the cost icon (`upgrade_rows.pickaxe_cost_bar`, wiki bar sprites in `.../upgrades/bars/`) and farms that bar (`targets.step_costs`); the step's `costs` only stands until the first read. For any other row the first scan with it unlocked learns its crop in `temp/upgrade_rows/`, and it is committed under that name. |
| `level` | Wanted level, any 1..cap (owner target 15). Done when the row's level box reads >= `level`, or the row is hidden after it was read at `level - 1` or above **and `level` reaches the row's known cap** (the highest cap read this run or `upgrade_rows.KNOWN_CAPS`; the game hides maxed rows). An unknown cap or a wanted level below the cap never completes from a missing row. Replaces `purchases`. |
| `costs` | The bar behind the bar cost (ore_map name). Gold needs no name. |
| `arm_floor` | Arm only once the run's deepest floor is >= this (owner: "once reaching 72"). Optional (validated 1..999); without it the row being unlocked is enough. |
| `farm_floor` | Farm this floor instead of `ore_map.best_floor` for the bar cost. Optional (validated 1..999, rejected outside page `upgrades`). Set on Rainbow Vein Chance 10: floor 70 for Cyrogem, because `ore_map`'s best Cyrogem floor 71 drops Pinnaclite (game speed -25 %). |

### Behaviour

1. **Per run.** Run upgrades reset on prestige, so progress is the level read
   from the page, never a stored count. Run-upgrade levels are saved in
   `temp/targets.json` under the separate `_upgrade_levels` map (not the
   legacy `_level:<name>` keys, which Workshop/Construct targets still use)
   for the restart restore and done check; `reset_after_prestige()` clears
   the in-memory levels and `_upgrade_levels`.
   A prestige ends the target for that run; the next run starts it again
   from 0 when it reaches `arm_floor`. (A Workshop target's stored count
   would be wrong here.)
2. **Arming**: row unlocked (player level >= 175 for this one), deepest floor
   >= `arm_floor`, and the `min_charges` bank. The cached Plenty/Transmuter
   counts are cleared before the arming read so an old count is never summed
   with the fresh one (the legacy Workshop/Construct arming read does the
   same). A read-only page check (`allow_buy=False`) confirms the row is
   present/unlocked before arming. If the row's library crop is missing, the
   target logs once, backs off `MISSING_ROW_BACKOFF_S` and never arms. Armed
   holds prestige as today.
3. **Page check** every `check_every_s`: open Upgrades (closing it again if
   the list-ready check fails), swipe to the top with the list top
   confirmed, scroll to the World 2 heading, and scan to the end of the list
   before concluding a row is absent; a scan without a frame, an unconfirmed
   top, a missing heading or an early end is `scan incomplete`, never
   `row not found` and never a hidden-maxed completion. Cancellation is
   checked between frames, swipes and before the Buy tap. Find the row by
   `row`; read its level and both cost lines.
   - bar short: farm the bar (farm floor from `ore_map`, 65 for Rafflenium;
     `farm_floor` overrides it, 70 for Rainbow Vein Chance's Cyrogem).
   - bar met, gold short: stay on the farm floor (ore income keeps coming);
     log `gold short have/need`.
   - both met: tap the row's own buy button once (never Buy All), re-read the
     level on a fresh frame, count it only if the level rose, then recheck
     after `RECHECK_AFTER_BUY_S`, because the next levels are often already
     affordable (levels 1-12 cost less than one level 17).
   - level unread or bar cost unread, incomplete scan: do not arm; back off
     `check_every_s`. When already armed, release the hold and back off (an
     incomplete scan never triggers the hidden-maxed done rule).
4. **Progress**: `[TARGET] Triple Contract Chance 15: 13/15, Rafflenium
   9.9e9/2.39e9 ok, gold 1.2e12/6.85e11 ok -> bought 14`, plus the row crop
   in `temp/targets/`. Because the costs are numbers, the log can give an ETA
   from the bar rate between checks.
5. **Spending guard**: while armed, Craft + Buy stays pickaxe-only (existing
   `target_farming` condition; `Beliefs.target_pickaxe_only` in the buy
   policy). Otherwise Buy All spends the target's Rafflenium on other rows
   (gold too, but gold is not a constraint, owner 2026-12-16). This pauses
   the Buy All cadence the Dwarf quest data relies on for the target's
   duration.
6. **Done**: release the hold, apply `on_done` (for example turn
   `DEEP_HOLD_FLOOR` off or switch the strategy), and the strategy carries on.
   A hidden row completes the target only when the wanted level reaches the
   row's known cap (`_row_cap` takes the max of the cap read now, the highest
   read this run and `upgrade_rows.KNOWN_CAPS`), after the row was read at
   `level - 1` or above; an unknown cap never completes.

### Implementation (2026-12-16)

- `features/targets.py`: `UPGRADES_PAGE`, `UPGRADES_BUY_OFFSET = (760, 48)`
  (see section 4: unverified), `upgrades_progress_line`,
  `check_upgrades_page`, `upgrades_tick`, `armed_pickaxe_only()`, level
  persistence and clearing (`_upgrade_levels`), missing-library backoff,
  complete-scan and cancellation checks, unread/incomplete backoff and hold
  release. The buy is counted only when a fresh frame shows the level rose
  (or the row is gone after `level - 1` at the known cap), then the next
  check is `RECHECK_AFTER_BUY_S` (30 s) later. The row's own Buy is tapped
  once; Buy All is never used. `page` lookup searches every loaded workflow
  (canonical and user workflows) via `config_workflows.WORKFLOWS`, and the
  page is saved with the armed identity (`_armed_page`) so a user-workflow
  target keeps its pickaxe-only hold after a restart.
- `features/workflows.py`: `_target_cfg` reads `row`/`level`/`arm_floor`/`farm_floor`
  (`targets.target_farm_floor` validates the override at use time);
  `_target_skip` and `_step_target_upgrade` use level progress for upgrades
  steps; `target_farming` and `target_farming_w2` stay true for an armed
  upgrades target.
- `features/policy/buy.py`: `Beliefs.target_pickaxe_only` returns pickaxe
  only for an armed upgrades target on every floor; legacy and table paths
  share it.
- `config/validation.py` and `web/static/js/dashboard-workflow-editor-core.js`:
  `upgrades` page choice, `row` and `level` (1..1000), `arm_floor` (1..999),
  `farm_floor` (1..999, page `upgrades` only);
  row and non-empty level are required for page `upgrades`, and `farm:
  false` is rejected (a run upgrade cannot be buy-only). The editor `level`
  hint explains the hidden-row cap rule.
- `config/config_workflows.py`: steps "Triple Contract Chance 17" (`row`
  `w2_triple_contract`, `level` 17, `costs` Rafflenium, `arm_floor` 72,
  `min_charges` 1700, `check_every_s` 300; enabled 2026-12-16 after the icon
  crop and Buy control calibration, section 4), "Fuel Save Chance 13" (owner
  2026-12-16, Infernite, `arm_floor` 72) and "Rainbow Vein Chance 10" (owner
  2026-12-17, Cyrogem, `farm_floor` 70; section 5).

### Reuse for other upgrades

Several steps run in order like the Workshop queue: a step waits while an
earlier one is unfinished. Example for damage:

```json
{"name": "Pickaxe Damage W2 40", "page": "upgrades", "row": "w2_pickaxe_damage",
 "level": 40, "costs": "<its bar>", "arm_floor": 72}
```

The bar of each row is read from the row's own cost icon when the library
learns it; `costs` must name it until an icon-to-bar map exists.

## 4. Unverified / open

- **Calibrated 2026-12-16 at player level 177** (frame
  `tests/data/metrics/upgrades_w2_triple_contract_2_20.png`, from the
  02:57 `read_upgrade_rows` scan; row top 252, Triple Contract Ch. 2/20,
  +1% > +1.50%, Rafflenium 176e6/318e6, gold 754e12/72.0e9):
  - icon crop `images/workflows/menu/this_prestige/upgrades/rows/w2_triple_contract.png`
    (icon + Rafflenium bar icon, `upgrade_rows.icon_crop` at top 252):
    1.0 on its own row in both scan frames that show it, <= 0.30 on every
    other row of the scan and <= 0.35 against every other W2 library crop;
  - the row's Buy button spans x ~687-820, y top+3..top+93 (centre ~ 754,
    top+48): `UPGRADES_BUY_OFFSET = (760, 48)` lies inside it, unchanged.
- **Still open: one live tap of the row's Buy.** The Rafflenium cost was
  not met at calibration (button dimmed), so no tap was made; whether one
  tap buys exactly one level is unverified. The target counts a buy only
  when a fresh frame shows the level rose, so a wrong guess shows as no
  rise in the `[TARGET]` log, not as a false count. Buy All had already
  bought levels 1-2 before the target armed.
- How Upgrade Bar Cost levels stack (sum or product).
- Gold income on floor 65: not a constraint (owner 2026-12-16); the gold-short
  branch stays as a harmless wait, and the guard protects bars from Buy All.
- "72" read as floor 72, the end of World 2. The row itself unlocks at player
  level 175.
- Behaviour is covered by simulated tests (`tests/test_upgrade_targets.py`)
  and the calibration frame test (`tests/test_upgrade_rows.py`); no game
  action of this feature has been checked live yet.

## 5. Rainbow Vein Chance 10 (owner 2026-12-17)

Owner request: "Add a new upgrade target, like the one that was for Triple
Contract Chance. The new one is for Rainbow Vein Chance, and it should mine on
floor 70 to collect the ore (because 71 has a speed penalty). Set target to 15
levels."

### Row and cost

| Fact | Value | Source |
| --- | --- | --- |
| Row | "Rainbow Vein Chance", +0.25 % per level, max 30, unlocks at player level 195, costs Cyrogem Bar + gold | wiki [Upgrades](https://shminer.miraheze.org/wiki/Upgrades) (read 2026-12-10, v2.2.61; notes 2026-12-10) |
| Live row at player level 196 | 4/30, Cyrogem Bars 495e6/1.56e9 (next level), gold 101e12/620e9 | live read-only Upgrades frame 2026-12-17 ~04:53 (`tests/data/metrics/upgrades_w2_rainbow_vein_chance_4_30.png`, row top 962) |
| Crop | `images/workflows/menu/this_prestige/upgrades/rows/w2_rainbow_vein_chance.png` (70x116, icon + Cyrogem bar icon) | `upgrade_rows.icon_crop` at row top 962 |
| Bar cost per level | level 4 costs 1.56e9 bars, so base x N implies base 390e6 bars (this run's multipliers); levels 1-10 sum = 55 x base = 2.15e10 bars, levels 11-15 add 6.88e10 bars -> **0 -> 15 about 9.0e10 Cyrogem Bars** (4 -> 15 about 8.6e10, level 15 alone 2.17e10) | wiki cost formula, fitted to the live level 4 price |
| Gold | base 155e9 (620e9 / 4); 0 -> 15 about **3.6e13 gold** (4 -> 15 about 3.4e13) | same formula; live 101e12 gold held covers most of it |

The bar total is about 4x the Triple Contract 0 -> 15 total (~2.3e10
Rafflenium); at that farm's ~2e9 bars/h it is ~40 h for 4 -> 15 (Cyrogem's
own rate on floor 70 is unverified). Gold is not a constraint.

### Farm floor 70 (`farm_floor`)

`ore_map.best_floor(["Cyrogem"])` is **floor 71** (80 % Cyrogem / 20 %
Pinnaclite), the ore pair shared with floor 72 (50/50). Pinnaclite's floor
modifier is **Game speed -25 %**, so the owner asked for **floor 70**
(50 % Blood-Onyx / 50 % Cyrogem, no speed penalty). The new optional step
field `farm_floor` overrides `ore_map.best_floor` in `upgrades_tick`
(`targets.target_farm_floor`); validation accepts it only on page
`upgrades` (1..999), and the dashboard editor has a "Farm Floor Override"
field.

### Step and calibration

`config/config_workflows.py`: `{"type": "target_upgrade", "name": "Rainbow
Vein Chance 10", "page": "upgrades", "row": "w2_rainbow_vein_chance",
"level": 10, "costs": "Cyrogem", "farm_floor": 70, "arm_floor": 72,
"min_charges": 1700, "check_every_s": 300}`, queued after "Fuel Save Chance
13".

- Calibrated 2026-12-17 at player level 196 on the live Upgrades frame (row
  top 962, 4/30, Cyrogem 495e6/1.56e9, gold 101e12/620e9): the crop scores
  1.0 on its own row, <= 0.39 on every other row of that frame and <= 0.57
  against every other W2 library crop (highest: `w2_golden_vein_chance`), and
  `named_row_top` finds it in no other test frame.
- `KNOWN_CAPS["w2_rainbow_vein_chance"] = 30` from the wiki (live 4/30).
- Tests: `tests/test_upgrade_rows.py`
  (`test_the_rainbow_vein_chance_row_is_named_with_its_cost`),
  `tests/test_upgrade_targets.py`
  (`test_rainbow_vein_chance_step_follows_fuel_save`,
  `test_farm_floor_override_beats_the_best_ore_floor`,
  `test_farm_floor_override_only_for_page_upgrades`), and
  `tests/test_dashboard_editors.cjs`.
- Not verified in game: the target arming and Buy tap on this row (same code
  path as Triple Contract Chance).
