# Obelisk Progression Plan: Obelisk 33 to 37

Research note written 2026-12-10 (game v2.2.62, bot on saturn). Nothing in this
file has been bought, fought or changed in game. The bot was only read from
(`/api/state`, `/api/config/settings`, `bot.log`, `temp/metrics.csv`), plus
the stats export already on disk from 2026-12-08. Labels used below:

- **wiki**: stated on a wiki page (see the sources table at the end).
- **game**: read in game earlier and recorded in
  [DEVELOPMENT_NOTES.md](DEVELOPMENT_NOTES.md) or the stats export.
- **inferred**: my own calculation or conclusion. Not verified.
- **PROPOSAL (owner)**: needs an owner decision. Today's gem policy is
  "Construct and gilds only, plus self-funding lootbug speed-ups".

How obelisk numbering works (game + wiki): the export's `obelisk_level` 33
means 33 obelisks have been beaten and the next fight is "Obelisk 34".
Beating fight N raises the obelisk level to N, raises the level cap to
30 + 5N and grants reward row N. The game's text "Obelisk 35 To Unlock
Platinum Statues", shown at level 33, fits this.

## Owner corrections (2026-12-10, override the plan below)

- Obelisk level 33 is confirmed.
- The obelisk is a **stat check** on base pickaxe damage versus armour.
  Fighting at the end of a short prestige run is useless: damage there is
  orders of magnitude below the armour. Stage A's "fight every run" is
  dropped; fights belong only in a dedicated long push run.
- Crit chance and damage do not help pass the armour. Crits only decide
  whether the HP falls within one Hamburger buff (10 min) or needs several.
- Event Tier 2 items (Hamburger) are usable before Obelisk 37; see section 5.
- Gems: save toward the Obelisk 34 skills and prompt the owner when there are
  enough (the Paseo watcher flags 8,150 and 9,650). Nothing is bought
  automatically.

**Update 2026-12-10 19:14 (fresh export, contracts 221 -> 414):** a run
with every World 2 upgrade and the contract Pick. Damage upgrades maxed,
plus Rock Cake + Primal Meat, reaches 5.04e15 (ledger) to 7.96e15 (x1.58
in-game calibration). That clears Obelisk 35's armour (4.15e15) without
Tons Of Damage and without a Hamburger. Details and the rows to buy:
DEVELOPMENT_NOTES "Max-damage estimate, 2026-12-10".

## 1. Current Position

| Item | Value | Source |
| --- | --- | --- |
| Obelisk level | **33** (next fight: Obelisk 34) | Stats export `~/scratch/ledger/export/stats_20261208_203307.json` (`obelisk_level` 33.0, `xp_level_cap` 195 = 30 + 5 x 33). Last confirmed **2026-12-08 20:33**. Nothing in the changelog or `bot.log` since then shows another win. The bot has no obelisk workflow any more, so a win would have to come from a manual fight. **Assumption: still 33.** |
| Obelisk 34 fight | HP 57.0e18, armour 1.48e15 after reductions, fight 3:15 | game (DEVELOPMENT_NOTES "Max-damage estimate"). These match the wiki formulas exactly with the account's `obelisk_armor_reduction` 0.26 (inferred). |
| Obelisk modifiers | armour x0.26, cooldown x0.61 (about 12.2 min instead of 20), fight time +13 s | stats export |
| Level cap / run levels | Cap 195. Prestige runs end at about 166-180: today's `[RUN]` lines show 180 after 208 min and 168 after 77 min. `PRESTIGE_TARGET_LEVEL` 160, `PRESTIGE_MAX_LEVEL` 185, `FLOOR_PRIORITY` "pets". | bot.log 2026-12-10 16:24 and 17:41; settings API |
| Player level now | 156 (in a run) | `/api/state` `detect_level` |
| Deepest floor | Runs reach floors 59-64. Exp Bomb fired on floor 63 on 2026-12-10; `[ECON]` shows deepest floor 61. Star floors are capped at 60 (`STAR_MAX_FLOOR`). | bot.log; CHANGELOG 2026-12-10 |
| Worlds / zones | 2 worlds (floors 1-72, Stone to Volcano; `features/ore_map.py`). The World 3 monument comes at Obelisk 42. Vein research is done through Beach Zone Veins (`vein_researched_array` 9; target "Unlock Beach Zone Veins" done). | stats export; config_workflows `target_upgrade` |
| Menus unlocked | Everything up to Archaeology (Obelisk 30). Locked main-menu tiles: Obelisk 37 (Fishing) and Obelisk 70. | AUTOPLAY.md screen map; wiki Obelisk |
| Construct | All 9 World 1 statues gilded (targets Gild 3-9 done). Platinizing unlocks at Obelisk 35. | DEVELOPMENT_NOTES; bot.log 18:06 `target_upgrade: done` |
| Damage state (2026-12-08) | 3.17e11 in game at level 127. Ledger: a fully bought run (all World 2 upgrades, Pickaxe Damage per Contract 3/3 and Contract: Pick. Damage 5/5) reaches 4.69e14. With Rock Cake + Primal Meat it reaches 1.07e15, or 1.58e15 after the x1.47 calibration gap. That is about 1.0x the Obelisk 34 armour. The ledger says either of these would beat Obelisk 34: the **Tons Of Damage** skill, or about 105 more contracts (221 to 326). | game + Obelisk Ledger |
| Other progress | Artifacts T1-T4 all maxed. 127 cards owned. Challenge 47 in progress. 221 contracts done (2026-12-08). All 7 pets at 10/10. Gem upgrades: Pickaxe Damage 10/12, Bomb 6/12, Freebie cap 2/4, Chest fill 2/7, Items in Chests 5/7, Ore Sell 2/4. 6 skill points and 15 bits (2026-12-08). Veinmorpher owned; Veinseeker suit bought 2026-12-09. | DEVELOPMENT_NOTES "Gem spending state" |
| Gem income | About **7,200 gems/day gross**: the balance rose by 14,486 and fell by 14,584 from 2026-12-08 18:05 to 2026-12-10 18:17. That spending came in seven drops, all made by the owner or by bot gilds. Freebie gems alone are about 300/day (`gem_statistics`, freebies only). | `temp/metrics.csv` `gems` rows (inferred) |

## 2. Obelisk Levels 34-37

Formulas (wiki): base armour = 10 x 2.8^(L-1) and base HP = 100k x 2.8^(L-1)
for L <= 60. "Effective armour" applies this account's x0.26. Pickaxe base
damage (before crits) must exceed the armour or the fight does nothing.
Damage carries over between attempts. Drones are off and bombs do nothing in
the fight.

| Fight / new level | Eff. armour | HP | Unlocks (wiki, Obelisk "Unlocks" table) | Reward row (wiki) | Level cap | Within reach? |
| --- | --- | --- | --- | --- | --- | --- |
| **34** | 1.48e15 | 5.70e19 | No new menu or feature. The cap reaches 200, which opens the World 2 Upgrade row "Rainbow Floor Multi" (level 200, Pinnaclite bars, floors 71-72). | 800 gems, 225 Relic Chests, 250 Chaos Totems | 200 | **Yes, with one purchase**: Tons Of Damage (ledger), or about 105 more contracts. It also needs a run held at max damage with Rock Cake + Primal Meat. HP (57e18) may take several 3:15 fights: the ledger's fight count was not recorded (open question). |
| **35** | 4.15e15 | 1.60e20 | **Platinized statues** (World 1; Construct). Nothing else listed. | 900 gems, 35 Gifts, Bomb Recharge x1.05 | 205 | **Medium**: about 1.3x past "Obelisk 34 + Tons Of Damage" (inferred). Candidates: Wait My Ultra Crits Can Crit? (+200%), Pickaxe Damage gem levels 11-12, more contracts, and the World 2 row "Pickaxe Damage Per Statue Owned" maxed. |
| **36** | 1.16e16 | 4.47e20 | None listed. | 1000 gems, 400 Item Chests, **20 Skill Points** | 210 | **Far**: about 3.7x past Obelisk 35's need (inferred). This takes the Plat Strat (statue of Rhythm Pickaxe 5x to 8x, but the statue is random) plus Polychrome (Polychrome Power, the "Pickaxe Damage Per Poly Card" row at level 190). |
| **37** | 3.26e16 | 1.25e21 | **Fishing** menu, **Angler Suit** drone (5b drone points), Tier 2 items (Hamburger: pickaxe and bomb damage 3-8.64x for 10 min), 4 fishing skill-tree nodes, Sushi card, Fisher's and Polychrome Potency bundles (real money) | 1250 gems, 50 Sushi, 2 Sushi Stickers | 215 | **Far**: about 10x the post-Tons-Of-Damage damage (inferred). |

Notes on the table:

- Obelisks 31-34 and 36 have no direct unlocks on the wiki. A higher cap only
  opens upgrade rows indirectly. Runs end at 166-180, below the 195 cap, so
  more cap adds no prestige points now (inferred from the `[RUN]` lines).
- World 3 Upgrade rows (level 205+) need World 3 ores (floors 73+). Those
  come with the World 3 monument at Obelisk 42, so caps 205-215 do not open
  them (wiki Upgrades + Obelisk).
- No Workshop or Contract rows are gated between Obelisk 34 and 37. The next
  are Contract World 3 rows at 42 and the "Please Sir" skill at 43 (wiki
  Workshop, Contracts, Skill-Tree).
- Beyond 37 for orientation (wiki): 38 gives 1500 gems and Fragment Gain
  x1.05; 40 Workshop/Contract rows need the World 3 monument; 42 is the World
  3 monument.

## 3. Staged Plan

### Stage A: now, Obelisk 33. Fight every run, cheap damage

In game:

- Open the obelisk at the end of each run, at maximum level with all
  upgrades bought. If the red armour warning is gone, use Rock Cake + Primal
  Meat (+ Apple, Pike, Juicy Plums) and fight. Damage carries over, so every
  run that clears the armour wears down the 57e18 HP (wiki).
- Re-export the stats and re-run the Obelisk Ledger to replace the
  2026-12-08 numbers (see DEVELOPMENT_NOTES for the method). Note the fights
  needed, not only the armour check.

Bot (rough effort):

- **Revive the obelisk fight** (medium, about a day). The templates still
  exist in `images/workflows/obelisk/`: `damage_warning_tpl`,
  `attack_ready_tpl`, `claim_victory_tpl`, `fight_tab_tpl`. The
  `obelisk_fight` / `obelisk_fight_attack` workflow was local
  (`user_workflows.json`, DEVELOPMENT_NOTES line ~624) and is gone. Add it
  back as a shipped workflow in `config/config_workflows.py`:
  - Trigger it from the prestige decision (`prestige_check` /
    `auto_prestige`) just before prestiging.
  - Use `features/items.py` `use_items` for the pickaxe items (cooldown key
    `obelisk`).
  - Skip it while `damage_warning_tpl` is visible.
  - Log the HP left. `SMART_CRAFT_YIELD_PRIORITY` already lists
    `obelisk_fight`.
- **Contracts for the fight** (small). `contracts_buy` buys only level 1 of
  "Pickaxe Damage per Contract". Levels 2-3 add about +221% each at 221
  contracts (DEVELOPMENT_NOTES). Buy them in a run that will fight, or always
  if contract points allow.
- **Read the obelisk level** (small). Add the obelisk level / level cap to
  `/api/state`, from the obelisk menu header or the "Level Capped" HUD, so
  plans like this one need no stats export.

### Stage B: Obelisk 34. Tons Of Damage

In game: buy "Who's Asking For All These Bars?" (32 points, the parent node
in the tree layout) and then "Tons Of Damage" (36 points: Pickaxe Damage
x2.00, Ultra Crit +15%, Exp +100%). That is 68 points, about 8,500 gems at
125 per Skill Point Pack, less the points and bits already held (**PROPOSAL
(owner)**). Then run one fight-run (Stage A) and fight every cooldown (about
12 min) until the HP is gone.

Bot:

- **Fight-run mode** (medium). A setting, e.g. `OBELISK_PUSH`, edited in the
  WebUI like the other `floors.*` settings. It holds prestige at the cap and
  lifts the 2-pass World 2 Buy All limit (`features/econ.py`). It buys
  contract Pickaxe Damage 3/3 and Contract: Pick. Damage 5/5, and fights on
  every cooldown until the warning returns or the HP is used up. The owner
  accepted indefinite prestige holds for targets (memory note 2026-12-03), so
  `state.target_hold` is the natural hook.
- **Skill tree** (small, already built). `features/skill_tree.py` can buy
  nodes; `ITEMS_SKILL_TREE` and `ITEMS_SKILL_TREE_DRY_RUN` are off and on
  today. Buying Skill Point Packs in the Store is not automated. Keep it a
  manual owner purchase.

Tons Of Damage's +100% Exp also speeds prestige runs. Re-run
`tools/prestige_target.py` after buying it (inferred).

### Stage C: Obelisk 35. Close the about 1.3x gap

In game, cheapest first:

1. Pickaxe Damage gem upgrade 10 to 12: +0.20x per level (3.0x to 3.4x,
   +13%), 200 gems per level (wiki Store; the game showed 200).
2. "Wait My Ultra Crits Can Crit?" (12 points: +200% pickaxe, +10% omega
   crit), if it was not bought after the 2026-12-08 recommendation.
3. Max the World 2 Upgrade "Pickaxe Damage Per Statue Owned" (+8%/level, 100
   levels, level 155, Icebloom bars). Gilded statues count double (wiki
   Construct). Check in game whether it is maxed in a fight-run.
4. More contracts (the ledger counts them; about +1% pickaxe per contract per
   contract-upgrade level).

Bot: a re-run of the ledger decides between these. Nothing new is needed
beyond Stage B's fight-run.

### Stage D: Obelisks 36-37. Polychrome and the Plat Strat (weeks)

Platinizing (wiki Construct):

- Unlocks at Obelisk 35. The statue upgraded each time is **random**.
- Each platinize costs veins + four bars in the trillions + 2,500-4,500 gems:
  31,500 gems for all nine by the cost table; the guides say 32.5k.
- Damage-relevant results: Rhythm Pickaxe Damage 5x to 8x (x1.6); Hygiene Gem
  Upgrade cap +4 (two more Pickaxe Damage gem levels). Slaying Prestige Point
  Gain 3x to 5x is the biggest prestige gain.

World 1 statue bonuses, gilded -> platinized (wiki Construct rev 33964, read
2026-12-10; the statue names are the wiki's and do not match the game's):

| Statue | Gilded | Platinized |
|---|---|---|
| Rhythm | Pickaxe Damage 5x, Vein Income +15% | 8x, +20%, **new** Floor Clear Requirement -25% |
| Awareness | Bomb Damage 5x, Transmuter Multi +2x | 8x, +4x, **new** Bomb Ultra Crit Chance +20% |
| Slaying | Prestige Points 3x, Artifact Cap +2 | 5x, +3, **new** Pet Level Cap +1 |
| Appetite | Bomb Cap 1.5x, Banked Freebie Cap +2 | 1.75x, +3, **new** Fuel Duration +15% |
| Friendship | Freebie Gems +2, Golden Floor Multi +15% | +4, +20%, **new** Freebie Skill Bit Chance +1% |
| Hygiene | Workshop Cap +3, Gem Upgrade Cap +2 | +4, +4 |
| Artistry | 5x Jackpot +5%, Rainbow Floor +1% | +8%, +1.5%, **new** Freebie Instant Refresh +1% |
| Randomness | Vein Spawn +50%, Golden Vein +5% | +75%, +10%, **new** Rainbow Vein Chance +5% |
| Childhood | Contract Upgrade Cap +2, Ore Sell +20% | +4, +25%, **new** Rainbow Floor +1% |

Platinize costs in wiki order (veins; four bars; gems): 1 Stone 100k; Tin 18t,
Copper 10.8t, Mithril 7.2t, Adamant 6.3t; 2500. 2 Magma 150k; Amethyst 7.8t,
Topaz 6.17t, Obsidian 5.65t, Demonite 4.5t; 2750. 3 Virtual 200k; VR-Tin 6.8t,
VR-Amethyst 5.76t, VR-Demonite 4.91t, VR-ERROR 3.86t; 3000. 4 Space 250k;
Lunarium 8.22t, Earth-C-137 6.97t, Meteorite 6t, Singularity 5.22t; 3250.
5 Cloud 325k; Halium 6.36t, Blasphemite 5.47t, Angelite 4.92t, Elysium 4.46t;
3500. 6 Atomic 400k; Enemite 4.9t, Beepboopium 4.09t, Radion-73 3.5t,
Cranium 3.02t; 3750. 7 Deepsea 500k; Lapis 3.6t, Quartz 3.19t, Glacialite
2.85t, Twinklestone 2.58t; 4000. 8 Beach 650k; Sandcasium 3.18t, Clamite
2.92t, Thunderstone 2.66t, Crabrock 2.48t; 4250. 9 Valley 850k; Tin 10q
(10 quadrillion, not a typo: the Plat Strat guide farms it last, on floor 1), Frostbite 3.47t, Icebloom 3.33t, Pinguinus 3.08t;
4500. Totals: 3.43m veins, 36 bar types, 31,500 gems. Row 9 needs World 3
(Valley) veins. Gild costs were 5.3k-43k veins + 0.28-5.5b of one bar, so a
platinize is roughly 10-20x the veins and about 1000x the bars of a gild.

World 3 (wiki Construct Monuments, read 2026-12-10): the World 3 Monument costs
7,500 gems + 750k each of Valley, Jungle and Volcano veins; the game shows
"Build World 3 Monument To Unlock (Ob42)" (seen 2026-12-07), so it also needs
Obelisk 42. The game's own World 3 recommendations (since v2.2.20): all 9
statues platinized, 68 challenges (Extreme 19; we have 53), Pisces Star 4,
Elixir Grade 25, Fuel Generator 20. So the expectation is to finish
platinizing before World 3; Obelisks 35-42 are the time to do it. The guide
advises platinizing as bars allow rather than hoarding for all nine.

Readiness check 2026-12-10 21:25 (details in DEVELOPMENT_NOTES "Plat Strat
readiness"): 25 skill points held; ore cards 1/41 gilded, bar cards 0/~46;
no Void Suit (10e6 drone points, gold-bought, not gems; 1.02e6 held); Elixir
drone owned (grade 2/10) but no Elixir card; Leprechaun slot at 82/90 total pet
levels (Totem 9 -> 10 and Happy-Bot 3 -> 10 would make exactly 90), then 2750
gems; Generator 17 of the 20 the game recommends for World 3.

The wiki "Plat Strat" needs, before starting:

- a Void drone, preferably level 10;
- "This Is Gonna Take A While.." (40 points; polychrome cards);
- "Three's A Crowd" (40 points; third drone);
- all ore and bar cards gilded up to floor 60 (17,860 gems);
- optionally the Leprechaun pet and the Axolotl skin;
- a gem reserve of more than 10k.

Then farm floor 60 with Plenty on autofire and Void + Chain + Elixir fuelled,
crafting often (polychrome shards), and walk back towards floor 1 as bars
complete.

Pickaxe damage from Polychrome: "Polychrome Power" (50 points, +0.03x
pickaxe per poly card) and the World 2 Upgrade "Pickaxe Damage Per Poly
Card" (+2%/level, 50 levels, level 190, Blood-Onyx bars, floors 67-70). The
fight-run must reach level 190 and floor 69-70.

Bot (large):

- `features/targets.py` handles three cost boxes (`costs: '-,X,-'`). A
  platinize row has veins + four bars + gems, so the target needs four bar
  slots and a farm order across floors (the guide's checklist).
- Plat-strat farm mode: hold floor 60, Plenty autofire (exists in
  `features/floors.py`), and a three-drone loadout (`features/drone_suits.py`
  assumes 2 slots today).
- Card gilding is not automated. Keep it manual.

After Obelisk 37:

- Fishing is a new idle system and wholly unautomated. Start with a
  read-only page map in AUTOPLAY.md, as for the other menus.
- Tier 2 items (Hamburger) join `features/items.py` for later fights.
- The Angler Suit joins `drone_suits.py`.

## 4. Gem Purchases Ranked (to Obelisk 37)

Everything except rows 6 and 7 is outside today's policy and is marked
**PROPOSAL (owner)**.

| # | Purchase | Cost (gems) | Benefit | When | Type |
| --- | --- | --- | --- | --- | --- |
| 1 | Pickaxe Damage gem upgrade 11 and 12 | about 400 (200 each, wiki and game) | +13% pickaxe damage, permanent | Now | One-off. **PROPOSAL** |
| 2 | Skill points for "Who's Asking For All These Bars?" (32) and "Tons Of Damage" (36) | about 8,500 at 125/point, minus held points and bits | x2 pickaxe: the ledger's single purchase that beats Obelisk 34. Also +100% Exp (faster runs), +2 contract points and +8% triple contract chance (more contracts, more damage). | Now. About 1.2 days of gross gem income. | One-off. **PROPOSAL** |
| 3 | "Wait My Ultra Crits Can Crit?" (12 points) if not yet owned | about 1,500 | +200% pickaxe, +10% omega crit | Before the Obelisk 35 push | One-off. **PROPOSAL** |
| 4 | Polychrome: "This Is Gonna Take A While.." (40 points), then gild ore + bar cards to floor 60, then "Polychrome Power" (50 points) | 5,000 + 17,860 + 6,250 | Pickaxe per poly card, and Plat Strat yields (poly multipliers 2x to 4x) | After Obelisk 34 | One-off (gilds bought in steps). **PROPOSAL** |
| 5 | "Three's A Crowd" (40 points) | 5,000 | Third drone (Void + Chain + Elixir) for the Plat Strat | Before the Plat Strat | One-off. **PROPOSAL** |
| 6 | Platinize statues 1-9 | 2,500 to 4,500 each, 31,500 total | Rhythm x1.6 pickaxe, Slaying 5x PP, Hygiene +4 gem cap (random order) | From Obelisk 35, as bars allow | One-off per statue. Within policy (Construct). |
| 7 | Lootbug 2x game speed | 13-15 per buy | Pays for itself in freebie gems (wiki calculator) | Always (already on) | Recurring. Within policy. |
| 8 | Lootbug 10x bomb recharge (wiki guide: "buy whenever possible", "gives you more gems than it costs") | about 15-35 per buy | More bombs, including Gem bombs | Always | Recurring. **PROPOSAL** |
| 9 | Drone fuel (Chain, Void, Elixir) during the Plat Strat | 5 per fuel (Chain, wiki) | Golden/void multipliers | During farming | Recurring. **PROPOSAL** |

Not recommended before Obelisk 37:

- Archaeology gem upgrades: the guides say to wait until after the Plat Strat
  (ARCHAEOLOGY.md).
- The Crab quest skin (1,500): Plenty/Exp bomb +0.5x per rank, useful but not
  for the obelisk.
- Relic rerolls (200; never automate).
- Ctrl+F (15,000) if it is not owned: the bot already follows stars.

Gem rewards from fights 34-37 add 3,950 gems (wiki). The Obelisk 36 reward's
20 skill points are worth 2,500 gems.

## 5. Open Questions and Unverified Claims

- **Current obelisk level.** It was 33 on 2026-12-08. A manual win since
  then would not appear in the log. Check it in the obelisk menu or with a
  new stats export.
- **Fights needed for Obelisk 34** (HP 57e18 at 3:15 per fight) were not
  recorded. The ledger's "fights needed" output answers it.
- **Tons Of Damage's parent node** is inferred from the wiki tree layout
  ("Who's Asking..." sits directly above it). The guide's "4,200 for the
  previous skill" does not equal 32 x 125 = 4,000. Check in game.
- ~~Hamburger before Obelisk 37~~ **Resolved (owner 2026-12-10):** the
  wiki's "Tier 2 Items at 37" means they start dropping from item chests.
  The held event Tier 2 items can be used now (Use button active; the owner
  ate the pizza one for a permanent buff). The held Hamburgers are the key
  boost for fights 34-37.
- **The 32.5k (guide) vs 31.5k (Construct cost table) gem total** for the
  plats. The cost table is more specific.
- **Whether "Pickaxe Damage +200%" stacks additively** with other percentage
  sources. The ledger models it; the wiki does not say.
- **Gross gem income (about 7,200/day)** is inferred from HUD balance deltas
  (rises under 400 per sample counted as income). Owner purchases cannot be
  told apart from bot gilds.
- **Whether skins/skill points/Ultra Crits were bought** after 2026-12-08:
  unknown. Large gem drops on 12-09 and 12-10 suggest owner purchases.
- **wiki**: the Obelisk page header says v2.2.23. Its reward table includes
  v2.2.50 rewards. Unlock rows 34-37 could be out of date.
- **wiki**: Gem Spending Guide is marked WIP; its cost totals are community
  estimates.
- **inferred**: the armour/HP numbers for 35-37 assume the account's x0.26
  armour reduction stays the same.

## 6. Sources (all read 2026-12-10 via the MediaWiki API, `action=parse&prop=wikitext`)

| URL (revision) | Used for |
| --- | --- |
| <https://shminer.miraheze.org/wiki/Obelisk> (rev 34089) | Reward rows 34-38, Unlocks table (30, 35, 37, 40, 42, 43), armour/HP formulas, fight rules |
| <https://shminer.miraheze.org/wiki/Guides/Gem_Spending_Guide> (rev 34786, WIP) | Gem priorities for Obelisk 30-36 and 37-59, Tons Of Damage cost, Plat Strat total, lootbug buys |
| <https://shminer.miraheze.org/wiki/Guides/Platinize_Statues> (rev 32984) | Plat Strat preparation, procedure, multipliers, 17,860-gem card gild cost |
| <https://shminer.miraheze.org/wiki/Construct> (rev 33964) | Random statue choice, gilded/platinized bonuses, World 1 platinized costs (unlock at Obelisk 35) |
| <https://shminer.miraheze.org/wiki/Skill-Tree> (rev 34987) | Node costs, obelisk gates and tree layout (Who's Asking, Tons Of Damage, Ultra Crits, Polychrome, Three's A Crowd, fishing nodes) |
| <https://shminer.miraheze.org/wiki/Store> (rev 34981) | Gem Upgrades (Pickaxe Damage +0.20x, 200 gems, cap sources), obelisk-gated bundles |
| <https://shminer.miraheze.org/wiki/Items> (rev 34984) | Tier 2 items (Hamburger, Golden Hamburger) |
| <https://shminer.miraheze.org/wiki/Fishing> (rev 34993) | Fishing unlock at Obelisk 37 and overview |
| <https://shminer.miraheze.org/wiki/Upgrades> (rev 34919) | World 2 rows at levels 155-200, World 3 rows at 205+ |
| <https://shminer.miraheze.org/wiki/Contracts> (rev 30728) | Contract rows' obelisk minimums (none between 34 and 37) |
| <https://shminer.miraheze.org/wiki/Workshop> (rev 34956) | Workshop rows' obelisk levels (none between 34 and 37) |
| <https://shminer.miraheze.org/wiki/Drones> (rev 35028) | Angler Suit lock at Obelisk 37 |
| <https://shminer.miraheze.org/wiki/Cards> (rev 34730) | Sushi card at Obelisk 37 |
| <https://shminer.miraheze.org/wiki/Progression_Guide> | Requested; the page does not exist ("missingtitle") |
| <https://idle-obelisk-ledger.vercel.app/> (not re-run; 2026-12-08 results from DEVELOPMENT_NOTES) | Damage vs armour for Obelisk 34 |
