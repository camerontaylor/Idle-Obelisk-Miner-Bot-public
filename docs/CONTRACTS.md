# Contracts: a resource build for a long World 2 run

Design written 2026-12-10 for the owner's request: a World 2 run that collects
and builds a lot of statue resources. Extended the same day to a plan up to
contract 800 (about what the 2026-12-09/10 long run reached), assuming the
skill "Who's Asking For All These Bars?" is bought. Veins and bars come first; cheap,
efficient damage is included; prestige points and expensive damage wait for the
respec at the end of the run. Built 2026-12-11 as the setting
`CONTRACT_PLAN` (`prestige` | `deep` | `fight`) for `contracts_buy`; the
respecs stay manual. See "Bot implementation" below.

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
  prestige. A run starts at about contract 26 with 250 points. Without the
  skill, each contract pays `contract_points_rewarded` 12 with a 4% chance of
  double points (2026-12-08 export), about 12.5 points per contract. Observed:
  221 contracts gave ~2770 points.
- The skill **"Who's Asking For All These Bars?"** (Skill Tree, Obelisk 20,
  32 skill points; wiki Skill-Tree, read 2026-12-10) gives Contract Points
  Earned +2, Triple Contract Point Chance +8% and **+1 Contract Upgrade Refund
  per prestige**. The account did not have it on 2026-12-08 (triple chance 0).
  With it a contract pays 14 x (1.04 x 1.16) = **about 16.9 points**, whether
  the chances multiply or the highest roll wins.
- **Budget to contract 800 with the skill** (250 + 16.9 per contract after
  26):

  | Contract | 100 | 200 | 300 | 400 | 500 | 600 | 700 | 800 |
  | --- | --- | --- | --- | --- | --- | --- | --- | --- |
  | Points earned | 1,500 | 3,190 | 4,880 | 6,570 | 8,260 | 9,950 | 11,630 | **13,320** |

  Without the skill, contract 800 gives about 9,900. The Reward box on the
  Contracts page read 10, 12 and 11 at different times (contracts 317, 469 and
  685), so check it after buying the skill and scale the table by Reward / 14.
  Contracts ask for World 1 bars until contract 2500, so on World 2 floors
  they advance only from stocked World 1 bars and the contract floor trips.
  Expect the late contracts to come slowly.
- Rows unlock in screen order: every row shows "Need 1 of Previous Upgrade"
  until the row above it has one level. That makes some levels pure gates.
- Cost of the next level = base x scale^level x `contract_upgrade_cost_reduction`
  (0.632 for this account; the game rounds up, and checks against the frames
  are within 1 point). The cap is the wiki base cap + `contract_cap_increase` 2.
- **Maxing every row costs about 53,500 points**, more than six times a long
  run's income. Base Game Speed (11,750), Rainbow Floor Multi (12,450) and
  Supernova (13,160) are most of that, so **the order of purchases decides the
  build.**
- **Respec** refunds every point spent; the counter resets to its maximum on
  prestige and does not stack. The account has 1 (13th Obelisk reward); with
  the skill it has **2 per prestige**. Refunded points rebuy at the same level
  costs, so a respec loses nothing. That makes purchases that only pay for
  part of the run free over the run as a whole.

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
- **Not wanted for resources**: Exp Gain (it only raises the level, which pays
  prestige points at the end; the long run reached level 170 at contract 685),
  Prestige Point Gain (counts at prestige; respec into it), Upgrade Bar Cost
  (it saves bars on Upgrades, and the uncapped World 2 rows are gold-limited,
  so very few bars), Super Star Spawn and Supernova. Buy each of these to level
  1 only, because it is a gate.
- **Ore Sell Price** is worth levels while the World 2 upgrade rows are
  gold-limited (Bar Output, Pickaxe Damage Per Statue, Exp Gain), which
  happens during the climb. The owner kept it at 7 by hand. The plan buys it
  in the climb build and drops it at the first respec.

## Vein value now against a built run (owner's Stats page, 2026-12-10)

The owner's Stats page with 0 contract levels and no World 2 upgrades: Vein
Spawn Rate 4.72x, Vein Income Multi 1.25x, Golden Chance 20%, Golden Multi
6.77x, Rainbow Chance 2%, Rainbow Multi 20x. Crafting: Bar Output 2.23x, Triple
44%, 5x 100%, 10x 6%, 20x 34%. The owner confirmed that Golden Vein Chance
applies to Veinmorpher veins.

Veins per vein node (wiki Veins: the rainbow ×20 multiplies the golden
multiplier, and only golden veins can turn rainbow) = Vein Income x ((1 - pg)
+ pg x golden multi x ((1 - pr) + pr x 20)). Vein spawn rate is the same in
every row below, so this ratio is the vein income ratio.

| State | Golden chance / multi | Veins per node | Against now |
| --- | --- | --- | --- |
| Now | 20% / 6.77 | 3.34 | x1.00 |
| + World 2 row Golden Vein Chance 16/16 (+0.5% per level) | 28% | 4.17 | x1.25 |
| + contracts only (Vein Income 7/7, Golden Vein 7/7) | 27% | 4.98 | x1.49 |
| + both | 35% | 6.00 | **x1.80** (x1.88 if Vein Income multiplies) |
| + both + Veinseeker fuel, grade 0 (+50% Golden Vein Multi) | 35% / 9.3-10.2 | 7.8-8.5 | **x2.35-2.55** |
| + both + fuel at grade 10 (+150%; the account's grade cap is presumably the base 10) | 35% / 14.3-16.9 | 11.5-13.5 | x3.5-4.1 |
| + both + World 2 row Rainbow Vein Chance 30/30 (+7.5%; needs player level 195) | 35%, rainbow 9.5% | 11.2 | x3.35 |

The two figures in the fuel rows depend on whether the fuel's +50% adds to the
existing Golden Multi bonus (5 x 1.354 -> 5 x 1.854) or multiplies the total.

- Mining veins now yields about **56%** of what the same node pays with the
  contracts and the World 2 Golden Vein row, and about **40%** of that with
  the Veinseeker fuelled.
- Fuel timing: the fuel adds about 0.86 veins per node now and about 1.85 in
  the built run (x2.1). The golden share is larger in the built run, and
  Vein Income multiplies it too. Grade XP accrues per fuelled second, so it
  grows the same whichever time the fuel is spent. The fuel also pays in
  proportion to vein nodes per second. On damage-bound deep floors (55+),
  clears are slower than one per tick, so the best time to spend fuel is the
  built run on the fastest floor of the vein zone that is needed.
- Bars: the contract craft rows (Triple 7/7, 10x 3/3; 5x is already at 100%)
  give x1.26. The World 2 Bar Output row 16/16 gives x1.07 (if it adds to
  2.23) to x1.16.

## The plan to contract 800 (two respecs)

The run has three parts. Each starts with a build of its own, and the two
respecs switch between them:

1. **Climb** (prestige to the deep farm floor): floors up to ~54 clear once
   per tick, so damage does nothing. Crafting, veins, gold for the World 2
   upgrade rows and Game Speed pay.
2. **Deep farm** (parked on floors 55+ for the Valley/Jungle/Volcano veins and
   World 2 bars): damage sets the clear rate, so it joins veins and crafting.
   Ore Sell goes back to its gate level.
3. **End** (obelisk fight, then prestige): prestige points and every damage
   row.

Contract numbers below assume 16.9 points per contract (no point stays
unspent). A step whose row is locked buys the gate levels above it first.

### Build 1: climb (from the prestige)

| Step | Buy | Cumulative | About contract |
| --- | --- | --- | --- |
| C1 | Gates down to 10x Craft, **Triple Craft 7/7**, **Bomb Recharge 3**, **10x Craft 1** | 439 | 37 |
| C2 | Gates (Bomb Damage Per Contract 1, Ore Sell 1, Ultra Crit 1, Golden Floor 1), **Vein Income 4/7**, **Golden Vein 3/7** | 1,560 | 104 |
| C3 | **10x Craft 2**, **Vein Income 7/7**, **Golden Vein 5/7** | 2,993 | 188 |
| C4 | **Ore Sell 7/12** (gold for the World 2 rows as they unlock: Bar Output, Pickaxe Damage Per Statue, Exp Gain) | 3,782 | 235 |
| C5 | Super Star 1 (gate), **Base Game Speed 4/12** | 4,889 | 301 |
| C6 | **10x Craft 3/3**, **Golden Vein 7/7** | 6,077 | 371 |
| C7 | **Base Game Speed 6/12** | 7,116 | 433 |

### Respec 1: on arrival at the deep farm floor

Respec once the run parks on floors 55+ (clears there no longer come one per
tick). Refund everything and rebuy Build 2 from the top with all the points
earned so far. If gold still limits World 2 rows that matter at that point,
keep Ore Sell at 3-4 (62 + 81 + 105 for levels 2-4).

### Build 2: deep farm (to contract 800)

| Step | Buy | Cumulative | About contract |
| --- | --- | --- | --- |
| D1 | Crafting, bombs and cheap damage: **Triple Craft 7/7, 10x Craft 3/3, Bomb Recharge 7/7, Super Crit 7/7, Crit Damage 7/7, Pickaxe Damage 5/5**, plus the gates | 1,709 | (rebuy) |
| D2 | **Vein Income 7/7**, **Golden Vein 7/7** and the gates | 5,056 | 311 |
| D3 | **Pickaxe Damage Per Contract 2/3** (+1% x contracts done, so +300% or more by now) | 5,372 | 329 |
| D4 | Super Star 1 (gate), **Base Game Speed 4/12** | 6,479 | 395 |
| D5 | **Base Game Speed 6/12** | 7,518 | 456 |
| D6 | **Rainbow Floor Multi 3/12** | 8,188 | 496 |
| D7 | **Pickaxe Damage Per Contract 3/3** | 8,814 | 533 |
| D8 | **Base Game Speed 8/12** | 10,569 | 637 |
| D9 | **Golden Floor 4/7** and **Rainbow Floor Multi 5/12** | 11,910 | 716 |
| D10 | **Base Game Speed 9/12** | 13,199 | 793 |

- D6 and D9 are bought whether Grainbow farming is on or not (owner
  2026-12-11: the deep farm makes particular use of the buffs, and the floor
  multipliers apply regardless).
- Exp Gain stays at its gate level. Final level is what pays prestige points,
  so if the level is far below its cap late in the run, Exp Gain 7/7 costs
  only 276 more. That is the owner's call: it spends deep-farm points on
  prestige points.
- If the run parks deep early (before contract ~300), D2 is not complete at the
  respec. Finish it before D3.
- If the run never parks deep, skip Respec 1. Continue Build 1 with C7, then
  Rainbow Floor Multi (Grainbow) or Game Speed.

### Respec 2: end of the run (before the obelisk fight and the prestige)

Refund everything and rebuy in this order (cumulative, gates included):

| Step | Buy | Cumulative |
| --- | --- | --- |
| E1 | **Prestige Point Gain 5/5** | 367 |
| E2 | **Exp Gain 7/7**, if the level is below its cap | 643 |
| E3 | Cheap damage: Super Crit 7/7, Crit Damage 7/7, Pickaxe Damage 5/5 | 1,327 |
| E4 | **Pickaxe Damage Per Contract 3/3**: +2,400% at contract 800 | 2,269 |
| E5 | **Bomb Damage Per Contract 3/3** | 3,313 |
| E6 | **Ultra Crit 7/7** | 4,817 |

The 2026-12-08 ledger run had 221 contracts, and about 326 (with this row at
3/3) was enough for Obelisk 34 ([OBELISK_PLAN.md](OBELISK_PLAN.md)). A run that
fights at contract ~800 has more than twice that contract bonus.

About 8,500 points are left after E6. A fight build does not need them, so
rebuy Build 2's vein and crafting rows (D1-D2) for any farming between the
fight and the prestige. Or try Base Game Speed for the fight, if the fight
timer runs on game time (not checked). Before the fight, enter the levels in
the [Obelisk Ledger](https://idle-obelisk-ledger.vercel.app/), which takes
contract levels and the contract count.

## Bot implementation (built 2026-12-11)

Setting **`CONTRACT_PLAN`** (Floors section, live, on the Home card "Run
settings" as "Contract plan"; owner 2026-12-11 "Start with deep-farm")
chooses the order `contracts_buy` (config/config_workflows.py) buys in. The
conditions `contract_plan_deep` / `contract_plan_fight` read it at each run;
the passes are in `_CONTRACT_PLAN_PASSES`.

- Each pass is one strict `buy_rows` in screen order. A row with no suffix is
  bought up to its cap (whatever the cap is, so a later cap increase is
  bought too), `@N` up to level N, `@unlock` one level only while the row
  below is locked (a gate). A row that is locked or short of points ends the
  run and keeps the points. Each later pass first scrolls back to the top and
  runs only when the pass before it finished (`last_step_ok`), so every run
  starts at pass 1 and walks down to the first unfinished step. After a manual
  respec that is pass 1 again.
- Consecutive plan steps share a pass where every row of the later step lies
  below every row of the earlier one, which gives the same order with fewer
  scrolls (D4 then D5 on the same row is the same as one `@6` target).
- **`prestige`** (default): the order at the end of this section, unchanged.
- **`deep`** (Build 2):

  | Pass | Steps | Rows (screen order) |
  | --- | --- | --- |
  | 1 | D1 + D2 | Pickaxe Damage Per Contract @unlock, Triple Craft (up), Super Crit (up), Bomb Recharge (up), Exp Gain @unlock, Crit Damage (up), Pickaxe Damage (up), Upgrade Bar Cost @unlock, Prestige Point Gain @unlock, 10x Craft (up), Bomb Damage Per Contract @unlock, Ore Sell @unlock, Vein Income (up), Ultra Crit @unlock, Golden Floor @unlock, Golden Vein (up) |
  | 2 | D3-D6 | Pickaxe Damage Per Contract @2, Super Star @unlock, Base Game Speed @6, Rainbow Floor Multi @3 |
  | 3 | D7 + D8 | Pickaxe Damage Per Contract (up), Base Game Speed @8 |
  | 4 | D9 | Golden Floor @4, Rainbow Floor Multi @5 |
  | 5 | D10 and on | Base Game Speed (up; D10 is level 9), then Rainbow Floor Multi (up) |

  Exp Gain, Prestige Point Gain, Upgrade Bar Cost, Ore Sell and Super Star
  get their gate level only. Rainbow Floor Multi and Golden Floor are always
  bought (owner 2026-12-11), not only with Grainbow farming. After Base Game
  Speed is maxed, the rest goes into Rainbow Floor Multi.
- **`fight`** (Respec 2 without E1 and E2; owner 2026-12-11: the obelisk
  fight, not a prestige):

  | Pass | Steps | Rows (screen order) |
  | --- | --- | --- |
  | 1 | E3 | Pickaxe Damage Per Contract @unlock, Triple Craft @unlock, Super Crit (up), Bomb Recharge @unlock, Exp Gain @unlock, Crit Damage (up), Pickaxe Damage (up) |
  | 2 | E4-E6 | Pickaxe Damage Per Contract (up), Upgrade Bar Cost @unlock, Prestige Point Gain @unlock, 10x Craft @unlock, Bomb Damage Per Contract (up), Ore Sell @unlock, Vein Income @unlock, Ultra Crit (up) |
  | 3-7 | deep | the five deep passes above |

  Exp Gain and Prestige Point Gain are gates for Crit Damage and 10x Craft,
  so they get one level each and nothing more.
- The prestige plan's target-farming pass (Triple Craft and 10x Craft up
  while a target farms) runs only with `prestige`; the deep and fight plans
  buy those rows in their own passes. The contract floor jump runs for every
  plan.
- `rainbow_floor_multi_tpl` was cut on 2026-12-11 from
  `tests/data/contracts/contracts_game_speed_unaffordable.png` (x 191-540,
  y 1101-1131) and matches the row on `contracts_w2_lit.png` and
  `contracts_super_star_gate.png` (test_autoplay BuyRowsTest).
- The respecs are manual: the Respec button and its confirm have no
  templates. Switch `CONTRACT_PLAN` on the dashboard after a respec, or
  before one so that the refunded points go to the new order.
- `config/user_workflows.json` replaces the built-in workflows as a whole,
  so a bot that runs from it needs its `contracts_buy` updated to the
  built-in one before `CONTRACT_PLAN` has any effect.
- Unverified until a run shows it: the plan passes in game (only tested with
  saved frames and mocked steps), the per-level values above (check the Stats
  page before and after one level of Vein Income, Golden Vein, 10x Craft and
  Rainbow Floor Multi), and the run's points budget on World 2 floors where
  contracts stall.

The prestige order (`CONTRACT_PLAN` `prestige`): pass 1 buys **Exp Gain,
Prestige Point Gain and Base Game Speed up to their caps** and **Ore Sell
Price to 7** (strict, in screen order), every other row to its gate level.
Vein Income and Golden Vein come in pass 2, only after Game Speed is maxed
(11,750 points), and pass 3 buys Triple Craft and 10x Craft up while a
target farms.
