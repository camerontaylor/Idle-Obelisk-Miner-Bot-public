# Upgrade Targets: Farm and Buy a Run Upgrade to a Level

How to choose and change targets is in [BUILD_TARGETS.md](BUILD_TARGETS.md).
This page keeps the costs, the calibration and how the Upgrades page is read.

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
  page every 5 minutes, taps a lit Buy, counts purchases in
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

### Behaviour

1. **Per run.** Run upgrades reset on prestige, so progress is the level read
   from the page, never a stored count. Run-upgrade levels are saved in
   `temp/targets.json` under the separate `_upgrade_levels` map (not the
   legacy `_level:<name>` keys, which Workshop/Construct targets still use)
   for the restart restore and done check; `reset_after_prestige()` clears
   the in-memory levels and `_upgrade_levels`.
   A prestige ends the target for that run; the next run starts it again
   from 0 when it reaches `start_at_floor`. (A Workshop target's stored count
   would be wrong here.)
2. **Arming**: row unlocked (player level >= 175 for this one), deepest floor
   >= `start_at_floor`, and the `bombs_to_start` bank. The cached Plenty/Transmuter
   counts are cleared before the arming read so an old count is never summed
   with the fresh one (the legacy Workshop/Construct arming read does the
   same). A read-only page check (`allow_buy=False`) confirms the row is
   present/unlocked before arming. If the row's library crop is missing, the
   target logs once, backs off `MISSING_ROW_BACKOFF_S` and never arms. Armed
   holds prestige as today.
3. **Page check** every 5 minutes: open Upgrades (closing it again if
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
     5 minutes. When already armed, release the hold and back off (an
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
6. **Done**: release the hold, apply `when_done` (for example turn
   `DEEP_HOLD_FLOOR` off or switch the strategy), and the strategy carries on.
   A hidden row completes the target only when the wanted level reaches the
   row's known cap (`_row_cap` takes the max of the cap read now, the highest
   read this run and `upgrade_rows.KNOWN_CAPS`), after the row was read at
   `level - 1` or above; an unknown cap never completes.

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
(50 % Blood-Onyx / 50 % Cyrogem, no speed penalty). That is the catalog's
`farm_floor` for this upgrade.

### Calibration

- Calibrated 2026-12-17 at player level 196 on the live Upgrades frame (row
  top 962, 4/30, Cyrogem 495e6/1.56e9, gold 101e12/620e9): the crop scores
  1.0 on its own row, <= 0.39 on every other row of that frame and <= 0.57
  against every other W2 library crop (highest: `w2_golden_vein_chance`), and
  `named_row_top` finds it in no other test frame.
- `KNOWN_CAPS["w2_rainbow_vein_chance"] = 30` from the wiki (live 4/30).
- Tests: `tests/test_upgrade_rows.py`
  (`test_the_rainbow_vein_chance_row_is_named_with_its_cost`),
  `tests/test_upgrade_targets.py`
  (`test_farm_floor_override_beats_the_best_ore_floor`).
- Not verified in game: the target arming and Buy tap on this row (same code
  path as Triple Contract Chance).

## 6. Galactic Rainbow Chance (owner 2026-12-28)

| Fact | Value | Source |
| --- | --- | --- |
| Row | "Galactic Rainbow Ch.", +0.10 % per level, max 50, unlocks at player level 240, costs Guardium Bar + gold | wiki [Upgrades](https://shminer.miraheze.org/wiki/Upgrades) (read 2026-12-28); in game 19/50 at level 240 |
| Level 20 price | 7.382e12 Guardium, 661.7e15 gold (667.3e18 held) | agent job frame 2026-12-28 18:10 |
| Farm floor | 84 (50 % Guardium) | `ore_map.best_floor` |
| Guardium income | about 1.2e14 bars/h (54.1e12 at 17:20, 142.9e12 at 18:03) | the `roman_vein_spawn_rate` crops of 2026-12-28 |

With the wiki cost formula fitted to the level 20 price, from level 19:

| To level | Guardium Bars | Time on floor 84 |
| ---: | ---: | ---: |
| 25 | 1.1e14 | ~1 h |
| 30 | 5.7e14 | ~5 h |
| 35 | 2.6e15 | ~21 h |
| 40 | 1.1e16 | ~4 days |
| 50 | 2.0e17 | ~68 days |

The levels are lost on every prestige; 0 to 19 adds about 2e13 bars. The chance
only counts when a floor is already a Rainbow floor.

## 7. Pick & Bomb Damage (owner 2026-12-29)

| Fact | Value | Source |
| --- | --- | --- |
| Row | "Pick & Bomb Damage", 2.14x at level 19 and 2.20x at 20 (+0.06x per level), max 50, unlocks at player level 245, costs Cognite Bar + gold | in game 19/50 at level 245 |
| Level 20 price | 8.436e12 Cognite, 82.71e15 gold (589.8e18 held) | agent job frame 2026-12-29 12:39 |
| Farm floor | 85 (80 % Cognite) | `ore_map.best_floor` |

With the wiki cost formula fitted to the level 20 price, from level 20:

| To level | Cognite Bars |
| ---: | ---: |
| 25 | 1.2e14 |
| 28 | 3.4e14 |
| 30 | 6.4e14 |
| 35 | 2.9e15 |
| 40 | 1.3e16 |
| 50 | 2.2e17 |

The levels are lost on every prestige. Cognite income was not measured. World 3
statues 5, 7 and 9 also cost Cognite.

## 8. Base Game Speed (owner 2027-01-02)

| Fact | Value | Source |
| --- | --- | --- |
| Row | "Base Game Speed", +3.70 % at level 37 (+0.10 % per level), max 50, unlocks at player level 260, costs Equinine Bar + gold | wiki [Upgrades](https://shminer.miraheze.org/wiki/Upgrades) oldid 40263 (read 2027-01-02); in game 37/50 at level 260 |
| Level 38 price | 4.005e15 Equinine, 50.07e18 gold (35.79e21 held) | agent job frame 2027-01-02 00:28 |
| Farm floor | 90 (50 % Equinine) | `ore_map.best_floor` |

With the wiki cost formula fitted to the level 38 price, from level 37:

| To level | Equinine Bars |
| ---: | ---: |
| 38 | 4.0e15 |
| 40 | 1.7e16 |
| 43 | 5.5e16 |
| 45 | 1.1e17 |
| 50 | 4.9e17 |

The levels are lost on every prestige. Equinine income was not measured.

## 9. Upgrade Telescope (owner 2027-01-02)

Permanent, max 23; each level lets one more star be discovered (with gems, on the
Stars tab; the bot does not do that). One cost per level, from the wiki
[Stargazing](https://shminer.miraheze.org/wiki/Stargazing) cost table (read
2027-01-02; its level 14, 63,662, was 63,665 in game):

| Level | Cost | Farmed on |
| ---: | --- | --- |
| 17 | 15.61e6 Warfront veins | 91-96 |
| 18 | 58.54e6 Neon veins | 97-102, after the Neon vein research |
| 19 | 25e12 Wonderland veins | World 4 |
| 20 | 250e15 Enchanted veins | World 4 |
| 21 | 500e15 Candyland veins | World 4 |
| 22 | 1e21 Candyland veins | World 4 |
| 23 | 250e21 Enchanted veins | World 4 |

The Neon research itself costs 550.5e6 Warfront veins (wiki Construct).

## 10. Gild World 3 Statues (owner 2027-01-02)

Permanent, 9 levels, one per statue (the game picks which). All nine must be built
first. Wiki [Construct](https://shminer.miraheze.org/wiki/Construct), "World 3 Gilded
Statue Cost" (read 2027-01-02); the amounts of the bars are in the row's order:

| Level | Veins | Bars | Gems |
| ---: | --- | --- | ---: |
| 1 | 500e6 Warfront | 129.95e15 each: Dynamite, Genevium, Manhattite, Rationium | 10000 |
| 2 | 750e6 Warfront | 825.5e15 each: Vaporium, Palmite, Duelysium, Arcusite | 12500 |
| 3 | 1.1e9 Warfront | 8.75e18 each: Infernite, Cyrogem, Genevium, Rationium | 15000 |
| 4 | 1.45e9 Neon | Tricerastone 50.8e18, Guardium 45.75e18, Vaporium 40.7e18, Ransomite 35.65e18 | 17500 |
| 5 | 2.05e9 Volcano | Equinine 220.4e18, Rationium 180.3e18, Vaporium 160.2e18, Palmite 140.1e18 | 20000 |
| 6 | 2.35e9 Roman | Phalanxite 645.9e18, Steamstone 585.65e18, Manhattite 465.4e18, Ransomite 385.25e18 | 22500 |
| 7 | 3.35e9 Industrial | Cognite 1.65e21, Steamstone 1.59e21, Genevium 1.47e21, Palmite 1.39e21 | 25000 |
| 8 | 4.15e9 Warfront | Dynamite 3.65e21, Genevium 3.29e21, Manhattite 2.87e21, Rationium 2.55e21 | 27500 |
| 9 | 9.99e9 Neon | 9.99e21 each: Vaporium, Palmite, Ransomite, MVPD-1988 | 30000 |

Levels 4 and 9 cost Neon veins, so from level 4 on the target waits for the Neon vein research.

## 11. Capper Upper (owner 2027-01-02)

Stargazing -> Upgrades, permanent, max 5, unlocked by Telescope level 17 (seen in
game at 0/5). Each level raises the cap of "the previous four upgrades" by 1: by the
page order Super Star Spawn, Star Supernova Chance, Super Star 10x Chance and Star
Supergiant Chance, 20 -> 25 (wiki Stargazing, read 2027-01-02). Cost: 500e6 Jurassic (as in
game), 650e6 Roman, 845e6 Industrial, 1.0985e9 Warfront, 1.428e9 Neon veins. The levels it opens are
not targets yet; `super_star_10x_chance` still ends at 20. The next row needs Telescope level 18.

The page read gave no amount for "65.34e6/500.0e6" (the dimmed "3" scores 0.84, the
cost font asks 0.85), so level 1's 500e6 was given through `/api/targets/capper_upper/progress`.

## 12. Workshop W3 Sushi Fishing Ticks (owner 2027-01-02)

Workshop, permanent, +1 Fishing Tick per level, unlocked by Obelisk 55, seen in game at
0/32. Level 1 as in game: 38.2e15 Palmite, 35.2e15 Ransomite, 32.2e15 MVPD-1988. Each level
costs 1.5x the one before (wiki [Workshop/Costs](https://shminer.miraheze.org/wiki/Workshop/Costs),
levels 1 and 2, read 2027-01-02), against 1.2x for the other World 3 rows: level 10 is about
1.5e18 Palmite, level 32 about 1.1e22.
