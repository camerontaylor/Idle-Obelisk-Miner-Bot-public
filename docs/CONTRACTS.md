# Contracts: a resource build for a long World 2 run

Design written 2026-12-10 for the owner's request: a World 2 run that collects
and builds a lot of statue resources. Veins and bars come first; cheap,
efficient damage is included; prestige points and expensive damage wait for the
respec at the end of the run. **Not implemented in the bot yet.** The
`contracts_buy` workflow still uses the prestige-run order. See "Bot
implementation" below.

Sources: wiki [Contracts](https://shminer.miraheze.org/wiki/Contracts) (cost
tables, read 2026-12-10 through the MediaWiki API),
[Construct](https://shminer.miraheze.org/wiki/Construct) (statue costs),
[Craft](https://shminer.miraheze.org/wiki/Craft) (craft chances), the stats
exports on saturn (`~/scratch/ledger/export/stats_20261208_203307.json`, all
contract rows at 0; `temp/stats_export/stats_20261206_1200.json`, mid-run
levels) and the Contracts page frames in `tests/data/contracts/` and
`tests/data/pins/`.

## What the run has to build

- The World 1 statues are all gilded. The next step is **Platinized statues**,
  which unlock at **Obelisk 35**; the account was at 33 on 2026-12-08. Each
  one costs 100k-850k veins of one zone, four bar types at 2.5-18 trillion
  each, and 2500-4500 gems. The World 2 zones feed Platinized 7 (Deepsea veins
  500k; Lapis, Quartz, Glacialite and Twinklestone bars), 8 (Beach veins 650k;
  Sandcasium, Clamite, Thunderstone and Crabrock bars) and 9 (Valley veins
  850k; Frostbite, Icebloom and Pinguinus bars, plus Tin).
- The **World 3 monument** costs 750k each of Valley, Jungle and Volcano veins
  plus 7500 gems (wiki).
- So the run needs **veins** in the hundreds of thousands and **bars** in the
  trillions. Bar output is mostly the craft multipliers, and on Golden Rainbow
  floors it is the floor multipliers.

## How the contract system works (facts this design relies on)

- Contract upgrades, the contract counter and the points all reset on
  prestige. A run starts at about contract 26 with 250 points. Each contract
  pays `contract_points_rewarded` 12, with a 4% chance of double points
  (2026-12-08 export), so about 12.5 points per contract. Observed: 221
  contracts gave ~2770 points, and a long run reached contract 685.
  **Budget: about 4,000 points by contract ~330 and about 8,000-8,500 by
  contract ~685.** Contracts ask for World 1 bars until contract 2500, so on
  World 2 floors they advance only from stocked World 1 bars and the contract
  floor trips.
- Rows unlock in screen order: every row shows "Need 1 of Previous Upgrade"
  until the row above it has one level. That makes some levels pure gates.
- Cost of the next level = base x scale^level x `contract_upgrade_cost_reduction`
  (0.632 for this account; the game rounds up, and checks against the frames
  are within 1 point). The cap is the wiki base cap + `contract_cap_increase` 2.
- **Maxing every row costs about 53,500 points**, more than six times a long
  run's income. Base Game Speed (11,750), Rainbow Floor Multi (12,450) and
  Supernova (13,160) are most of that, so **the order of purchases decides the
  build.**
- One **Respec** per prestige refunds every point spent (the counter resets to
  its maximum on prestige). Respec before the obelisk fight and the prestige,
  then rebuy for damage and prestige points.

### Cost table (account multiplier 0.632; caps include +2)

| # | Row | Effect per level | Cap | Level costs | Total |
| --- | --- | --- | --- | --- | --- |
| 0 | Pickaxe Damage Per Contract | +1% x contracts done | 3 | 7, 316, 626 | 949 |
| 1 | Triple Craft Chance | +1% | 7 | 9, 12, 15, 20, 26, 33, 43 | 158 |
| 2 | Pickaxe Super Crit Chance | +2% | 7 | 12, 15, 20, 25, 33, 43, 55 | 203 |
| 3 | Bomb Recharge Rate | +3% | 7 | 14, 19, 24, 31, 40, 52, 68 | 248 |
| 4 | Exp Gain | +10% | 7 | 17, 22, 28, 37, 47, 62, 80 | 293 |
| 5 | Pickaxe Crit Damage | +8% | 7 | 19, 25, 33, 42, 55, 71, 92 | 337 |
| 6 | Pickaxe Damage | +15% | 5 | 22, 28, 37, 48, 62 | 197 |
| 7 | Upgrade Bar Cost | -5% | 5 | 25, 32, 41, 53, 69 | 220 |
| 8 | Prestige Point Gain | +10% | 5 | 27, 35, 45, 59, 76 | 242 |
| 9 | 10x Craft Chance | +1% | 3 | 95, 152, 243 | 490 |
| 10 | Bomb Damage Per Contract | +1% x contracts done | 3 | 64, 316, 569 | 949 |
| 11 | Ore Sell Price | +15% | 12 | 48, 62, 81, 105 ... 850 | 3,529 |
| 12 | Vein Income Multiplier | +4% | 7 | 64, 83, 107, 139, 181, 235, 306 | 1,115 |
| 13 | Pickaxe and Bomb Ultra Crit | +1% | 7 | 79, 103, 134, 174, 226, 294, 382 | 1,392 |
| 14 | Golden Floor Multiplier | +3% | 7 | 95, 124, 161, 209, 271, 352, 458 | 1,670 |
| 15 | Golden Vein Chance | +1% | 7 | 111, 144, 187, 243, 316, 411, 534 | 1,946 |
| 16 | Super Star Spawn Rate | +3% | 7 | 127, 165, 214, 278, 362, 470, 611 | 2,227 |
| 17 | Base Game Speed | +1% | 12 | 158, 206, 268, 348, 452, 587 ... 2,832 | 11,750 |
| 18 | Rainbow Floor Multi | +2% | 12 | 168, 218, 284 ... 3,002 | 12,454 |
| 19 | Super Star Supernova Chance | +0.15% | 12 | 177 ... 3,172 | 13,160 |

The gates alone (one level of rows 0-15) cost about 700 points to reach
Golden Vein Chance, and about 990 to reach Base Game Speed.

## What a level is worth to this account

Estimates come from the 2026-12-08 export (contracts all 0). Which of the
game's multipliers add and which multiply is not shown in game. Treat these
values as a ranking, not a forecast.

- **10x Craft Chance**: the craft chances multiply independently (wiki Craft:
  expected multiplier 1 + 9p for 10x). With p = 6%, one level is **about +5.8%
  bars** (95 points). That makes it the best bar row per point.
- **Triple Craft Chance**: 1 + 2p with p = 31%, so **about +1.2% bars per
  level** and +8.6% for all seven (158 points in total, very cheap). The row
  reads +1% per level in game, but the 2026-12-06 export had 52% at 7/7
  against 31% at 0/7 on 2026-12-08. The run's Upgrades rows probably differed
  between those two exports. Not checked.
- **Vein Income Multiplier**: `vein_income_multi` is only 1.22, so +4% is
  **about +3.3% veins per level** (+23% for 7/7, 1,115 points).
- **Golden Vein Chance**: 10% chance at x5.75 gives 1 + 0.10 x 4.75 = 1.475,
  so +1% is **about +3.2% veins per level** (+22% for 7/7, 1,946 points). It
  is worth more with the Veinseeker fuelled (+50% Golden Vein Multi), and
  golden veins are the only ones that can turn rainbow.
- **Base Game Speed**: `game_speed_multi` went from 2.00 at level 0 to 2.06 at
  level 3, which fits a multiplier of 1 + 0.01n. That is **+1% to everything**,
  and floors up to ~54 clear once per tick, so it is +1% clears too. The first
  levels cost 158 and 206 points plus the Super Star gate (127).
- **Rainbow Floor Multi**: `rainbow_floor_multi` 51 at level 1 (2026-12-06)
  fits 50 x (1 + 0.02n). The 2026-12-08 export, at level 0, reads 53.53, so
  another source was added in between. Take it as **about +1.9% Golden Rainbow
  ore per level**. That only
  pays while Grainbow farming is on (`golden_floor_chance` 100, so every
  rainbow floor is a Golden Rainbow worth x17.8 x x53.5 ore).
- **Golden Floor Multiplier**: +3% against a multiplier of 17.8, so **probably
  under +1% per level** (the bucket is not known). Gate only, unless Grainbow
  farming is on and the cheaper rows are done.
- **Bomb Recharge Rate**: +3% in one bucket of `bomb_recharge_speed` 8.15.
  Its real effect is somewhere between +0.4% and +3% bombs per level. It is
  cheap (248 for 7/7), and it only pays while the resource bombs and the
  Veinmorpher fire constantly. Charges that sit at the cap gain nothing.
- **Damage**: floors up to ~54 clear once per tick, so damage changes nothing
  there. On 55+ (Valley and deeper; the owner saw floors past 60 slow down)
  damage sets the clear rate. Pickaxe Damage (+15%, 197 for 5/5), Super Crit
  (+2%, 203) and Crit Damage (+8%, 337) are cheap. Pickaxe Damage Per Contract
  levels 2-3 (316 + 626) add +1% per contract done, so +300-600% late in a run.
  That is the best expensive damage row, but its worth depends on the size of
  the pickaxe-damage bucket. Ultra Crit (1,392) and Bomb Damage Per Contract
  (949) are the expensive ones.
- **Not wanted during the resource phase**: Exp Gain (the level caps at 195 in
  a long run), Prestige Point Gain (counts at prestige; respec into it),
  Upgrade Bar Cost (it saves bars on Upgrades, and the uncapped World 2 rows
  are gold-limited, so very few bars), Super Star Spawn, Supernova and Ore Sell
  Price. Buy each of these to level 1 only, because it is a gate.
  - Ore Sell Price exception: if gold blocks World 2 rows that matter here
    (Bar Output, Pickaxe Damage Per Statue), levels 2-4 cost 62 + 81 + 105.

## The build: purchase order

Buy in this order. A step whose row is still locked buys the gates above it
first. Cumulative cost is in brackets.

1. **Opening (crafting core)** [~440, within the first minutes of the run]
   Pickaxe Damage Per Contract 1 (gate), **Triple Craft 7/7**, Super Crit 1,
   **Bomb Recharge 3**, then Exp Gain 1, Crit Damage 1, Pickaxe Damage 1,
   Upgrade Bar Cost 1, Prestige Point Gain 1 (gates), **10x Craft 1**.
2. **Vein core** [~1,560] Bomb Damage Per Contract 1 and Ore Sell 1 (gates),
   **Vein Income 4/7**, Ultra Crit 1 and Golden Floor 1 (gates), **Golden Vein
   3/7**.
3. **Veins and bars to the high-value cap** [~3,000] **10x Craft 2**, **Vein
   Income 7/7**, **Golden Vein 5/7**.
4. **Cheap damage, once the run works floors 55+** [~3,680] Pickaxe Damage 5/5,
   Super Crit 7/7, Crit Damage 7/7 (684). While the run is still on
   tick-bound floors (up to ~54), move this step after step 6.
5. **Finish the cheap multipliers** [~4,110] **10x Craft 3/3**, Bomb Recharge
   7/7.
6. **Last vein levels** [~5,060] **Golden Vein 7/7** (411 + 534).
7. **Speed** [~6,160] Super Star 1 (gate), **Base Game Speed 4** (158, 206,
   268, 348). Golden Vein 6-7 and the first Game Speed levels are close per
   point. Veins go first here because the owner asked for veins first.
8. **Situational** [~8,200, the end of a long run]
   - Grainbow farming on: **Rainbow Floor Multi 3** (670), then Golden Floor
     2-4 (494).
   - Floors 55+ and slow, more than ~300 contracts done: **Pickaxe Damage Per
     Contract 2** (316), 3 later (626).
   - Otherwise: **Base Game Speed 5-6** (452 + 587).
9. Points left over: more Base Game Speed. Never Supernova or Super Star
   beyond the gate.

## End-of-run respec (before the obelisk fight and the prestige)

Respec refunds everything. Then rebuy in this order, about 5,000 points with
the gates:

1. **Prestige Point Gain 5/5** (242). Also **Exp Gain 7/7** (293) if the level
   is below its cap.
2. Cheap damage: Pickaxe Damage 5/5, Super Crit 7/7, Crit Damage 7/7 (737).
3. **Pickaxe Damage Per Contract 3/3** (949). It is worth most at the end,
   when the contract count is highest.
4. Ultra Crit 7/7 (1,392) and Bomb Damage Per Contract 3/3 (949), to whatever
   the fight needs. The [Obelisk Ledger](https://idle-obelisk-ledger.vercel.app/)
   takes the contract levels and gives the damage.

There is one respec per prestige, so do not spend it mid-run (for example to
switch between the vein and damage builds). The end of the run needs it.

## Bot implementation (not done; proposal)

- The current `contracts_buy` (config/config_workflows.py) is the prestige-run
  order. Pass 1 buys **Exp Gain, Prestige Point Gain and Base Game Speed up to
  their caps** and **Ore Sell Price to 7** (strict, in screen order). Vein
  Income and Golden Vein come in pass 2, only after Game Speed is maxed (11,750
  points). On a long run that spends almost all of the ~8,000 points before
  the first vein level beyond the gate. For this build the order must change.
- `buy_rows` already takes per-row targets (`template@N`, `@unlock`), so the
  build fits as several strict passes, one per step above, each with
  `@level` targets (for example pass 2: `vein_income_tpl@4`,
  `golden_vein_chance_tpl@3`, the rows above at `@unlock`). Choose it with a
  setting (for example `CONTRACT_PLAN` = `prestige` | `resources`) or with the
  floor mode, so that the owner switches it from the dashboard.
- The respec is a manual step for now: the Respec button and its confirm have
  no templates.
- Unverified until a run shows it: the per-level values above (check the Stats
  page before and after one level of Vein Income, Golden Vein, 10x Craft and
  Rainbow Floor Multi), and the run's points budget on World 2 floors where
  contracts stall.
