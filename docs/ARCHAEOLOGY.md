# Archaeology: Minos Idol and Early Fragment Farming

Research notes for the Archaeology menu, focused on getting the **Minos** idol
to 5 (Gem Upgrade cap +5). The bot does not play Archaeology; since
2026-12-20 it can **read** the Archaeology screens on demand (workflow
"Archaeology: read stats", section "Reading the Game Automatically" below) for
`tools/arch_optimizer.py`. The rest of this file is for the owner's manual play.

Sources: the game wiki (<https://shminer.miraheze.org>), read 2026-12-08 via the
MediaWiki API (`action=parse&prop=wikitext`), pages listed at the end; the
account's Archaeology screens and the IoM Arch Optimizer engine (2026-12-08,
section "Account Snapshot and Optimizer Result"). Lines marked **inference** are conclusions drawn
from wiki numbers, not wiki statements.

## Minos at a Glance

| Item | Value (wiki) |
| --- | --- |
| Tier | Rare idol (bought with Rare fragments) |
| Bonus per idol | Gem Upgrade Cap +1 (Store: "+1 per level of the Minos idol, up to +5") |
| Cap | 5 |
| Idols To Unlock | 25 |
| Obelisk level | 30 |
| Quest (activates the bonus) | Level 8 Whale pet |

- Other Gem Upgrade cap sources (Store page): Statue of Hygiene +1/2/4 and
  Statue of Craftmanship +1/2/3 (base/gilded/platinized).
- Gem Spending Guide (Obelisk ~30-37 table, step 11): "Items in Chests to x13
  ... Save your Chest until x13 - Minos Level 5 from Arch is required". Minos 5
  is the gate for that gem upgrade.
- Archaeology Guide: "Max Upgrades before buying Idols! (Exception: Minos and
  Dionysus)". At about Archaeology level 55 ("Break Time!"), once all but the
  last rare/epic fragment upgrade are maxed, farm fragments and buy rare and
  epic idols to max Minos and Dionysus.

### Idols To Unlock and Idol Cost (verified in game 2026-12-08)

- Crafting buys **one random idol among the unlocked idols of that tier**
  (Craft Idols tab: one button per tier). From 25 rare idols, each rare craft
  is Apollo, Iris or Minos with equal chance (Leto joins at 50). Source: the
  optimizer's `public/GameMechanics.md` section 7 (below); consistent with the
  game UI, which has no per-idol buy button.
- Cost per craft (displayed fragments) = `min(999, 0.005 L^2 + 0.085 L + 0.91)`,
  where `L` is the number of idols of that tier bought with fragments (Idol
  Tokens do not count). Verified: Common 2.31 at L = 10 (13 owned, 3 from
  tokens), Rare 1.10 at L = 2 (Apollo 3, one from a token). The wiki formula
  `108 * (1.1 - n/3250)^n` (Archaeology/Costs) does **not** match the game.
- "Idols To Unlock" counts all idols owned in that tier, tokens included (the
  game shows "13/25 Common Idols", "3/25 Rare Idols" for the Minos slot).
- Fragments are shown with two decimals; a tier-1 block gives 0.01 (x1.1 with
  its card), so 1.00 displayed is about 100 blocks.
- Rare fragments to Minos 5 from today's state (Monte Carlo of the random
  pick, 20k trials): 65.0 to reach 25 rare idols (22 crafts), then on average
  200.8 in total (median 180, p90 285; 37 crafts, p90 44).
- Idol Tokens give a random idol without raising idol costs (Rare 23%
  weight). They cannot be aimed at Minos.
- Holding the idol buy button keeps buying and speeds up.

## Account Snapshot and Optimizer Result (2026-12-08)

Read in game (bot paused, screens only): Archaeology level 28, highest stage
6, skills Str 3 / Luck 25 (28 points), stamina 118, damage 44, 6,822 banked
seconds, fragments 5.56 common / 1.60 rare / 0.01 epic. Upgrades: gem rows
0/0/0 (cap 32 = level + 4), Unlock New Ability 2/3, Flat Damage +1 22/25,
Armor Penetration 11/25, Exp Gain 15/25, Crit 6/25, Max Stamina 9/20, Flat
Damage +2 4/20, Loot Mod Gain 0/10; stage 7+ rows locked. Cards: Dirt,
Common and Rare tier 1. Idols: Athena 11, Cassandra 2, Apollo 3. Stats export
2026-12-06: Whale and Penguin pets level 10 (Minos and Iris quests met).

Tool: [IoM Arch Optimizer](https://github.com/lobogrande/IoM-Arch-Optimizer-Web)
(commit 7de0f2d), its pure-Python engine (`public/core`, `public/engine`)
driven by a local script (`~/scratch/arch/sim/` on saturn: `archprof.py`
profile, `search.py` full grid, `final.py`, `roi.py`). The engine reproduced
the in-game damage (44) and stamina (118) exactly. It does not import the
in-game stats export; inputs were typed from the screens.

Full search of all 35,915 splits of 28 points (60 runs each, top 40
re-run with 3,000), finalists with 20,000 runs:

| Build (Str/Agi/Per/Int/Luck) | Rare/min | Common/min | XP/min | Avg stage |
| --- | --- | --- | --- | --- |
| 3/0/0/0/25 (current) | 0.0215 | 0.0693 | 3.39 | 3.9 |
| 4/0/0/0/24 | 0.0239 | 0.0718 | 3.58 | 4.1 |
| 11/0/0/0/17 | 0.0337 | 0.0812 | 4.32 | 4.7 |
| 11/0/7/0/10 | 0.0377 | 0.1021 | 3.69 | 4.3 |
| **11/6/7/0/4 (best)** | **0.0421** | 0.0929 | 3.59 | 5.0 |
| 11/5/7/0/5 | 0.0419 | 0.0948 | 3.63 | 4.9 |

- Why: damage 44 misses the 2-hit Dirt breakpoint (90 HP with the card) by 1;
  Str 11 gives 57 damage, which also takes Common blocks (225 HP, armor fully
  pierced) from 5 hits to 4. Perception adds fragment gain; a little Agility
  reaches stages 5-7 where more rare blocks spawn. Luck matters much less at
  this level than the guides suggest.
- Rare income roughly doubles (about 61/day instead of 31): Minos unlocks in
  about a day, Minos 5 in about 3-5 days instead of 6-9.
- Next upgrade levels (one level each, best build): none changes rare income
  by more than 1% (Loot Mod Gain +0.8%, Flat Damage +2 +0.4%), so rare
  fragments go to idols. Re-run the search after a few levels or upgrades.

## Core Mechanics That Decide the Build

- 1 hit per second, 1 stamina per hit. Out of stamina, the run restarts at
  stage 1. Offline (outside the menu) you bank one attack per second, spent
  later at one of two speeds. Game speed does not affect Archaeology.
- Each stage has up to 24 blocks. Fragments come only from Common and better
  blocks; Dirt gives XP only.
- Mods are rolled per block when the stage is created: Loot (2-5x fragments),
  Exp (3-5x XP), Speed (+10 to +110 attacks at 2x attack speed; stacks and is
  kept across runs), Stamina (+3 to +10 stamina). Luck raises all of them.
- XP to next level: `10 * 1.2^(level+1)`. Each level gives one skill point;
  respec is free (removing Agility drains the stamina it gave).

### Skills (per point, wiki)

| Skill | Effect per point | Cap |
| --- | --- | --- |
| Strength | Flat Damage +1, Damage +1%, Crit Damage +3% | 50 |
| Agility | Max Stamina +5, Crit Chance +1%, Speed Mod Chance +0.20% | 50 |
| Perception | Fragment Gain +4%, Loot Mod Chance +0.30%, Armor Pen +2 | 25 |
| Intellect | Exp Gain +5%, Exp Mod Chance +0.30%, Armor Pen +3% | 25 |
| Luck | Crit Chance +2%, All Mod Chances +0.20%, Gold Crosshair +0.50% | 25 |

Perception unlocks later. The wiki's early builds do not use it until
"Max Stage 100".

### Early Blocks (tier 1-2, Ascension 0)

| Block | From stage | HP | Armor | Fragments |
| --- | --- | --- | --- | --- |
| Dirt T1 | 1 | 100 (90 with the card) | - | - |
| Common T1 | 1 | 250 | 5 | 0.01 common |
| Rare T1 | 3 | 550 | 12 | 0.01 rare |
| Epic T1 | 6 | 1150 | 25 | 0.01 epic |
| Dirt T2 | 12 | 300 | - | - |
| Legendary T1 | 12 | 1950 | 50 | 0.01 legendary |
| Common T2 | 18 | 750 | 8.25 | 0.02 common |
| Mythic T1 | 20 | 3500 | 150 | 0.01 mythic |
| Rare T2 | 26 | 1650 | 19.8 | 0.02 rare |

Spawn shares (Archaeology/Stats): Rare is about 9-12% of blocks from stage 3
on. Stage 11 is a fixed boss stage of 24 Dirt; stage 25 and 35 are 24 Rare
blocks. Dirt hit thresholds (guide): 1 hit at 100 damage (90 with the card),
2 hits at 50 (45), 3 at 34 (30), 4 at 25 (23).

### Flat Damage Upgrades (fragment shop, Ascension 0)

| Upgrade | Per level | Max | Unlock (highest stage) | Total cost (**inference**, sum of base x 1.2^k) |
| --- | --- | --- | --- | --- |
| Flat Damage (common) | +1 | 25 | - | ~236 common |
| Flat Damage (rare) | +2 | 20 | 6 | ~560 rare |
| Flat Damage + Super Crit (epic) | +2 / +0.35% | 25 | 9 | ~1,650 epic |
| Strength Skill Buff | +0.2 flat, +0.1% per Strength point | 5 | 13 | from 100 common |

Together they add up to +115 flat damage. The wiki does not document the
miner's base damage, how armor is applied, or base crit damage. Read
Damage, Crit Chance and Crit Damage from the Stats popup in the Archaeology
menu.

## Strength vs Luck for Early Fragment Farming

> **Superseded for this account by the optimizer run** (section "Account
> Snapshot and Optimizer Result"): at level 28 the best rare-fragment build is
> Str 11 / Agi 6 / Per 7 / Luck 4, not max Luck. The reasoning below is the
> wiki-only first pass; its "no Agility" inference did not hold (a little
> Agility to reach stages 5-7 helped).

**What the wiki recommends.** Archaeology Guide, "Starting out: 1-hit-KO":
put all points into Strength and buy Damage upgrades until 90-100 damage, so
Dirt dies in one hit. Then put points into Luck until 25, "make sure you stay
at the 90-100 damage threshold". Then split Strength and Agility evenly. From
level 35 it alternates two builds: a **Luck setup** (max Luck, rest Strength;
"significantly more lower rarity fragments", slightly more XP) and an
**Agility setup** (Strength to one-shot Dirt, rest Agility; +2-4 stages and
higher fragment tiers). From level 60 the pushing build is also max Luck, the
rest in Strength.

**Why the one-shot comes first (inference).** Attacks, not stamina, are the
limited resource, because banked seconds are attacks. Dirt is about 20-29% of
early blocks and gives nothing, so every extra hit on Dirt is wasted. Going
from 2 hits to 1 hit on Dirt cuts the attacks spent on a stage by roughly a
fifth.

**What the static damage upgrades change (inference).** Strength's job in the
early build is to reach the Dirt breakpoint. Once the flat damage upgrades
(+25 common, then +40 rare) and the card reach 90-100 damage with fewer
Strength points, move the extra Strength into Luck. Respec is free, so redo
this after each batch of damage upgrades. Use the minimum Strength that still
one-shots Dirt, with Luck at 25. With Luck at 25, Strength vs Agility decides
the rest:

- Luck at 25 gives +50% crit chance, so it also adds damage. If base crit
  damage is 1.5x, the average damage goes up by about 25%. It also adds +5% to
  every mod. With the Loot mod averaging 3.5x, that is about +12.5% expected
  fragments, plus more Stamina mods (longer runs) and Speed mods.
- Extra Strength above the Dirt breakpoint only helps on blocks that take
  several hits. For rare fragments that does matter: Rare T1 is 550 HP with 12
  armor, so 100 -> 125 damage takes it from 7 hits to 5 if armor is
  subtracted. Breakpoints on Rare (550) and Common (250) blocks are the next
  thresholds worth checking in the Stats popup.
- Agility (stamina) only pays while deeper stages are still worth it. The Gem
  Spending Guide says "Aim for approximately Floor 12 maximum in Arch", and
  the Ascension section says "when farming frags you want as little stamina
  as possible". From stage 12, Dirt goes to 300 HP and 50-armor Legendary
  blocks appear, so fragments per attack fall. Rare blocks already spawn from
  stage 3. **Inference:** for Minos, farm with just enough stamina to reach
  about stage 11 (the 24-Dirt boss is cheap once Dirt is one-shot), put no
  more points into Agility, and put the rest into Luck, then Strength.
- The wiki itself recommends the
  [IOM Arch Optimizer](https://iom-arch-optimizer-web.pages.dev/#/welcome)
  (External Resources, "Updated to 2.1"; fragment-farming mode) to settle the
  exact split with real upgrade levels.

**Leveling and Minos.** Minos has no Archaeology level requirement. Levels
help only through skill points (more Luck/Strength) and by making the guide's
"Break Time" at about level 55 possible. Pushing the highest stage unlocks the
rare/epic damage upgrades (stages 6, 9 and 13), and raises the banked seconds
from lootbugs at Ascension 1 (`2 x Highest Stage + 6`; Ascension 0 gives 600
for 25 gems).

### Re-run 2026-12-09 (level 30, after the owner's upgrades)

Owner's screens: level 30, highest stage 6, Str 9 / Agi 6 / Per 9 / Int 0 /
Luck 6, Flat Damage +1 25/25, Armor Pen 11, Exp Gain 16, Crit 8, Max Stamina
9, Flat Damage +2 5/20, Loot Mod Gain 0, gem rows 0; same cards. The engine
matched every stats-panel value after marking the Axolotl and Dino pet skins
as not owned (external rows 5-7 = -1; the engine default adds +3% fragment
gain, so the 12-08 figures were about 3% high for every build alike).

Full grid of 46,166 splits, finalists with 20,000 runs:

| Build (Str/Agi/Per/Luck) | Damage | Rare/min | Common/min | XP/min |
| --- | --- | --- | --- | --- |
| 9/6/9/6 (current) | 59 | 0.0451 | 0.0964 | 3.84 |
| 8/6/15/1 | 57 | 0.0475 | 0.1097 | 3.42 |
| **8/6/8/8** | 57 | 0.0474 | 0.0985 | 4.00 |
| 8/5/13/4 | 57 | 0.0471 | 0.1082 | 3.62 |

Flat Damage +2 level 5 lets Str 8 reach the 57 breakpoint, freeing a point
(+5% rare). 8/6/8/8 and 8/6/15/1 tie on rare; the first gives more XP, the
second more commons.

### Re-run 2026-12-11 (level 33): the dirt one-shot is now reachable

Screens (bot paused, read only): level 33, highest stage 7, Str 8 / Agi 6 /
Per 10 / Int 0 / Luck 8 with 1 point unspent, Exp Gain 19, Crit 11, other
rows as on 12-09, Enrage 0/15 unlocked; 41.8 common, 23.4 rare fragments,
2,927 banked seconds. Engine stats match the game (damage 57, fragment gain
+40%).

Full grid of 65,055 splits, finalists with 20,000 runs:

| Build (Str/Agi/Per/Luck) | Damage | Rare/min | Common/min | XP/min |
| --- | --- | --- | --- | --- |
| 8/6/10/8 + 1 unspent (current) | 57 | 0.0480 | 0.0997 | 4.20 |
| 8/6/11/8 (spare point to Per) | 57 | 0.0513 | 0.1066 | 4.20 |
| 8/6/15/4 | 57 | 0.0524 | 0.1151 | 3.84 |
| **27/0/6/0** | 91 | 0.0547 | 0.1115 | 5.09 |
| 27/0/4/2 | 91 | 0.0538 | 0.1063 | 5.38 |
| 26/0/5/2 | 89 | 0.0393 | 0.0937 | 4.29 |

Str 27 reaches 91 damage, one hit on dirt (90 HP with the card). This is the
community "Strength to one-shot, then Luck" advice; at level 33 it finally
leaves enough points over. It is a knife edge: Str 26 (89 damage) is 28%
worse than Str 27. After a respec, check that the stats panel shows damage 91
or more and a dirt block 90 HP; if not, go back to 8/6/11/8. Further points
go to Perception (up to 25) on top of Str 27, then Luck.

Third ability (Unlock New Ability 3/3, 1.50 epic fragments): +9% rare in
the engine for either build (27/0/6/0: 0.0547 to 0.0594 rare/min). Epic
fragments drop at about 0.45 a day with the current build and 0.75 with
27/0/6/0 (20,000 runs); spend the first 1.5 on it.

### After Minos (level 34, 2026-12-12): upgrade order and live build

Owner screenshots: level 34, highest stage 7, build 27/0/6/0/1, damage 91,
max stamina 118, armor pen 23, crit 6%, crit damage 2.96x, fragment gain
1.35x, exp gain 1.44x; rows Armor Pen 11, Exp 22, Crit 16, Max Stamina 9,
Flat Damage +2 5, Loot Mod Gain 4, Enrage 1. Banked seconds are saved until
the gem upgrades are bought; this section is about the **online** seconds.
Fragment gain 1.35x = 1.24 (Per 6) x 1.09 = Axolotl rank 2 (owner
confirmed the rank; `AXOLOTL = 2` in the tool). Engine crit damage 2.95x vs
2.96x in game (display rounding, ignored). The owner confirmed afterwards
that the third ability was already bought: the first table below is without
it; with it, 27/0/6/0/1 makes 0.0679 rare / 0.1296 common / 0.00189 epic /
5.93 XP per minute and the best rare split 8/4/20/0/2 is 3% ahead (0.0699)
with 31% less XP. The tables further down include the ability.

Searches (72,330 splits) and finalists, 20,000 runs, per minute of attacks
(without the third ability):

| Build (Str/Agi/Per/Int/Luck) | Avg stage | Rare | Common | Epic | XP |
| --- | --- | --- | --- | --- | --- |
| **27/0/6/0/1 (current)** | 5.4 | 0.0629 | 0.1251 | 0.00095 | 5.54 |
| 8/5/18/0/3 (best rare, a tie) | 4.9 | 0.0629 | 0.1444 | 0.00008 | 3.93 |
| 27/3/4/0/0 | 5.9 | 0.0612 | 0.1112 | 0.00368 | 5.86 |
| 27/7/0/0/0 (best epic) | 6.3 | 0.0516 | 0.0874 | 0.00695 | 6.22 |

The current build is the best all-rounder: tied on rare, far ahead on XP and
epic. Agility buys stamina, so runs reach stage 6+ (epic blocks) more often.

Next fragment upgrade, one level each at the current build (20,000 runs; the
single-level effects under about 1% are noise):

| Upgrade | Cost | Effect |
| --- | --- | --- |
| **Third ability** | 1.5 epic | rare +8%, common +4%, epic x2, XP +7% |
| **Flat Damage +2 x3 / x5** (5 -> 8 / 10) | 27 / 56 rare | at Str 27: rare +7% / +8%, epic x1.7 / x2, XP +6% / +9%; the real gain is the respec below |
| Max Stamina +2 x3 | 38 rare | rare +1%, common -3%, epic +72% |
| Loot Mod Gain x3 | 34 rare | +2% rare and common |
| Crit x3 | 135 common | rare +1%, epic +11% |
| Armor Pen +2 (to 25 = Epic T1 armor) | 12 common | nothing measurable |
| Exp Gain, Enrage | - | XP only (+1.3% per level) / nothing |

Flat Damage +2 lowers the Strength needed for the dirt one-shot
(damage = round((45 + 2k + Str) x (1 + Str/100)) with k levels bought, banker's
rounding; it must reach 90):

| Flat Damage +2 level | 5 (now) | 6 | 7 | 8 | 9 | 10 |
| --- | --- | --- | --- | --- | --- | --- |
| Minimum Str | 27 | 25 | 24 | 23 | 21 | 20 |

With the third ability and Flat Damage +2 at 10 (20,000 runs):

| Build | Avg stage | Rare | Common | Epic | XP |
| --- | --- | --- | --- | --- | --- |
| 27/0/6/0/1 | 5.9 | 0.0736 | 0.1342 | 0.00381 | 6.45 |
| **20/0/14/0/0** | 5.6 | 0.0877 | 0.1693 | 0.00172 | 5.75 |
| 20/3/11/0/0 | 6.1 | 0.0820 | 0.1443 | 0.00700 | 6.25 |
| 20/7/7/0/0 | 6.5 | 0.0708 | 0.1169 | 0.01218 | 6.71 |
| 19/0/14/0/1 (one Str short) | 5.0 | 0.0710 | 0.1552 | 0.00012 | 4.88 |

### Gilding the Three Archaeology Cards (simulated 2026-12-12)

A gilded card (level 2) gives its block -20% HP and +20% XP and fragments,
against -10% / +10% for the plain card (optimizer `GameMechanics.md`
section 5; not checked in game). Gilding the Dirt card drops dirt to 80 HP,
so the one-shot needs less Strength. Gem cost of an Archaeology card gild:
not read yet.

Re-optimized best split per case (search with 2,000-run finalists;
**bold** confirmed at 20,000 runs), third ability owned, rare per minute:

| Gilded | Best split | Damage | Rare | Common | Epic | XP | Rare vs today |
| --- | --- | --- | --- | --- | --- | --- | --- |
| none (today) | **27/0/6/0/1** | 91 | 0.0679 | 0.1296 | 0.00189 | 5.93 | - |
| Dirt | **21/0/10/0/3** | 80 | 0.0771 | 0.1506 | 0.00159 | 5.95 | +14% |
| Common | 7/4/16/0/7 | 56 | 0.0731 | 0.1596 | 0.00041 | 4.76 | +8% |
| Rare | 8/4/17/0/5 | 57 | 0.0799 | 0.1529 | 0.00034 | 4.74 | +18% |
| all three | **21/0/11/0/2** | 80 | 0.0911 | 0.1722 | 0.00236 | 6.58 | +34% |
| all three + Flat Damage +2 at 10 | 15/0/19/0/0 | 80 | 0.1066 | 0.2111 | 0.00152 | 6.15 | +57% |
| Flat Damage +2 at 10, no gilds | 20/0/14/0/0 | 90 | 0.0875 | 0.1692 | 0.00160 | 5.74 | +29% |

- The three gilds together are worth more than their parts (+34% against
  +14/+8/+18%): with Dirt gilded the Strength one-shot build keeps the rare
  and common bonuses as well. Gilding Common or Rare alone favours the
  low-Strength builds, which lose a third of the XP.
- Gilds are permanent and multiply the banked seconds too; the Gem Spending
  Guide puts "gild all of your Archaeology cards" before spending the ticks.

Minimum Strength for the dirt one-shot with the Dirt card gilded (damage 80):

| Flat Damage +2 level | 5 (now) | 6 | 7 | 8 | 9 | 10 |
| --- | --- | --- | --- | --- | --- | --- |
| Minimum Str | 21 | 20 | 19 | 17 | 16 | 15 |

Recommended order (2026-12-12, after the owner's answers):

1. Gild the Dirt card first, then Rare, then Common, as gems allow (all three
   before the banked seconds are spent). After the Dirt gild respec to
   21/0/10/0/3 (check damage 80+ and dirt HP 80); after all three, 21/0/11/0/2.
2. Flat Damage +2 to 10 (about 56 rare). After each level respec to the
   minimum Strength (table above for a gilded Dirt card, the earlier table
   otherwise) and put the freed points in Perception (cap 25).
3. End state 15/0/19/0/0 for rare and common; move 2-3 points into Agility
   when epic matters (Flat Damage + Super Crit unlocks at highest stage 9).
4. Commons: Crit, then Exp Gain (more levels = more points); Armor Pen past
   25 waits for tier-2 blocks. Loot Mod Gain and Max Stamina later; Enrage
   last. Re-run the search after each step: `tools/arch_optimizer.py` with
   `--card dirt1=2` / `--set 15=10` for what-ifs (scratch scripts
   `~/scratch/arch/sim/upg_roi.py`, `pkg.py`, `mid.py`).

### Level 36, All Three Cards Gilded (2026-12-13)

Owner screenshots: level 36, highest stage 8, build 11/0/14/0/11, damage 80,
max stamina 118, armor pen 39, crit 27%, crit damage 2.29x (engine 2.31x),
fragment gain 1.77x, exp gain 1.46x, loot mod chance 6.45%; rows Exp 23,
Crit 21, Max Stamina 9, Flat Damage +2 13, Loot Mod Gain 8, Enrage 3; all
three Archaeology cards gilded (owner). Fragment gain and loot mod chance
only match with Axolotl rank 3 and gem row 5 (Fragment Gain) at level 1:
(1.56 + 0.02) x 1.12 = 1.77 and 4.20% + 2.20% + 0.05% = 6.45%. This is an
inference, not read in game. With Minos done, rare fragments are no longer
the only goal: the account develops until the gem upgrades are bought (their
caps scale with the Archaeology level, so XP counts), and the banked seconds
stay paused.

Finalists of a rare search (88,387 splits), 20,000 runs, per minute:

| Build | Rare | Common | Epic | XP |
| --- | --- | --- | --- | --- |
| **11/0/14/0/11 (current)** | 0.1304 | 0.2308 | 0.00930 | **8.07** |
| 11/1/22/0/2 (best rare) | 0.1433 (+10%) | 0.2630 | 0.00529 (-43%) | 6.68 (-17%) |
| 11/2/22/0/1 | 0.1426 (+9%) | 0.2562 | 0.00754 (-19%) | 6.71 (-17%) |
| 11/2/19/0/4 | 0.1365 (+5%) | 0.2412 | 0.00964 | 7.17 (-11%) |

Keep the current build: it has the most XP and epic of the finalists. Str 11
is exactly the gilded-dirt one-shot (80 damage) at Flat Damage +2 level 13.

Next level of each upgrade at 11/0/14/0/11 (20,000 runs; under about 1% is
noise):

| Upgrade | Cost | Effect |
| --- | --- | --- |
| **Flat Damage +2** (13 -> 14), then respec Str 11 -> 10 | 32.10 rare | into Luck (10/0/14/0/12): rare +2%, epic +12%, XP +2%; into Per (10/0/15/0/11): rare +6%, common +5%, XP 0 |
| Loot Mod Gain (8 -> 9, max 10) | 19.35 rare | rare, common and epic +1.6% |
| Enrage (3 -> 4) | 10.37 rare | rare +0.5%, epic +4%, XP +0.5% |
| Max Stamina +2 (9 -> 10) | 10.32 rare | epic +14%, common -1.5% |
| Exp Gain (23 -> 24, max 25) | 66.25 common | XP +1.3% |
| Crit (21 -> 22) | 92.01 common | epic +1.5%, else nothing |

Enrage is 5 boosted hits every 60 s (+20% damage, +100% crit damage; each
level +2% to both and -1 s cooldown). At about one attack per second that is
under a tenth of all hits, and the dirt one-shot never needs it, so each
level is worth little; it is not useless, just last.

Minimum Str for the gilded-dirt one-shot by Flat Damage +2 level: 13 -> 11,
14 -> 10, 15 -> 9, 16 -> 8, 17 -> 6, 18 -> 5, 19 -> 4, 20 -> 3.

Legendary fragments and idols (wiki Archaeology page, oldid 35056, read
2026-12-13): legendary fragments drop only from Legendary blocks (tier 1 from
stage 12, 1950 HP, 50 armor, 0.01 each; tier 2 from stage 32). No other
source is listed. Idol Tokens (gifts, a Value Pack) give a random idol, 14%
weight Legendary; that is the likely source of the owner's one legendary
idol (inference). At highest stage 8 the account cannot farm them yet; it
needs runs to stage 12+ (stamina, Agility) and enough damage and armor pen
for 1950 HP / 50 armor.

Order (2026-12-13): rare on Flat Damage +2, one Str fewer after each level
(the freed point into Luck while XP and epic matter, into Perception for
rare), Loot Mod Gain to 10, then Max Stamina (epic) and Enrage. Commons on
Exp Gain to 25, then Crit.

### Level 39, Stage 9 (2026-12-15): epic now counts

Profile read 2026-12-15 from the owner's screenshots: level 39, highest stage 9,
live split 3/0/14/0/22 (Str/Agi/Per/Int/Luck). Upgrades: Armor Pen 22,
Exp Gain 25 (maxed), Crit 23, Max Stamina 16, Flat Damage +2 17, Loot Mod
Gain 10, Enrage 9, the epic row Flat Damage +2 / Super Crit 3, gem row 5 at 1.
`check` matches the stats panel (damage 80, stamina 132, pen 50, crit 49.75%,
crit damage 1.98x, loot mod 8.65%, exp 1.50x). Fragment Gain 1.91x fits
Axolotl rank 6 (inference; it fitted rank 3 on 2026-12-13). The owner noted
that epic fragments now buy upgrades (row 20 costs 6.05 epic), so epic is
no longer a side product; rare stays the main currency.

Armor pen 50 is above every tier 1-2 block's armor (epic T1 25), so damage
alone sets the hit counts. The breakpoint is **101 damage**: common T1
(200 HP) dies in 2 hits instead of 3, rare T1 (440 HP) in 5 instead of 6.
At the current upgrades that needs Str 14 (Str 13 gives 99). Narrowed
search (Str 0-20, Agi 0-4, Int 0-2, Per 8-25; the full 39-point grid did not
finish in 30 minutes), leaders confirmed at 20,000 runs:

| Build | Damage | Rare/min | Common/min | Epic/min | XP/min |
|---|---|---|---|---|---|
| 3/0/14/0/22 (live) | 80 | 0.1776 | 0.2827 | 0.0340 | 10.70 |
| **14/0/17/0/8** | 101 | 0.1838 | 0.2867 | 0.0394 | 10.33 |
| 14/0/15/0/10 | 101 | 0.1804 | 0.2791 | 0.0411 | 10.86 |
| 7/0/22/0/10 | 88 | 0.1987 | 0.3247 | 0.0314 | 9.14 |
| 3/0/25/0/11 (rare best) | 80 | 0.2016 | 0.3376 | 0.0257 | 8.51 |
| 14/2/10/0/13 | 101 | 0.1621 | 0.2400 | 0.0449 | 12.09 |
| 14/3/9/0/13 (epic best) | 101 | 0.1542 | 0.2237 | 0.0469 | 12.27 |

Recommendation for general use: **14/0/17/0/8**. It beats the live split on
rare (+3.5%), epic (+16%) and common, for 3.5% less XP. Pure rare
(3/0/25/0/11) gives +13.5% rare but 25% less epic; pure epic costs 13% rare.
Builds within ~0.003 rare of each other are inside the noise. Each further
Flat Damage +2 level (row 15 or row 20) lowers the Str needed for 101 by
one: at row 15 level 18, 13/0/17/0/9 gives rare 0.1871, epic 0.0422.

Later on 2026-12-15 (second screenshot set): the owner bought Flat Damage +2
to 18, the epic row to 4 and Armor Pen to 24, and set 11/0/13/0/15. The game
shows damage 100 and pen 50, and `check` matches the panel exactly (fragment
gain 1.86x also fits Axolotl rank 6). The engine rounds damage to an
integer and 2 x 100 = 200 kills a common T1, so the breakpoint is 100, not
101: Str 11 now reaches it (Str 10 gives 98). 20,000 runs each:

| Build | Rare/min | Common/min | Epic/min | XP/min |
|---|---|---|---|---|
| 11/0/13/0/15 (live) | 0.1746 | 0.2671 | 0.0444 | 11.70 |
| 11/0/16/0/12 | 0.1840 | 0.2863 | 0.0413 | 10.89 |
| **11/0/17/0/11** | 0.1884 | 0.2956 | 0.0418 | 10.64 |
| 11/0/19/0/9 | 0.1920 | 0.3040 | 0.0398 | 10.15 |
| 5/0/25/0/9 (rare best) | 0.2073 | 0.3415 | 0.0321 | 8.96 |
| 12/3/9/0/15 (epic best) | 0.1608 | 0.2309 | 0.0501 | 12.79 |

Keep Str 11 (the breakpoint); move Luck into Perception as far as epic
allows. 11/0/17/0/11 trades 6% epic for 8% rare against the live split.

**Pushing the highest stage.** Upgrade rows unlock by highest stage (wiki
Archaeology page, Ascension 0 upgrade table, oldid 35056, read 2026-12-15):
stage 10 Exp Gain +3% / Fragment Gain +2% (20 levels), 11 Flurry stamina /
cooldown, 12 Max Stamina +4 / Stamina Mod Gain +1, 13 Strength Skill Buff,
15 Agility Skill Buff, 17-22 legendary rows, 26 Damage +2% / Armor Pen +3
(epic). The wiki's cost column is shifted near the end of the table, and it
lists the Flat Damage + Super Crit row (stage 9) as rare while the game shows
epic, so read costs in game. `arch_optimizer.py` now reports, per split, the
mean deepest stage, the share of runs that enter a stage past `MAX_FLOOR`
(a new highest stage) and the deepest stage seen; `search --target reach`
ranks by that share. At 39 points the general splits almost never pass stage
9 (11/0/13/0/15: 0.0%, 12/2/9/0/16: 0.8% of runs). A push split, 12/24/0/0/3
(102 damage, stamina 252), enters stage 10 in 94% of runs (mean 10.8, deepest
13 in 4,000 runs) at about half the rare per minute (0.089). The highest
stage is kept for good, so a few runs on the push split, then a respec back,
unlock stage 10-12 rows.

### Level 41, Stage 11 (2026-12-17): new breakpoint and the stage 10-13 rows

Profile read 2026-12-17 (owner screenshots): level 41, highest stage 11, live
split 2/5/9/0/25; Armor Pen 25, Crit 25, Max Stamina 19, Flat Damage +2 20,
Enrage 11, epic Flat Damage + Super Crit 11, Exp/Fragment Gain (row 21) 6,
Flurry (row 22) 1. Armor Pen, Crit and Flat Damage +2 levels are inferred
(the panel damage 101, pen 43 and crit 61.25% fit them); `check` matches the
panel exactly. The panel showed Atk Speed 2/sec, probably a speed mod active
at the time; the profile keeps the base 1/sec.

The damage breakpoint is now **110**: rare T1 (440 HP) dies in 4 hits instead
of 5. Str 7 gives 111 (Str 6: 109). 20,000 runs each:

| Build | Damage | Rare/min | Common/min | Epic/min | XP/min |
|---|---|---|---|---|---|
| 2/5/9/0/25 (live) | 101 | 0.1979 | 0.2709 | 0.0698 | 16.17 |
| **7/2/14/0/18** | 111 | 0.2322 | 0.3229 | 0.0810 | 16.08 |
| 7/0/20/0/14 | 111 | 0.2496 | 0.3625 | 0.0756 | 14.23 |
| 7/0/25/0/9 (rare best) | 111 | 0.2594 | 0.3865 | 0.0692 | 12.65 |
| 6/4/6/0/25 (epic best) | 109 | 0.2002 | 0.2652 | 0.0823 | 19.12 |

7/2/14/0/18 is +17% rare and +16% epic for the same XP: a no-regret move.

One more level of each row, at 7/2/14/0/18:

| Row (cost) | Rare | Epic | XP | Note |
|---|---|---|---|---|
| Strength Skill Buff (100 common) | +0.3% | +0.5% | +0.4% | each level adds 0.2 flat per Str point; at 5 levels Str 5 reaches 115 and frees 2 points |
| Exp Gain / Fragment Gain (14.93 epic) | 0 to +4% | 0 to +5% | +1.8% | fragment drops round to 0.001, so gain comes in steps: 0 at levels 7-8, +4% by 10, +16% by 20 |
| Max Stamina +4 / Sta Mod Gain (25 epic) | -1.1% | +4.0% | 0 | deeper runs: epic up, rare and common down |
| Flat Damage + Super Crit (26.01 epic) | +0.4% | +0.8% | +0.4% | |
| Max Stamina +2 (63.90 rare) | -0.2% | +1.4% | 0 | |
| Enrage (44.58 rare) | 0 | +0.5% | 0 | |
| Flurry (9 epic) | 0 | +0.4% | 0 | noise |

With the Strength Skill Buff at 5: 5/2/14/0/20 gives rare 0.2429, epic
0.0880, XP 16.91 (+5% rare, +9% epic on 7/2/14/0/18); 5/0/18/0/18 gives rare
0.2574, epic 0.0840. Order: Strength Skill Buff to 5 (commons have no other
use), then epic into Exp/Fragment Gain (row 21) for the long-run multiplier,
Max Stamina +4 only when epic is the target; rare into nothing urgent
(Max Stamina +2 and Enrage are near zero for rare).

**Ability cooldowns are not reset between runs** (owner, in game,
2026-12-17). The engine starts every run with Enrage, Flurry and Quake ready
(`core/skills.py`, cooldowns start at 0), which gives each run a free opening
cast, and a Quake always on the first floor. `arch_optimizer.py` now starts
each run at a random point in every cooldown (an approximation of cooldowns
carried over from the previous run; `--abilities-ready` restores the engine's
behaviour). Results before 2026-12-17 used ready abilities and overrate them.
At 7/2/14/0/18 (20,000 runs):

| Abilities | Ready at run start (old) | Random phase (game) |
|---|---|---|
| none | rare 0.2011, epic 0.0607 | rare 0.2006, epic 0.0608 |
| all three | rare 0.2322, epic 0.0810 | rare 0.2167, epic 0.0732 |
| value of the three | +15% rare, +33% epic | +8% rare, +20% epic |

With the random phase the level 41 ranking holds: 7/2/14/0/18 rare 0.2167,
epic 0.0732 against the live 2/5/9/0/25 at 0.1841 and 0.0625. Strength
Skill Buff 5 with 5/2/14/0/20: rare 0.2263, epic 0.0788. Row 21 to 10: +4%
rare, +5% epic. Enrage 0 -> 11 is +0.9% rare, 11 -> 15 nothing. Flurry 1 -> 10
and Max Stamina +4 move rare -0.7% and epic +7% / +5% (deeper runs).

**Epic: Flat Damage + Super Crit (row 20) vs Exp/Fragment Gain (row 21)**
(2026-12-17, random cooldown phase, 8,000 runs per split, best split per
step re-chosen with the respec). Costs grow x1.2 per level (row 20: 6.05 at
level 3, 26.01 at 11; row 21: 14.93 at 6). Score = relative rare + relative
epic against 7/2/14/0/18 (rare 0.2166, epic 0.0735):

| Path | Epic spent | Split | Rare | Epic | Score per 100 epic |
|---|---|---|---|---|---|
| row 20 -> 12 | 26 | 6/2/16/0/17 | +3.6% | +0.3% | 15 |
| row 20 -> 13 | 57 | 5/2/16/0/18 | +5.2% | +3.6% | 15 |
| row 20 -> 14 | 95 | 4/2/18/0/17 | +8.5% | +5.3% | 15 |
| row 20 -> 15 | 140 | 3/2/18/0/18 | +9.9% | +9.2% | 14 |
| row 21 -> 8 | 33 | 7/2/17/0/15 | +4.1% | +0.3% | 13 (+XP 0%) |
| row 21 -> 10 | 80 | 7/2/14/0/18 | +4.0% | +4.8% | 11 (+XP 7%) |
| row 21 -> 12 | 148 | 7/2/13/0/19 | +5.6% | +7.6% | 9 (+XP 13%) |

Each row 20 level adds ~2 damage, the same as one Strength point at the 110
breakpoint, so its value is the freed stat point moved into Perception and
Luck; that ends once Strength is near 2-3. Row 21 levels 7, 9 and 11 add
only XP (fragment rounding steps), so buy it in pairs. Order: row 20 to
about 15, then row 21.

### Level 42, Stage 14 (2026-12-18): dirt polychrome, epic card

Profile read 2026-12-18: level 42, highest stage 14, split 14/25/0/0/3
(inferred from the panel: loot mod 0.65%, speed mod 5.6%, stamina 265),
Max Stamina row 20, epic Flat Damage + Super Crit 14, Exp/Fragment Gain 7,
Strength Skill Buff 3; cards dirt polychrome, common and rare gilded, epic
owned. `check` matches the panel (damage 148, stamina 265, pen 25, crit
37.25%, crit damage 2.50x, fragment gain 1.40x). Random cooldown phase.

Stage 15 (Agility Skill Buff) per run, 40,000 runs each: 4/38/0/0/0 1.44%
(the best), 3/39/0/0/0 1.05%, 5/37/0/0/0 0.92%, 10/32/0/0/0 0.96%, live
14/25/0/0/3 0.30%. Perception (armor pen against 50-armor Legendary blocks)
and Intellect did not help in a coarse grid (Str 0-30, Agi 10-42, Per 0-25,
Int 0/5/10). About 70 runs on average for one success.

Farming (20,000 runs): the damage breakpoint (110, rare T1 in 4 hits) now
needs only Str 3 (112; Str 2 gives 109).

| Build | Rare/min | Common/min | Epic/min | XP/min |
|---|---|---|---|---|
| 3/0/24/0/15 (rare best) | 0.2739 | 0.3986 | 0.0885 | 14.59 |
| **3/2/18/0/19** | 0.2490 | 0.3468 | 0.0961 | 16.50 |
| 3/4/16/0/19 | 0.2388 | 0.3226 | 0.0989 | 16.99 |
| 4/6/17/0/15 (epic best) | 0.2376 | 0.3185 | 0.1029 | 16.49 |

Epic Flat Damage + Super Crit past 14 no longer frees Strength (Str is at
the breakpoint minimum of 3); see the epic order above.

### Level 44, Stage 15 (2026-12-20, first `arch_read` profile)

Profile from the live `arch_read` (complete, 0 failures; `check` matches all
25 popup values with Axolotl rank 7). The Agility Skill Buff is maxed: each
Agility point now gives 10 stamina (popup 170 at Agi 2), which changes the
push completely. 20,000 runs (farm) and 4,000 runs (reach):

| Build | Rare/min | Common/min | Epic/min | XP/min |
|---|---|---|---|---|
| 3/2/18/0/21 (live) | 0.3325 | 0.3891 | 0.1628 | 22.95 |
| **4/0/23/0/17** (rare) | 0.3819 | 0.4535 | 0.1646 | 21.66 |
| 4/1/22/0/17 | 0.3681 | 0.4274 | 0.1672 | 22.09 |
| 4/4/23/0/13 (epic) | 0.3483 | 0.3958 | 0.1715 | 21.28 |

Stage reach per run (new highest stage; 17, 18 and 20 unlock legendary rows):

| Build | >=16 | >=17 | >=18 | >=19 | >=20 |
|---|---|---|---|---|---|
| 3/2/18/0/21 (live) | 0% | 0% | 0% | 0% | 0% |
| **6/38/0/0/0** | 100% | 98.1% | 89.0% | 43.6% | 6.9% |
| 10/34/0/0/0 | 100% | 97.5% | 86.1% | 37.4% | 5.9% |
| 16/28/0/0/0 | 99.8% | 94.1% | 67.4% | 19.2% | 1.7% |

### Legendary fragments and the legendary rows (2026-12-20)

Owner asked to include legendary fragments in the split, epic weighted
slightly over rare. Legendary fragments drop only past stage 12, so a split
that earns them is a deep split: 12/15/6/0/11 gives legendary 0.031/min but
rare 0.194 and epic 0.133, against the farm split's rare 0.336-0.382 and epic
0.165-0.178 (legendary ~0). One legendary costs about 4.5 rare + 1.4 epic of
farming.

Costs (wiki Archaeology/Costs, raw, read 2026-12-20; level L costs
base x 1.2^L, checked against the game for rows 20 and 21 to the cent):
Exp Gain/Max Stamina 7 legendary, Armor Pen %/Ability Cooldown 9, Crit Dmg/Super
Crit Dmg 12, Quake 15, Perception Skill Buff 150 rare, Intellect Skill Buff
125 epic, Damage/Armor Pen 6 mythic.

Five levels of each legendary row (4,000 runs, about 1.5% noise; farm split
0/3/21/0/20 / deep 12/15/6/0/11): Exp Gain/Max Stamina rare -2%, epic +1%,
XP +13-15%; Armor Pen %/Ability Cooldown ~0; Crit Dmg/Super Crit Dmg +1-2%;
Quake rare +2%, epic +4%. Epic rows for comparison: Exp/Fragment Gain 14->16
(141 epic) +3% rare, +3% epic; Flat Damage + Super Crit 16->19 (235 epic)
+1% rare, +3.5% epic.

Verdict: do not farm legendary; push only to unlock stages (push runs bring
some legendary). Spend legendary on Exp Gain/Max Stamina, then Quake.
Split with epic weighted 1.25x rare (20,000 runs): 4/0/23/0/17 (rare 0.382,
epic 0.165) still leads; 4/4/23/0/13 (0.348, 0.171) when saving epic.

### How Reliable the Simulations Are (measured 2026-12-09)

`variance.py`: 20 independent batches of 5,000 runs per build.

| Build | Rare/min | Batch sd (5k runs) | One real day |
| --- | --- | --- | --- |
| 9/6/9/6 | 0.04516 | 0.4% | 65.1 +- 0.7 rare |
| 8/6/8/8 | 0.04736 | 0.3% | 68.2 +- 0.7 rare |
| 8/6/15/1 | 0.04752 | 0.3% | 68.4 +- 0.8 rare |

- Sampling noise is small: a 20,000-run figure is within about 0.2%. The 5%
  gap between 9/6/9/6 and 8/6/8/8 is about 25 standard errors (real); the
  0.3% gap between the two top builds is a tie.
- The search's first pass (60 runs per build, about 3-4% noise) can misorder
  builds on the flat top plateau, but those are all within about 1% of each
  other, and the top 40 were re-run with 3,000 runs.
- A real day (about 620 runs) varies by only about 1% in rare fragments. The
  large randomness is the idol pick (Minos 5 at 130-285 rare, 10th-90th
  percentile).
- Not measured: model error. The engine reproduces the stats panel, but block
  spawns, mods, abilities and crosshairs (manual taps are not modelled) are
  the optimizer author's reconstruction. Check it by comparing the predicted
  ~68 rare/day with the real count over 24 hours.

### Fragment Upgrades (simulated 2026-12-08)

Packages priced from the in-game next-level costs (x1.2 per level), 28 points
re-split for each (Str 8-14, grid over Agi/Per/Luck); script
`~/scratch/arch/sim/frag_upg.py`. Common income at the best build is about
134/day; rare about 61/day.

| Package | Cost | Rare/min | vs none | Best split (Str/Agi/Per/Luck) |
| --- | --- | --- | --- | --- |
| none | - | 0.0422 | - | 11/6/7/4 |
| Flat Damage +1 x3 (22 -> 25) | 100.5 common | 0.0444 | +5.2% | 9/6/7/6 |
| Armor Penetration +3 | 20.3 common | 0.0422 | 0% | 11/6/7/4 |
| Crit Chance/Damage +6 | 59.3 common | 0.0430 | +1.9% | 11/7/7/3 |
| Exp Gain +5 | 114.7 common | 0.0422 | 0% (XP +8%) | 11/6/7/4 |
| Flat 3 + Pen 3 + Crit 6 | 180 common | 0.0451 | +6.9% | 9/8/7/4 |
| Loot Mod Gain +3 | 16.4 rare | 0.0433 | +2.6% (payback 10.4 d) | 11/6/7/4 |
| Flat Damage +2 x3 (4 -> 7) | 22.6 rare | 0.0457 | +8.2% (payback 4.5 d) | 8/7/7/6 |
| Max Stamina +2 | 22.7 rare | 0.0426 | +0.8% (payback 44 d) | 11/6/7/4 |

- Commons do not compete with Minos: buy Flat Damage to 25 first (it frees
  two Strength points for Luck, still 57 damage), then Crit. Armor
  Penetration gains nothing until it reaches a block's armor (Rare 12, Epic
  25). Exp Gain only adds XP.
- Rare upgrades delay Minos: even the best one (Flat Damage +2) needs 4.5
  days to repay its cost, longer than Minos 5 takes (about 3.3 days). Buy it
  right after Minos 5; skip Loot Mod Gain and Max Stamina for now.

### Archaeology Gem Upgrades (simulated 2026-12-08)

Same engine, 28 points re-split for each case (Str 11 or 14, grid over
Agi/Per/Luck), 8,000 runs per finalist. Gem cost = sum of floor(base x
1.05^n), max 1,000 per level (bases 300 stamina, 400 exp, 500 fragments).
Gem income at the time: about 520/day (bot gem stats, 24 h).

| Gem upgrades bought | Gems | Rare/min | vs none |
| --- | --- | --- | --- |
| none | 0 | 0.0422 | - |
| Fragment Gain 1 / 5 / 10 / 25 | 500 / 2,761 / 6,285 / 20,782 | 0.0427 / 0.0454 / 0.0481 / 0.0583 | +1% / +7% / +14% / +38% |
| Max Stamina 5 / 10 / 32 | 1,656 / 3,770 / 21,305 | 0.0435 / 0.0446 / 0.0502 | +3% / +6% / +19% |
| Exp Gain 5 / 25 | 2,210 / 18,208 | 0.0422 | 0% (XP +20% / +100%) |
| Fragment 10 + Stamina 10 | 10,055 | 0.0513 | +21% |

Per gem, Fragment Gain is the best Archaeology buy (about +0.25% rare income
per 100 gems), then Max Stamina (+0.15%); Exp Gain adds no fragments. For
Minos alone they do not pay: Minos 5 is about 3.3 days at the best build, and
Fragment Gain 10 (12 days of gem income) would shorten it by under half a
day. Keep gems on Construct and gilds; buy these later as the guides advise
(after the Plat Strat), and hold the banked seconds until right after.

## Pausing (Banked Seconds)

- Gem Spending Guide (Archaeology row): buy Archaeology gem upgrades in the
  order Fragments, Stamina, Experience, and "**Make sure you PAUSE your
  Archaeology ticks** when buying the gem upgrades. Gild all of your
  Archaeology cards before you use your ticks". In other words, keep the
  banked seconds unspent until the multipliers that make them worth more are
  bought, then spend them.
- The Archaeology Guide's gem advice: do not spend gems on Archaeology at the
  start. Wait until the Plat Strat (platinized statues, near the end of World
  2), and spend gems in the order Block Bonker skill, gild Archaeology cards,
  gem upgrades, Avada Keda- skill.
- "Pause after Minos 5" (owner's report of community advice; not on the wiki
  pages read). **Inference** on why: before Minos 5, banked seconds buy the
  gem-cap unlock that gates "Items in Chests x13" and other gem upgrades, so
  spend them now. After it, the next Archaeology goals (Dionysus, maxing
  upgrades) are worth more once cards are gilded and the fragment gem upgrades
  are bought, so bank the seconds until then. The Founder supply drop's banked
  seconds scale with Highest Stage, and the guide advises a "Full Luck, Full
  Strength, rest Agility" push after each power-up to raise it.

### Verdict for this account (2026-12-08)

- The game never goes offline on the saturn emulator, so live Archaeology
  already runs one attack per second all day; seconds bank only while the game
  is closed (the in-game help: "While you're offline you bank one attack per
  second"). The bot does not buy the lootbug "Archaeology Banked Seconds"
  buff. The bank (6,822 s) only waits for the Digsite play (normal) or rabbit
  (fast) button; it is not spent on its own (count unchanged across the visit).
- Banking only moves the same attacks to a later time, so it pays only if
  each attack will be worth clearly more later. The one big multiplier now is
  the respec above (x1.96 rare per attack): **respec first, then spend the
  bank**. At the best build the bank is worth about 4.8 rare, 10.5 common and
  400 XP, about 2.3 rare crafts or 2.7 hours of farming toward Minos.
- After the respec, per-attack value grows only slowly (a level takes about
  9 hours at 3.6 XP/min; single upgrades add under 1%), so spending now beats
  saving until Minos 5. Save the bank instead before a known large step: the
  Fragment Gain gem upgrade (+2% fragments, +0.05% loot mod per level, from
  500 gems; currently 0/25 and not in the owner's gem plan), gilding
  Archaeology cards, or a later respec at a new breakpoint.

### Before Spending a Saved Bank (simulated 2026-12-11)

Engine, build 27/0/6/0/0 with the third ability, 20,000 runs each (rare /
common / epic / XP per minute; base 0.0594 / 0.1158 / 0.00099 / 5.43):

| Change | Gems | Rare | Common | Epic | XP |
| --- | --- | --- | --- | --- | --- |
| Fragment Gain gem 5 levels | ~2,760 | +7% | +7% | +9% | 0 |
| Fragment Gain gem 10 levels | ~6,290 | +15% | +15% | +17% | 0 |
| Stamina gem 10 levels | ~3,770 | +2% | -8% | x4.7 | +4% |
| Exp gem 10 levels | ~5,030 | 0 | 0 | 0 | +38% |
| Axolotl quest skin, rank 0 | 4,000 | 0 | 0 | +9% | 0 |
| Axolotl rank 5 / 10 | + quest | +14% / +28% | +14% / +29% | +25% / +42% | 0 |

- Order before spending: third ability (1.5 epic), the rare fragment rows
  held back until after Minos 5 (Flat Damage +2 moves the dirt one-shot
  point, so re-run the search after it), Fragment Gain gem levels, then a
  re-run for the next goal and a respec, then spend.
- Stamina gem levels reach deeper stages: little for rare, but epic x4.7,
  so they matter once epic fragments are the goal.
- Axolotl: the engine shows no rare or common gain at rank 0 (the fragment
  multiplier rises 1.24 to 1.28, apparently lost to rounding of drops). The
  quest "Gain Relic Chests" needs 250 XP per rank; relic chests come mainly
  from Freebie packs (32% each, about 29 packs a day here, so about 9 a day).
  **Inference:** at one XP per chest a rank takes about 4 weeks; unverified.
- Owner 2026-12-11: buy the Axolotl quest skin early anyway. Quest XP only
  counts once the skin is owned, ranks are permanent, and event relic
  chests can add to the Freebie rate while the main Archaeology spending
  waits weeks. Agreed: the gem cost is the only cost, and the clock is what
  matters.
- Banked seconds also arrive without going offline (owner observation
  2026-12-11). **Inference:** Founder supply drops (the bot collects them;
  wiki: they include banked seconds scaling with Highest Stage) or lootbug
  rewards; not checked which.
- Gem costs: floor(base x 1.05^n), bases 300 / 400 / 500; owner's gem plan
  puts Construct first.

## Reading the Game Automatically (workflow `arch_read`, 2026-12-20)

Owner 2026-12-20: "Add the automation in game. It is something I have run
manually so many times it is worth it. Don't have it scheduled. Have it run on
demand." Built in `features/archaeology.py` (text: `core/mono_text.py`), PR
`arch-read`.

**How to run it.** Dashboard -> Workflows -> "Archaeology: read stats" -> the
Run button (or `/api/command` `wf_run:arch_read`). Its `triggers` list is empty
(run only on demand, whatever its Auto switch says) and `enabled_default`
false. It takes the action lock like every workflow and waits while
"Pause after current" is on. Expected 10-20 s (not timed live yet).

**What it does** (every tap after a template check of the current frame; an
unknown screen ends the read and closes the menus):

1. mine -> main menu (450,1508) -> Archaeology tile (167,700); the page opens
   on its Upgrades tab (if the list does not show, it taps the Upgrades tab
   label, never Digsite, Idols or the locked tab). If the stats popup is
   already open (the game keeps it open between visits, and nothing else on
   the page works under it), it is read at once and closed with its icon
   (2026-12-30);
2. stats popup: the coloured-blocks icon at (147,155) (owner 2026-12-20), read
   all 25 values, then the same icon again to close it;
3. drags the Upgrades list to the top ("Stat Points: N" at y 235), reads the
   unspent points and the five stat values (boxes between the "-" and "+"
   buttons, which are never tapped);
4. drags down 650 px at a time, reading every whole row: description (to
   identify the row), the level box "level/max", the card colour (blue gem
   row / brown fragment row); stops at the first "Highest Stage N To Unlock"
   row (rows unlock in list order);
5. main menu -> Cards tile (167,550) -> drags to the "Archaeology" section and
   reads the four cards by their frame (silver 1, gold 2, rainbow 3); never
   taps a card, Card Odds or Combine;
6. the shared X back to the mine.

Drags run at x 860, right of the rows and cards (x 80-820), so a drag that
degraded into a tap would hit nothing.

**What it saves**: `temp/archaeology/latest.json` and
`temp/archaeology/arch_<time>.json`: `popup` (Archaeology level, highest
stage, damage, stamina, armour penetration, every chance and multiplier as
shown; `popup_text` the raw strings), `split` (Str/Agi/Per/Int/Luck),
`stat_points_unspent`, `rows` (text, effect line, level, max, engine row),
`locked_stages`, `engine_upgrades` (engine row -> level), `assumed_max`,
`tentative_rows`, `cards` (card name -> level 1-3, for each card in the section
that was named by its art, 15 on 2026-12-26; `cards_named_by_art` is true, and
a file without that field has positional, unreliable names), `fragments`
(common, rare, epic, legendary and the four second-row slots), `failed` and
`complete`.
Anything that did not read is listed in `failed` and left out (never zero);
`complete` is true only when nothing failed.
Cards are the exception since 2026-12-30 (owner: "the read of basic stats
should still update even when reading cards errors. Use last good for cards"):
what did not read on the Cards page is listed in `card_failed`, `cards` then
holds the previous read's cards with this read's named cards on top, and
`cards_read_at` names the read the rest came from. Such a read is still
`complete`. A card the game has newly added is in no earlier read, so it is
missing from `cards` until its template is cut (`tools/cut_arch_cards.py`), and
the optimizer understates the build meanwhile; `card_failed` is the sign.

**Hidden rows.** Maxed rows are not drawn (row 9 Flat Damage +1 since
2026-12-13). On 2026-12-20 only rows 3, 4, 5, 20, 21, 22 and 23 were on screen;
rows 8-18, 25 and 26 were not. A row the account has unlocked (by highest
stage) that is not on screen is counted as its cap and listed in
`assumed_max`; while any row on screen is unidentified nothing is inferred from absence (those rows fail instead). With that, the engine matched the popup exactly on damage 118,
max stamina 170, armour penetration 61, crit 50.25% / 2.01x, super crit 5.60%,
exp gain 1.92x and every mod chance and gain; so rows 18 (Enrage, was 11/15
on 2026-12-18), 25 (was 3/5) and 26 (stage 15) are maxed, as far as those
stats tell. Rows not seen yet are matched by a loose pattern and marked in
`tentative_rows`; a row whose text matches nothing is listed as
"unidentified" with its text and level box, to be added to `ROWS` in
`features/archaeology.py`.

**`assumed_max` is an inference, not a reading, and row 39 is the first case
where the game contradicts it** (2026-12-26 20:08, the first read with PR #190's
row names live). That read carried 30 rows in `engine_upgrades` against 4 at
19:45, 21 rows in `assumed_max` against none, and 3 failures against 28 (two
popup OCR slips, `'Dltra Crit Chance'` and `'Hltra Crit Damage'`, plus
`upgrade row 20 not read`). Among the 21 is row 39, "Ability Insta Chance
+0.3% / Max Stamina +4", at 20/20 - and the stats popup disagrees: instacharge
3.90% is 13 levels, while max stamina 463 is reproduced exactly only with row 39
at 3, and 13 overshoots it by 68. One of three things is wrong: the engine's
effect for that row, the "unlocked but not on screen means maxed" inference for
it, or which row supplies the instacharge. None is resolved. Nothing buys row
39, so the bot is unaffected. Fixing the row naming did not make the inference
true; it removed what had been suppressing a wrong answer, so read
`complete: true` as "nothing failed", never as ground truth.

**This reaches `--from-game`, which is the trap** (CodeRabbit on PR #202).
`profile_from_game` builds `UPGRADES` from `engine_upgrades`, and
`engine_upgrades` contains the assumed levels as well as the read ones - it does
not distinguish them. `apply_profile` merges, so rows the read missed keep their
hand-set value, but row 39 is *in* the read at 20 and therefore overwrites the
calibrated 3. Any `--from-game` run on a read taken **between 2026-12-26 20:08
and the panel-strip hotfix of 2026-12-27** thus simulates instacharge and max
stamina at level 20, and `check` reports the stamina mismatch against the popup
rather than the exact match the hand-set profile gives. The figures in this file's optimization sections were computed
with the hand-set profile.

**Row 39 specifically is resolved, and the workaround is now wrong.** The
`--set 39=3` advice above held only while the reader could not see the row. It
could not because the panel colour strips lost it (see the hotfix of the same
day); since that fix the reader reports **row 39 at 3/20 directly**, which the
first clean read confirmed (2026-12-27 00:51:38, 32 rows, `tentative_rows`
empty). So `engine_upgrades` now carries the read value and `--set 39=3` is
redundant - and would be actively misleading the day the row is actually
bought, because it would pin a stale level that happens to match today.

**It is retired only for reads taken after that hotfix.** `profile_from_game`
loads `engine_upgrades` from whatever file it is given with **no freshness
check** (`tools/arch_optimizer.py:156-157`); only `--game-cards` refuses an
older read, and only for card levels. So a `--from-game` run against a read
saved between 20:08 and the hotfix still carries row 39 at 20 and still needs
`--set 39=3`. Check the read's `read_at` before trusting the row, or simply
take a fresh read - which is cheap now that `arch_read` no longer destroys
`latest.json` when it fails.

**The general caution still stands**, and is the part to keep: `engine_upgrades`
does not distinguish a level that was *read* from one inferred by
`assumed_max`, and that read still assumes 21 rows. Any `--from-game` figure
depends on those 21 inferences being right, and the row 39 episode is what
happens when one of them is not.

**The popup can be read mid-ability, and then two of its values are inflated.**
The 19:45 and 20:08 reads of 2026-12-26 differ in exactly three popup values:
damage 342 -> 453 (x1.325), crit damage 3.01 -> 4.96 (+1.95) and current
stamina. Max stamina, armour penetration, crit chance, every mod chance and
gain and both crosshair values are identical. Nothing was bought between them,
so the difference is an ability that was running when the second popup was
captured (row 18 is Enrage, damage and cooldown). Calibrating against a read
taken mid-ability therefore shows damage and crit damage as mismatches and
nothing else; the 20 of 22 exact match recorded above comes from the 19:45
read, which was taken with nothing active. Before concluding the engine is
wrong, check whether only those two moved.

**Rows from stage 17 on** (PR `arch-read-legendary`, 2026-12-20). The wiki's
Ascension 0 table (oldid 35056) gives the unlocks. Rows 28-31 were read in
game after stage 20 (live frames 2026-12-20 13:55; their cards read as
fragment cards) and now match their exact text, not tentative; the stage-20
read needed new glyphs ("Q", "b" and the stat-box "4", branch
`arch-glyphs-4qb`). The unseen rows 33, 35 and 36 are still matched by
keywords because the in-game wording is unknown, an
unknown glyph ("?") counting as any one character as long as at least 60% of
each keyword and 70% of the description read. The card colour is not checked
(legendary, rare and mythic fragment rows have not been seen, and a blue card
would otherwise pass for a gem row). Several loose matches are narrowed by the
level box's max; a box max that contradicts the match leaves the row
unidentified. An exact text whose level box max differs from the row's cap
is left unidentified too.

| Stage | Description (in game for 28-31, else wiki) | Engine row | Cap | Keywords (in order) |
|---|---|---|---|---|
| 17 | Archaeology Exp Gain +5%, Maximum Stamina +1% | 28 | 15 | exact text |
| 18 | Armor Penetration +2%, Ability Cooldowns -1s | 29 | 10 | exact text |
| 20 | Crit Damage +2%, Super Crit Damage +2% | 30 | 20 | exact text |
| 20 | Quake Attacks +1, Quake Cooldown -2s | 31 | 10 | exact text |
| 22 | Perception Skill Buff: Mod Chance +0.01%, Armor Pen +1 (rare per wiki) | 33 | 5 | `perception` |
| 24 | Intellect Skill Buff: Exp Gain +1%, Mod Chance +0.01% (epic per wiki) | 35 | 5 | `intellect` |
| 26 | Damage +2%, Armor Penetration +3 (mythic per wiki) | 36 | 20 | `damage`, `armorpen` |

Rows 21, 22 and 23 (stages 10, 11, 12) count as maxed when they are missing
too (2026-12-23, after row 23 maxed). Row 20's unlock stage is unknown, so a
read that misses it still fails.

Like the older rows they count as 0 below their stage and as maxed when
unlocked but not on screen (only while every row on screen was identified).
A row that matches nothing (or too little of it read) is listed in `failed`
as "unidentified row" with its text and level box, and blocks that inference.

**Frames for new glyphs.** New descriptions can use characters the glyph set
lacks, which read as "?" (the stage-20 read lacked "Q", "b" and the stat-box
"4"). Whenever a read has a failure
or any "?" (even in a row that was still identified), it saves the frames it
read (popup, list top, each list step, cards) to
`temp/archaeology/frames/<time>/` with `read.json` (the rows and texts read,
the failures, and `panels`: the panel tops and card kind of every frame), and
records the folder in `frames_dir`. Only the newest 3 sets are kept. To extend
the glyph set from one of them:

1. In `read.json`, find the row (its `text` shows "?" where a glyph is
   missing) and, under `panels`, the frame and `top` of its panel. Look at the
   frame to get the exact text of each line and the level box.
2. Cut it (one `--lines` argument per line: the description lines, then the
   effect line):
   `uv run python tools/cut_arch_glyphs.py --frame temp/archaeology/frames/<time>/list_04.png --panel 1020 --lines "Quake Attacks +1," "Quake Cooldown -2s" "+0/0s > +1/-2s" --box 0/10`.
   It saves only glyphs not already covered, then reads that row and every
   label back (exit code 1 on any mismatch).
3. Copy the frame to `tests/data/archaeology/`, add the row to `LABELS` in
   `tools/cut_arch_glyphs.py` (`_panel(top, lines, box)`), replace the row's
   `keys` in `features/archaeology.py` `ROWS` with its exact `text` (spaces
   removed), and add it to the reader tests.

**Then**: `python3 tools/arch_optimizer.py --from-game check` (`--from-game-path FILE` for another read; or `search`,
`compare`) takes ARCH_LEVEL, MAX_FLOOR, UPGRADES, CARDS and CURRENT from the
file (rows 28-31, 33, 35 and 36 included; `LATE_ROWS` names them and the
notes list those read above 0); AXOLOTL stays hand-set. `check` prints every popup value beside the
engine's and marks mismatches, and suggests an AXOLOTL rank when only the
fragment gain is off. On the 2026-12-20 frames only fragment gain differed
(game 2.55x, engine 2.49x): it fits AXOLOTL 7, not the profile's 6.

**Unverified until the first live run**: the popup closing with a second tap
on its icon (the recording shows it open, then closed, not the tap); that a
drag at x 860 scrolls both lists; the scroll distances and the 0.7 s settle;
whether the Cards page needs any drag (it opened mid-list in the recording);
how an unowned Archaeology card looks (read as "not recognised", not 0).
Glyph templates: `images/workflows/archaeology/glyphs/` (small: popup and
header, large: rows, boxes, stats), cut by `tools/cut_arch_glyphs.py` from
labelled lines of the recorded frames; frames the cut did not use read back
exactly in the tests. A character never seen (e.g. a letter only a future row
uses) reads "?" and fails that value.

## Level 45: Legendary Now the Cheap Currency (2026-12-21)

The `arch_read` run at 20:14 read level 45, highest stage 20, and split 2/7/24/0/12. Its stock was rare 738, epic 33.76 and legendary 5.96. Upgrades changed since level 44: gem rows 3/4/5 at 5/2/5, row 20 at 19, row 21 at 15, rows 22/23 at 2/3, and row 28 (Exp Gain / Max Stamina) at 1. The epic card misread as "not recognised" (PR #131 fixes this). The engine matched every popup value. Each split below was run 3000 times (scripts `~/scratch/arch/sim/run45.py`, `run45b.py`).

| Split | Rare/min | Epic/min | Legendary/min | XP/min | Note |
|---|---|---|---|---|---|
| 2/0/25/0/18 | 0.396 | 0.194 | 0.0010 | 24.3 | most epic |
| 2/0/26/0/17 | 0.406 | 0.190 | 0.0009 | 23.9 | most rare + 1.25 x epic |
| 2/7/24/0/12 | 0.328 | 0.175 | 0.0120 | 24.4 | current |
| 2/9/14/0/20 | 0.274 | 0.161 | 0.0270 | 31.5 | middle |
| 12/12/8/0/13 | 0.229 | 0.153 | 0.0356 | 37.9 | recommended |
| 12/15/4/0/14 | 0.198 | 0.136 | 0.0381 | 41.5 | most legendary |

What changed is the cost of the next level:
- Epic rows: row 20 costs about 3.5 x 1.2^19 = 111 epic and row 21 about 77 epic.
- Row 28: 7 x 1.2^1 = 8.4 legendary for +5% Exp and +1% stamina.

The legendary splits return about 1 legendary for each epic given up (12/12/8/0/13 against 2/7/24/0/12: -0.022 epic/min, +0.024 legendary/min) and much more XP (deeper stages). Rare is in surplus. It is saved for the stage-22 Perception buff, and stage 22 is out of reach: the best push split (12/33/0/0/0) reaches 20 in 54% of runs, 21 in 3.7%, and 22 in 0.03-0.07%. The earlier advice "do not farm legendary" (level 44) no longer holds. Per 24 is still a wasted step (2/4/14/0/25 gains legendary and XP over 2/7/24/0/12, but gives less rare, 0.305 against 0.328, and less epic).

## Level 47: Perception Buff Maxed, Low Perception Wins (2026-12-23)

The `arch_read` run at 13:37 read level 47, highest stage 23, split 12/14/10/0/11, and rare 38.66, epic 34.77, legendary 8.11, mythic 0.18. Changed since level 45: gem rows 3/4/5 at 6/2/6, row 20 at 21, row 21 at 16, row 28 at 3, row 31 (Quake) at 5, row 33 (Perception Skill Buff) at 5/5, epic card 3.

Reading notes:
- Row 23 (Max Stamina +4 / Stamina Mod Gain +1) is maxed and hidden. Only level 5 fits Max Stamina 321 and Stamina Mod Gain +8. The first reads reported "upgrade row 23 not read"; rows 21-23 now count as maxed when they are missing above their unlock stage (10, 11, 12), like the older rows.
- Fragment Gain 2.34x fits Axolotl rank 8 (was 7).
- The popup shows Enrage values while Enrage runs: damage 237 and crit 4.37x are the engine's `enraged_damage` and `enraged_crit_dmg_mult` (166 and 2.42x without). `check` reports these as mismatches.
- With these three points every popup value matches.

Per minute; 7,500 runs each, except 10,000 for 20/24/0/0/3 and 3,000 for 2/0/25/0/20 and 11/1/10/0/25 (scripts `~/scratch/arch/sim/run47.py`, `chk47.py`):

| Split | Rare | Epic | Legendary | Mythic | XP | Note |
|---|---|---|---|---|---|---|
| 12/14/10/0/11 | 0.252 | 0.200 | 0.052 | 0.0001 | 46.5 | current |
| 20/1/3/0/23 | 0.276 | 0.216 | 0.057 | 0.0003 | 62.1 | recommended |
| 20/2/2/0/23 | 0.259 | 0.207 | 0.056 | 0.0005 | 63.6 | slightly more XP |
| 11/1/10/0/25 | 0.330 | 0.244 | 0.051 | 0.0000 | 51.5 | more epic |
| 2/0/25/0/20 | 0.422 | 0.260 | 0.018 | 0.0000 | 31.7 | most epic and rare |
| 20/24/0/0/3 | 0.169 | 0.149 | 0.047 | 0.0036 | 57.1 | push: 24 in 0.44% of runs |

Three more levels of one row at 20/2/2/0/23 (differences of about 1% are noise):
- Row 28 Exp Gain / Max Stamina: 44 legendary, XP +7.4%, legendary +1.9%.
- Row 31 Quake: 136 legendary, legendary +5.0%, XP +3.5%, epic +3.0%.
- Row 21 Exp / Fragment Gain: 336 epic, about +4% on epic, rare and XP, legendary +5.3%.
- Row 20 Flat Damage / Super Crit: 586 epic, about +1%.
- Rows 29 and 30: 1% or less.
- Row 35 (Intellect buff, stage 24) does nothing while Int is 0, so pushing to 24 has no payoff yet.

## Level 48, Stage 24: Block Bonker and the Mythic Era (2026-12-24)

The `arch_read` run at 12:09 read level 48 (1 stat point unspent), highest
stage 24, split 20/1/3/0/23, and rare 92.14, epic 50.34, legendary 11.95,
mythic 1.10. Row 21 is at 18/20, row 28 at 8/15, row 22 at 5/10. Row 35
(Intellect Skill Buff, 125 epic) is on screen now that stage 24 is reached;
rows for stages 26, 28, 30 and 32 show as locked.

**Block Bonker (skill tree, main game).** The popup showed damage 253, max
stamina 244 and Speed Mod Gain 25 where the engine said 204, 197 and 10. These
are the engine's externals 12, 13 and 14, "Block Bonker": damage and max
stamina +1% per level **per highest stage** (24 -> +24% each) and Speed Mod
Gain +15 flat per level. Level 1 in each node reproduces all three values
exactly. They are hand-set in `tools/arch_optimizer.py` (`BLOCK_BONKER`),
because no screen the bot reads shows them. Note the feedback loop: a deeper
highest stage raises damage and stamina, which reaches deeper still.

**"Arch Ability" misc card** (engine external 20, `ARCH_ABILITY_CARD`):
ability cooldowns -3%, -6%, -10% at card level 1, 2, 3. Owned **Gilded** =
-6% (owner screenshot 2026-12-24).

**The card row stopped matching the reader (fixed 2026-12-26, see below).** The Archaeology section of the
Cards page held 6 cards on 2026-12-23 and 7 on 2026-12-24. Tapped in game
(owner screenshots 2026-12-24), the row reads left to right:

| Position | Card | Level | Badge |
|---|---|---|---|
| 1 | Dirt Tier 1 | Polychrome (3) | I |
| 2 | Dirt Tier 2 | Gilded (2) | II |
| 3 | Common Tier 1 | Polychrome (3) | I |
| 4 | Common Tier 2 (the new one) | Gilded (2) | II |
| 5 | Rare Tier 1 | Polychrome (3) | I |
| 6 | Epic Tier 1 | Gilded (2) | I |
| 7 | Legendary Tier 1 | Gilded (2) | I |

Gilded is -20% block health and +20% exp/loot for that block, Polychrome
-35%/+35% (card popup, matching the engine's `get_card_bonuses`). The card's
badge is its **tier**, not its level; the level is the frame (gold = gilded,
rainbow = polychrome).

The -35%/+35% is the **base**. Upgrade row 41, "Polychrome Archaeology Card
Bonus +15%", was bought on 2026-12-26 for 10,000 common, and the owner's
tooltip then read -50%/+50% - exactly the engine's `0.35 + u('F41')`. So every
polychrome card is worth 50% on this account, and `tools/arch_optimizer.py`
carries `41: 1`. A profile that leaves row 41 at 0 undervalues all seven
rainbow cards.

At that time `features/archaeology.py` mapped positions 1-4 to dirt1, com1,
rare1 and epic1, which was wrong for three of the four. Since 2026-12-26 (PR
#198) `read_cards` names each card by its art. `tools/arch_optimizer.py` still
uses the hand-set `CARDS` unless `--game-cards` is passed, and it refuses reads
saved before that change.

Per minute, 7,500 runs per split (scripts `~/scratch/arch/sim/run48.py`,
`fin48.py`; all 48 points spent):

| Split | Rare | Epic | Legendary | Mythic | XP | Reaches 24 | 26 |
|---|---|---|---|---|---|---|---|
| 20/1/3/0/23 (was current) | 0.359 | 0.280 | 0.126 | 0.0121 | 127 | 13% | 1.9% |
| 19/6/0/0/23 (recommended) | 0.347 | 0.252 | 0.121 | 0.0191 | 143 | 58% | 18% |
| 19/12/3/0/14 (mythic) | 0.357 | 0.253 | 0.123 | 0.0216 | 134 | 80% | 24% |
| 20/14/2/0/12 (mythic + reach) | 0.344 | 0.233 | 0.114 | 0.0207 | 133 | 88% | 33% |
| 8/8/8/0/24 | 0.378 | 0.303 | 0.139 | 0.0156 | 119 | 15% | 1.4% |
| 6/2/16/0/24 (epic + legendary) | 0.475 | 0.347 | 0.136 | 0.0024 | 92 | 0.1% | 0% |
| 4/0/24/0/20 (most rare) | 0.499 | 0.325 | 0.099 | 0.0000 | 64 | 0% | 0% |
| 19/29/0/0/0 (push) | 0.313 | 0.179 | 0.091 | 0.0185 | 122 | 100% | 89% |

Mythic is the new scarce currency (row 36 at stage 26 costs mythic) and only
deep runs produce it. Strength is worth much more than it was: the Block
Bonker damage node multiplies the flat damage Strength gives, so the splits
that reach deep now also farm well.

Three more levels of one row at 19/6/0/0/23 (1% is noise):
- Gem row 5 Fragment Gain (670 gems): +4.5 to +6% on every fragment.
- Gem row 4 Exp Gain (441 gems): XP +6.2%.
- Row 28 Exp Gain / Max Stamina (30.10 legendary): XP +6.2%, mythic +3%.
- Row 21 Exp / Fragment Gain (133 epic): epic and legendary +4.5%, mythic +5.6%.
- Row 20 Flat Damage (161 epic): rare +2.8%, mythic +4.9%.
- Row 31 Quake (37.32 legendary): rare +3.1%, mythic +4.2%.
- Gem row 3 Max Stamina (402 gems): mythic +5.4%, reaches 26 in 25% (from 18%).
- Rows 29 and 30: 1% or less.
- Row 35 Intellect Skill Buff (125 epic): **negative**. At Int 0 it does
  nothing, and the points Int needs cost more elsewhere.

## Level 50, Stage 27: the Damage/Armor Pen Row Changes the Build (2026-12-25)

`arch_read` 2026-12-25 07:50: level 50, **highest stage 27**, split
20/2/3/0/25 (all 50 points spent), damage 275, armor pen 55, max stamina 271,
Exp Gain 2.87x, Fragment Gain 2.06x. Fragments common 124, rare 72.37,
epic 144, legendary 43.04, mythic 0.29. Gems on hand: 6.

New since level 48: stage 26 unlocked **row 36 "Damage +2%, Armor
Penetration +3"** (cap 20), bought to 3/20 (+6% damage, +9 pen) for about
21.8 mythic. The engine reproduces every popup value exactly with the
hand-set externals unchanged (Axolotl 8, Block Bonker 12/13/14 at 1, Arch
Ability misc card gilded) - only atk speed mismatches, again a Speed Mod buff
running during the read.

### Splits (per minute, 6,000-12,000 runs each, 50 points)

| Split | Rare | Epic | Leg | Mythic | XP | >=26 | >=28 | >=30 |
|---|---|---|---|---|---|---|---|---|
| 20/2/3/0/25 (current) | 0.446 | 0.314 | 0.152 | 0.0259 | 174 | 27% | 3.2% | 0.1% |
| 18/5/2/0/25 | 0.466 | 0.298 | 0.148 | 0.0292 | 183 | 57% | 12.6% | 0.9% |
| **18/8/1/0/23 (recommended)** | 0.456 | 0.289 | 0.146 | 0.0303 | 184 | 76% | 22.9% | 1.9% |
| 18/7/0/0/25 | 0.462 | 0.282 | 0.141 | 0.0293 | 188 | 77% | 25.9% | 2.7% |
| 17/10/1/0/22 | 0.449 | 0.283 | 0.143 | 0.0304 | 182 | 84% | 27.9% | 2.4% |
| 4/1/21/0/24 (max rare/epic) | 0.545 | 0.410 | 0.165 | 0.0045 | 106 | 0% | 0% | 0% |
| 4/6/16/0/24 (max legendary) | 0.490 | 0.388 | 0.177 | 0.0191 | 129 | 1% | 0% | 0% |
| 18/26/0/0/6 (push) | 0.359 | 0.240 | 0.114 | 0.0270 | 166 | 100% | 85.3% | 16.7% |
| **18/32/0/0/0 (deepest push)** | 0.326 | 0.226 | 0.105 | 0.0251 | 157 | 100% | 93.1% | 21.7% |

Strength keeps rising in value: it feeds flat damage, the Block Bonker damage
multiplier and now row 36's damage multiplier and +3 pen per level, while
Perception's only remaining edge is Fragment Gain and the maxed Perception
buff's +7 pen. Perception past 3 now costs more than it returns on everything
except pure rare/epic farming.

**Recommendation: 18/8/1/0/23.** Against the current 20/2/3/0/25 it is
rare +2%, epic -8%, legendary -4%, **mythic +17%**, XP +6%, and it reaches
stage 28 in 23% of runs instead of 3%. The epic loss is the price; mythic is
now the binding currency because row 36 is the best upgrade in the game for
this account, and epic has only one cheap row left to buy.

### Upgrade order (next-level costs read off the 2026-12-25 frames)

Three levels of each at 18/7/0/0/25, 12,000 runs, 1% is noise:

| Row | Next 3 levels cost | Effect of 3 levels |
|---|---|---|
| 22 Flurry Stamina/Cooldown | **68 epic** | mythic +2.5%, >=28 +6pp |
| 29 Armor Pen %/Ability Cooldown | **33 legendary** | rare +0.9%, epic +1.0%, mythic +0.9% |
| 30 Crit Dmg/Super Crit Dmg | **44 legendary** | epic +0.9%, mythic +2.0% |
| 36 Damage/Armor Pen | **38 mythic** | rare +2.2%, epic +2.5%, leg +2.3%, mythic +5.1%, XP +2.7% |
| 31 Quake | 196 legendary | everything +2.1-3.5% |
| 28 Exp Gain/Max Stamina | 158 legendary | XP +5.6%, mythic +2.5% |
| 21 Exp/Fragment Gain (1 level left) | 160 epic | XP +0.4%, maxes the row |
| 20 Flat Damage/Super Crit | 703 epic | everything +1.3-3.0% |
| 35 Intellect Skill Buff | 125 epic | nothing at Int 0, and the Int points lose more elsewhere |
| gem 3 Max Stamina | 1,330 gems | mythic +3.2%, >=28 25.5% -> 35.0% |
| gem 4 Archaeology Exp Gain | 1,690 gems | XP +5.5% |
| gem 5 Fragment Gain | 2,113 gems | rare +4.4%, epic +4.9%, leg +4.9%, mythic +5.8% |

Per day of that currency's income (at 18/8/1/0/23: 656 rare, 416 epic, 210
legendary, 43 mythic per day), the order is:

1. **Row 22 Flurry to 8/10** - 68 epic, about four hours of epic, for +2.5%
   mythic. By far the cheapest upgrade on the board.
2. **Rows 29 and 30 to 3** - 77 legendary together, about nine hours, for
   roughly +1% on everything and +3% mythic.
3. **Row 36 with every mythic fragment.** 38 mythic buys three levels and
   lifts every rate 2-5%. No other mythic sink comes close (below).
4. **Row 31 Quake to 10/10** - 196 legendary, about a day, everything +2.4%.
5. **Row 28** if levels (XP) are the goal: 158 legendary for +5.6% XP.
6. **Row 21's last level**, then row 20 with whatever epic is left.
7. Gems: only 6 are on hand, so this is a plan, not a purchase. When gems
   arrive, row 3 (Max Stamina) is the cheapest and the only one that moves
   depth; row 5 (Fragment Gain) is the best per gem for fragments; row 4 is
   XP only.

### Is a High-Stamina Unlock Period Worth It?

The three locked rows read "Highest Stage 28 / 30 / 32 To Unlock". Per the
wiki's cost tables they are, in order: Super Crit Chance +0.35% / Ultra Crit
Chance +1% (mythic, base 10 displayed), Exp Mod Gain +0.10x / Exp Mod Chance
+0.10% (mythic, base 15) and Ability Instacharge +0.30% / Maximum Stamina +4
(mythic, base 20), each capped at 20.

What they are worth, simulated at 18/7/0/0/25:

| Row | Levels | Cost | Effect |
|---|---|---|---|
| 37 (stage 28) | 10 | 259 mythic | rare +1.1%, epic +1.6%, mythic +3.4% |
| 38 (stage 30) | 10 | 389 mythic | XP +7.5%, nothing else |
| 39 (stage 32) | 3 | 73 mythic | mythic +4.3%, >=28 25.5% -> 38.5% |

Against row 36 at 38 mythic for +5.1% mythic and +2.2-2.7% on everything
else, **none of them is where mythic should go.** Row 39 would be the good
one, and stage 32 is out of reach: in 12,000 simulated runs the deepest build
touched stage 32 once.

**But the push is still worth a short stint, for a different reason.** The
Block Bonker skill multiplies damage and max stamina by
`1 + 0.01 x highest_stage`, so every point of *record* stage is a permanent
+1% to both, for free. Raising the record from 27 to 30 is worth:

| Record stage | Rare | Epic | Mythic | XP | >=28 |
|---|---|---|---|---|---|
| 27 (now) | 0.456 | 0.289 | 0.0302 | 185 | 22.3% |
| 28 | 0.458 | 0.290 | 0.0309 | 185 | 26.6% |
| 30 | 0.462 | 0.292 | 0.0314 | 187 | 31.5% |
| 32 | 0.464 | 0.294 | 0.0321 | 188 | 37.4% |

So 27 -> 30 is about +1.3% rare, +3.8% mythic and +1.2% XP forever, plus the
stage-28 and stage-30 rows unlocked.

**How long the stint costs.** At 18/32/0/0/0 a run takes about 6.2 minutes and
reaches stage 30 in 21.7% of runs, so the record falls in about five runs -
**half an hour**. Stage 28 does not need a stint at all: the recommended
18/8/1/0/23 hits it in 23% of runs, so it arrives within the first hour of
normal farming. Stage 32 is not worth waiting for; revisit it after row 36 is
deep and the Block Bonker nodes are levelled.

Verdict: **spend about half an hour on 18/32/0/0/0, bank stage 30, then respec
to 18/8/1/0/23 and farm.** Do not buy rows 37 or 38 with the mythic; they stay
unlocked and worthless until row 36 is much deeper.

## Level 60, Stage 44: Farming and Depth Are Different Questions (2026-12-26)

Owner 2026-12-26: "Calculate new best splits given new best level and upgrades.
Find both best farming split and best deep level split (presumably how much
strength vs agi for the latter)."

Profile from the `arch_read` job at 09:53 (level 60, highest stage 44, max
stamina 626, damage 364, armor pen 92, split 18/16/1/0/25, 0 unspent;
fragments common 5567, rare 4032, epic 2321, legendary 318, mythic 8.34).

### Calibrating the profile

The tool's hand-set upgrade table was still the level-42 one, so the first
`check` mismatched 13 of 22 popup values. One hypothesis fixed all of them:
**every row the Upgrades list does not show is maxed**, because the game hides
a maxed row. With the five rows the reader identified (gem 3/4/5 at 23/6/12,
row 30 at 19/20, row 36 at 15/20) and everything else at its cap, three levels
remained, and the popup pins each of them:

| popup value | fixes |
| --- | --- |
| Super Crit Chance 11.90% (= 0.35% x 34) | row 20 at 25 and row 37 at 9 |
| Exp Mod Gain 3.20x, Exp Mod Chance 5.50% | row 38 at 2 |
| Ability Instacharge 0.90% (= 0.3% x 3) | row 39 at 3 |

That leaves **21 of 22 popup values exact**. The exception is Atk Speed (game
2/sec, engine `atk_spd` hard-coded 1.0): a display convention, not a model
error - see the income check below.

The seven rows the reader could not name are engine rows **37** (Super Crit
Chance +0.35% / Ultra Crit Chance +1%, 9/20) and **41-45**, all 0/1:
Polychrome Archaeology Card Bonus +15%, Fragment Gain 1.25x, Stamina Mod Gain
+2, All Mod Chances +1.50%, and **Exp Gain 2.00x / All Stat Point Caps +5**.

### The engine against measured income

Independent of the popup: the engine gives the current split 0.327
legendary/min (19.6/h) and 0.082 mythic/min (4.94/h). The rates differenced
out of the bot's own `apply_*.json` balance history overnight were **19.6/h
legendary and 5.5/h mythic**. A simulator fed by screen-read upgrade levels
and a differenced sequence of balances agree to 1% and 10% - which is also
what retires the Atk Speed worry, since halving the hit rate would halve the
income.

### Farming (20,000 runs each, per hour)

| Split | Legendary | Mythic | Rare | Epic | Mean stage | XP/min |
| --- | --- | --- | --- | --- | --- | --- |
| current 18/16/1/0/25 | 19.6 | 4.94 | 37.6 | 28.3 | 40.4 | 441 |
| **best legendary 4/7/24/0/25** | **32.2** | 5.06 | 52.0 | 46.6 | 32.6 | 286 |
| **best mythic 12/7/16/0/25** | 28.7 | **5.70** | 51.6 | 39.6 | 35.0 | 346 |
| compromise 12/5/18/0/25 | 30.4 | 5.57 | 51.1 | 42.2 | 34.2 | 335 |
| best depth 13/22/0/0/25 | 17.4 | 4.54 | 33.1 | 26.1 | 40.9 | 415 |

**The deep split is the worst fragment farmer of the five, including for the
deep-tier fragments.** Fragments per minute is blocks broken x fragment gain,
and depth rewards neither: Perception multiplies fragment gain and Luck drives
the loot mods, while going deeper buys harder blocks that break more slowly.
Legendary blocks appear from stage 12; what is needed is killing them quickly,
not finding them deeper.

### Depth (20,000 runs each)

| Split | Mean stage | Runs past 44 | Deepest seen |
| --- | --- | --- | --- |
| **best depth 13/22/0/0/25** | **40.92** | 0.01% | 45 |
| current 18/16/1/0/25 | 40.40 | 0.01% | 45 |

Strength against Agility for depth: about **13 Str to 22 Agi, Luck capped at
25, Perception and Intellect at zero**. The ridge is broad - 12/23 to 15/20 is
within noise - and past Agi 23 the extra stamina stops paying for the lost
damage.

The current split is already a depth split and within 1.3% of the best one,
and no split meaningfully breaks stage 44: the best does it in 2 runs out of
20,000, exactly like the current one. **Depth is no longer respec-limited, it
is damage-limited**, and the damage is row 36 - which costs mythic. That is
the argument for 12/7/16/0/25 over 4/7/24/0/25 while row 36 is the target: it
is the best mythic split and still +46% legendary, so it feeds both of the
plan's remaining buys.

### The card list, re-read 2026-12-26 (and why the first answer was wrong)

Everything above was computed against a profile carrying **7 cards**. The game
actually shows **15**, and the 8 missing ones were silently treated as absent.
Read from an agent-job capture of the Cards page, the frame colour giving the
level and three `tap_seen` taps giving the names:

| Position | Card | Level | | Position | Card | Level |
| --- | --- | --- | --- | --- | --- | --- |
| 1-3 | Dirt I, II, III | 3, 3, 3 | | 10-11 | Epic I, II | 3, 1 |
| 4-6 | Common I, II, III | 3, 2, 2 | | 12-13 | Legendary I, II | 3, 1 |
| 7-9 | Rare I, II, III | 3, 1, 1 | | 14-15 | Mythic I, II | 2, 1 |

**The groups are uneven** - Dirt, Common and Rare have three tiers, Epic,
Legendary and Mythic only two - so a position does not give a name and the row
must be re-read rather than counted. The taps that pinned it: position 12
"Polychrome Tier 1 Legendary Arch Card", 13 "Standard Tier 2 Legendary", 15
"Standard Tier 2 Mythic". The colour reader (`archaeology.card_level`) agreed
with all three.

Row 41 "Polychrome Archaeology Card Bonus +15%" was bought the same day for
10,000 common. The engine models it exactly: `poly_bonus = 0.35 + u('F41')`
(`core/player.py:270`), so a polychrome card goes from -35%/+35% to
**-50%/+50% health/loot**, which is what the game's tooltip then showed. Its
payout lands on the tiers whose cards are already polychrome: +9.9% rare and
+6.0% common against +1.4% legendary, because the Epic II, Legendary II and
Mythic cards are still standard or gilded.

**What the missing cards cost the analysis.** With the true set (20,000 runs):

| Split | Mythic/h | Legendary/h | Mean stage | Runs past 44 |
| --- | --- | --- | --- | --- |
| 12/7/18/0/25 | 9.42 | 41.0 | 38.06 | 0% |
| **12/4/21/0/25** (best farm) | **9.49** | **44.1** | 36.77 | 0% |
| **16/21/0/0/25** (best depth) | 6.01 | 27.0 | **44.01** | **27.3%** |
| 14/23/0/0/25 | 5.85 | 26.3 | 44.04 | 28.6% |

The earlier conclusion that **"depth is damage-limited and a respec will not
break stage 44" was wrong**: with the Mythic cards and a polychrome Legendary
Tier 1 (1,950 HP -> 975) in the model, the best depth split passes stage 44 in
more than a quarter of runs - about 40 minutes to the **first** record past
44, and no longer than that.

**That rate is for one record, not a stream of them.** 27.3% is the chance of
passing stage 44; once a run has banked 45, only a run past 45 is a record,
and the column above is a distribution with a thin tail. The measured stint
bears this out and is the honest shape: 44 -> 47 in about 50 minutes, three
records in quick succession and then nothing, because each record moves the
bar it has to clear. Read the percentage as "the next record is near", never
as a per-hour yield. 6.2 million
simulated digs at +-0.2% could not find that; three taps on a game screen
did, in about 90 seconds. **Precision on a stale profile buys nothing.**

### The four mega upgrades: one per fragment tier (read 2026-12-26)

The owner spotted the pattern; the costs confirm it. Every fragment tier has
exactly **one cap-1 upgrade**, and the common one is already bought.

| Row | Effect | Cost | Tier | Held 18:01 | Short by |
| --- | --- | --- | --- | --- | --- |
| 41 | Polychrome Card Bonus +15% | 10,000 | common | 136 | **bought** |
| 42 | Fragment Gain 1.25x | 9,000 | rare | 7,510 | 1,490 |
| 43 | Stamina Mod Gain +2 | 8,000 | epic | 4,828 | 3,172 |
| 44 | All Mod Chances +1.50% | 7,000 | legendary | 1,739 | 5,261 |
| 45 | Exp Gain 2.00x, **All Stat Point Caps +5** | 5,000 | mythic | 121 | 4,879 |

Three things follow.

**There is nothing to choose.** The tiers do not convert, so each row is
bought when its own currency reaches the number and never competes with the
others. "Buy the mega, then everything else to Idols" is the whole policy.

**Row 44 is the first cap-1 legendary purchase.** Legendary's other sink is
row 30, and that is maxed at 20/20 - which is why 1,739 legendary had piled
up against no purchase. That was an open question earlier today and this
answers it.

**Row 45 invalidates every split in this document.** All Stat Point Caps +5
takes Luck's cap from 25 to 30, and every split here was computed against
25 - including the Luck-25 result that the whole analysis turns on. Re-run
the optimizer before writing a plan after that purchase: since PR #190
`profile_from_game` reads row 45 and raises `CAP` itself, so a rerun on a
fresh read picks the new bounds up without being told.
Mythic is also the slowest tier (9.49/h on the farming split), so there is
plenty of warning.

Each banked stage is also worth +1% damage and +1% max stamina permanently
through the Block Bonker nodes, so the record is a multiplier on everything
after it, not a trophy.

### Cost of the search, and a cheaper recipe

The full grid of 60 points is 413,986 splits. Measured cost per simulated dig
is 1.9 ms (shallow build) to 3.4 ms (stage-40 build) - cost is blocks broken.

| Phase | Digs | Wall (5 jobs) |
| --- | --- | --- |
| first pass, 15 runs/split | 6.21 M | 4,234 s |
| finalists, 446 builds x 3,000 runs | 1.34 M | included above |

Enumeration, not precision, is where the time goes, so the saving is in the
grid. `--step 2 --radius 2 --refine-runs 200` ran the same question in
**950 s, 4.5x faster**, and was checked against the exhaustive answer above:

- legendary, floor and reach: the **same winning build, to the same decimal**.
- mythic: it ranked 19/4/12/0/25 first and 12/7/16/0/25 third, a 0.5% spread;
  at 20,000 runs 12/7/16/0/25 is ahead (0.0950 against 0.0944). The mythic top
  is a flat plateau, so its ordering is noise-limited, not grid-limited.
- 19/4/12/0/25 never reached the exhaustive run's finalists at all: its 15-run
  prelim score dropped it. The funnel's 200-run middle pass shortlists better
  than an exhaustive pass at 15 runs, which is worth more than the enumeration
  it skips.

One trap found by review (CodeRabbit on PR #181): a coarse grid must include
each stat's cap endpoint. The caps are not all even, so stepping by 2 stops
Perception and Intellect at 24, every sampled stat is then even, and Luck -
which takes the remainder - can only be even too, silently excluding every
Luck-25 split. Those are all of the good ones. At the 175-point cap the grid
came out empty. Fixed in `_steps()`; the step-2 grid at 60 points went from
28,491 splits to 30,802, so the figures above (measured before the fix) are
for a strict subset of what it now searches.

A step-2 grid alone would also be wrong - the response surface has damage
breakpoints (a block dying in 4 hits instead of 5 is a 25% step, see level 34
and 36 above), and a coarse sample can straddle one. `--radius` is what buys
that back: it re-walks every split within R single-point moves of each leader
at full resolution. `--step` buys the speed; `--radius` buys back the
correctness it spent.

## Enacting a Plan in Game

Since 2026-12-25 the bot can set the stat split and buy the upgrade rows itself, from a plan written by whoever did the maths: [ARCH_PLAN.md](ARCH_PLAN.md) (`config/arch_plan.json`, the `arch_apply` workflow, `tools/arch_plan.py`). The numbers below are what such a plan should contain; that file is how it reaches the game.

## How to Re-run the Optimization

Since 2026-12-20 step 2 and 3 can be replaced by the `arch_read` workflow
and `--from-game` (section above). The in-game Stats export (`features/stats_export.py`, hourly; checked
2026-12-20, v2.2.64, 283 keys) has **no Archaeology data**: no Archaeology
level, highest stage, stat split, upgrade levels, cards or fragment balances.
`idols_array` and the pet quest/skin arrays are there, but their index for the
Axolotl rank is not mapped. Read the profile from the Archaeology screens
(Stats popup, skill page, Upgrades tab, cards).

Use this after level-ups, fragment upgrades, new cards or a damage change.
About 15 minutes; the tool is `tools/arch_optimizer.py`.

Since 2026-12-28 the search itself is one button: **Calculate**, in the
*Recalculate builds* card on the dashboard's Arch tab. It runs step 5's cheap
recipe on the read already saved, with the finalists at step 6's 20,000 runs,
and writes the two winners into `config/arch_builds.json`, where the tab's
two build buttons set them ([ARCH_PLAN.md](ARCH_PLAN.md), "The Archaeology
tab"). That takes about 40 minutes, not this section's 15: the last pass is
the long one. (Until 2026-12-29 the button left out `--step` and `--runs` and
so ran the exhaustive search, which does not finish in an evening.)

It does **not** read the game first and it does not compare its winner with
the split in use: a winner within 1% of that is a tie, so `compare` the two
before a respec. Press
*Read now* on the same tab and let it finish, or the search answers for
whatever profile was last saved. The tab refuses to start one on a read that
did not name every card, but it cannot tell a merely old read from a fresh
one - the card's read age is the thing to look at.

Do it by hand when the question is not one of those two targets, when the
profile needs a hand-set input changed (`AXOLOTL`, `BLOCK_BONKER`,
`ARCH_ABILITY_CARD`), or when the numbers themselves have to be read rather
than acted on.

1. **Engine.** Clone <https://github.com/lobogrande/IoM-Arch-Optimizer-Web>
   to `~/scratch/IoM-Arch-Optimizer-Web` (or pass `--engine` / set
   `ARCH_OPTIMIZER`). Pure Python, no install. Last used at commit 7de0f2d;
   after a `git pull`, re-check step 4.
2. **Read the game.** Do not pause the bot:
   `python3 tools/agent_job.py read arch_read --why "..."` queues the reader
   in the bot's own queue and lock, and it writes level, highest stage,
   upgrade rows and the stat split to `temp/archaeology/latest.json`.
   **Check that the job said `done` (exit 0) before trusting that file.** A
   failed job leaves the previous read in place and `--from-game` will load
   it without noticing, so the optimizer would run on an old profile; exit 3
   means the job is still queued (the owner is probably playing), so
   `agent_job.py wait <id>` and do not resubmit. Which read is in use is
   visible at both ends: `read_at` in the file, and the optimizer's own
   first lines, `profile from <path>` followed by
   `profile read <timestamp> (game): level N, highest stage N, current ...`.
   For something `arch_read` does not cover, ask for the screen itself:
   `python3 tools/agent_job.py look archaeology --tap idols --scroll
   --why "..."` (`--tap digsite | upgrades | idols | stats_popup`), then read
   the captures it prints. Both run while the bot keeps playing; a job waits
   out an owner pause rather than interrupting it. docs/AGENT_JOBS.md.
   The screens, if you are reading captures by hand (900x1600): bottom menu
   grid (450,1512) -> Archaeology (168,690) -> tabs at y 1400: Digsite x 236,
   Upgrades x 375, Idols x 525.
   - Digsite: small number left of "Stage:" = highest stage; small number
     left of the XP bar = Archaeology level; fragments in the header.
   - Upgrades tab, top: Stat Points left, Str/Agi/Per/Int/Luck. Scroll down:
     gem rows (x/level+4), Unlock New Ability, then the fragment rows.
     Flat Damage +1 (common) disappears once it is 25/25.
3. **Fill in what the read cannot see.** With `--from-game` the tool takes
   `ARCH_LEVEL`, `MAX_FLOOR`, `UPGRADES` and `CURRENT` from the file, so the
   profile block at the top of `tools/arch_optimizer.py` only has to carry
   the rest: `CARDS` (or pass `--game-cards` to use the read's levels; reads
   saved before 2026-12-26's change are refused), `AXOLOTL`, `BLOCK_BONKER` and `ARCH_ABILITY_CARD`.
   If you choose `--game-cards`, put it beside `--from-game` in **every** command
   below; a run without it uses the hand-set `CARDS` and says so in its notes. Without
   `--from-game` the whole block is hand-set, including `READ_ON`; that is
   the path to use when the owner sends screenshots instead.
4. **Check** `python3 tools/arch_optimizer.py --from-game check`: damage, max stamina,
   crit, fragment gain (1 + 4% per Perception) and exp gain must match the
   game's numbers. If fragment gain is off by a 3% step, set `AXOLOTL` (Axolotl skin rank, -1 = not owned); otherwise the pet-skin rows (6-7) are
   wrong. The tool prints the rank that would fit; a rank that is not a whole
   number (10.8 on 2026-12-29) means some other multiplier moved, and setting
   `AXOLOTL` to the nearest rank would hide it (open item in
   [DEVELOPMENT_NOTES.md](DEVELOPMENT_NOTES.md)); if damage differs, an upgrade row is wrong.
   The reader only names the rows the list still shows, so start from **every
   other unlocked row at its cap** - the game hides a maxed row - and then pin
   what is left with single popup values (Super Crit Chance is 0.35% per level
   of rows 20 and 37 together, Ability Instacharge 0.3% per level of row 39,
   Exp Mod Gain 0.1 per level of row 38). That reproduced all 21 comparable
   values at level 60 (2026-12-26); Atk Speed never matches (`atk_spd` is
   hard-coded 1.0 against the game's 2/sec) and is not a model error.
4b. **Do not price an upgrade row with `check`.** It is hard-coded to 2,000
   runs (`evaluate(CURRENT, 2000, 21, upg)`), which cannot separate a sub-1%
   move from sampling noise: a build order built on it was wrong on
   2026-12-28 (CodeRabbit on PR #262). To compare upgrade rows, call
   `evaluate(CURRENT, 20000, 21, upgrades)` directly with the row overridden,
   loading the module **by path from outside the repo checkout**: the bot's
   own `core` package shadows the engine's `core.player`, so any `sys.path`
   with the repo ahead of the engine fails with `No module named
   'core.player'`. A row that does not touch combat then returns
   bit-identical fragment rates, which is the check that the method is
   measuring the row and not a different sample.

5. **Search.** The cheap recipe, measured at level 60 against the exhaustive
   answer (same winners on three of four targets, see the 2026-12-26 section):

   ```text
   nice python3 tools/arch_optimizer.py --from-game search --jobs 5 \
       --step 2 --radius 2 --runs 15 --refine-runs 200 \
       --target legendary --target mythic --target floor
   ```

   Three passes: a step-2 grid at 15 runs, then every split within 2
   single-point moves of its leaders at 200 runs, then the finalists at 3,000.
   About 16 minutes at 60 points; the exhaustive `--step 1` equivalent took 71.
   `--target` repeats, and the first pass does not depend on it, so asking for
   farming and depth together costs one pass. Targets are
   `common|rare|epic|legendary|mythic|xp|floor|reach`; **legendary and mythic
   are the ones the rows past stage 20 cost**. Drop `--step`/`--radius` for an
   exhaustive pass when the answer has to be provably the best rather than
   within noise of it. Grid size at 60 points: 413,986 splits, which is where
   the time goes - about 2.4 ms per simulated dig, 1.9 ms for a shallow build
   and 3.4 ms for a stage-40 one.
6. **Confirm** the leaders and the current build at 20,000 runs:
   `python3 tools/arch_optimizer.py --from-game compare 27/0/6/0/0 8/6/10/0/8`. Builds
   are Str/Agi/Per/Int/Luck. `--set 8=3` tries an upgrade first (here the
   third ability).
   (`--from-game` goes before the command, not after it.)
7. **Read the result.** Check the `profile read ...` line first: it carries
   the timestamp of the read the run used, and anything older than step 2's
   job means that job did not land and the run is on a stale profile.
   Differences under about 1% are ties (section "How Reliable"). Look for breakpoints: one Strength point can move dirt from 2
   hits to 1 (Str 26 vs 27 on 2026-12-11), so check the neighbours of a
   winner and, after a respec, the in-game damage. Record the run in a
   dated "Re-run" section above and in the changelog.

## Level 67, Stage 57: Legendary III Moves the Deep Build (2026-12-29)

Two runs a day apart, and the second matters more than the first.

**2026-12-28 23:26, level 66, stage 57, 16 cards** (read 20:56). Cheap recipe,
880 s on 5 jobs, then seven builds at 20,000 runs:

| Build | mythic/min | mean stage | past 57 | xp/min |
| --- | --- | --- | --- | --- |
| `13/3/25/0/25` (in use) | 0.30505 | 45.67 | 0.00% | 790 |
| `21/5/15/0/25` | **0.31179** | 49.42 | 0.00% | 997 |
| `21/6/14/0/25` | 0.31052 | 49.81 | 0.00% | 1012 |
| `22/6/13/0/25` | 0.30878 | 49.99 | 0.00% | 1023 |
| `27/13/0/0/25` (depth build) | 0.23205 | 52.95 | 0.12% | 1132 |
| `31/15/0/0/20` | 0.22800 | 52.96 | 0.11% | 1112 |
| `29/15/1/1/20` | 0.23031 | 52.42 | 0.04% | 1125 |

Farming moved from all-Perception to `21/5/15/0/25` (+2.2% mythic, +3.8
stages, +26% xp; applied 2026-12-29 10:33 as `22/5/15/0/25` with the
remainder point): at stage 57 the damage to clear deeper stages earns more
than Perception's fragment gain. The three leaders are within 0.97% of each
other, a tie. The depth build did **not** move, and that is the lesson of the
run: the search's 3,000-run finalists had `31/15/0/0/20` at 0.267% past
stage 57 against 0.034%, eight times better, and at 20,000 runs it is 22 hits
against 24. A rare event cannot be ordered at 3,000 runs.

**2026-12-29 17:11, level 67, stage 57, 17 cards** (read 10:34 with `leg3: 2`
added by hand: the live reader had no template for the new card yet; rows 37
and 39 had also gone 16 -> 17 and 8 -> 12). The button's new command, 2,358 s
on 4 jobs, then seven builds at 20,000 runs:

| Build | mythic/min | mean stage | past 57 | xp/min |
| --- | --- | --- | --- | --- |
| `22/5/15/0/25` (in use) | 0.33631 | 50.57 | 0.00% | 1076 |
| `21/5/16/0/25` | 0.33866 | 50.37 | 0.00% | 1060 |
| `21/3/18/0/25` | 0.33768 | 49.59 | 0.00% | 1020 |
| `28/13/0/0/25` (depth build + 1) | 0.24298 | 54.22 | 2.20% | 1232 |
| `34/8/0/0/25` | **0.26554** | 54.72 | **5.27%** | 1351 |
| `33/9/0/0/25` | 0.26052 | 54.73 | 5.20% | 1326 |
| `31/11/0/0/25` | 0.25536 | 54.76 | 4.86% | 1297 |

- **One card took the depth tail from 0.12% to 2.2% on the same split**, and
  to 5.3% on the best one. Legendary III is the reason; nothing else that
  changed is that large. A search on a read without it answers a different
  question (see "A missing card is not a small error" in the notes).
- **The deep build is now `34/8/0/0/25`**: 1,054 hits in 20,000 against 440,
  which no noise explains, and it is also ahead on mythic, xp and mean stage.
  Strength over Agility: with the card's damage the build needs less crit to
  clear and more raw damage to go on.
- **Farming stays.** The best candidate is +0.7% over the split in use, a
  tie. The search does not know that, and would have written the candidate.
- Every fragment rate here is about 6% low (fragment gain x1.066 unexplained,
  open item in the notes); the order is unaffected.

## Level 65, Stage 53: Mythic Is the Only Currency Left (2026-12-28)

Read `arch_20261228_140816`: level 65, highest stage 53, max stamina 739,
fragment gain 2.67x, exp gain 3.15x, split 24/16/0/0/25 (the depth build).
Rows 42, 43 and 44 are now bought, so **row 45 is the last cap-1 mega
upgrade left**, and rows 41-44 are off the table.

**Run this on the 16-card profile or not at all.** This read first came back
with `card 12: not identified` - Epic III had appeared and no template matched
it (PR #262). A card missing from the read is treated as not owned, and on the
current split that understated the depth tail by about half: 1.15% of runs past
stage 53 against 2.25% with the card, epic/min 0.876 -> 0.938, mean stage
50.98 -> 51.22. The numbers below are all from the corrected profile.

### Depth, 3,000-run finalists then 20,000-run confirmation

| Split | Mean stage | >53 | Legendary/min | Mythic/min | XP/min |
| --- | --- | --- | --- | --- | --- |
| 27/13/0/0/25 | 51.37 | **3.37%** | 0.7780 | 0.2264 | 1089.8 |
| 24/16/0/0/25 (was current) | 51.23 | 2.19% | 0.7459 | 0.2151 | 1039.6 |

Same story as level 60: mean stage is nearly flat (0.14 apart) and the tail is
where the points go - 27/13 reaches past 53 half again as often. The depth
ridge has drifted on from 24/15 to **Str 27 / Agi 13**, Luck still pinned at
25, Perception and Intellect still zero.

### Farming (20,000 runs each, per minute)

| Split | Legendary | Mythic | Rare | Epic | XP | Mean stage |
| --- | --- | --- | --- | --- | --- | --- |
| 12/6/22/0/25 | **1.2178** | 0.2885 | 1.6418 | 1.6420 | 768 | 44.66 |
| 12/5/23/0/25 | 1.2106 | 0.2960 | 1.6973 | 1.6899 | 752 | 44.33 |
| **12/3/25/0/25** | 1.1769 | **0.3098** | 1.7989 | 1.7695 | 718 | 43.66 |
| 11/4/25/0/25 | 1.1607 | 0.3075 | 1.7791 | 1.7570 | 709 | 43.63 |
| 15/0/25/0/25 | 1.1318 | 0.3086 | 1.8095 | 1.7522 | 697 | 43.15 |
| 14/4/21/0/25 (the 2026-12-27 plan) | 1.1528 | 0.2844 | 1.6299 | 1.6245 | 755 | 44.25 |

Legendary and mythic **peak at different splits**, so there is a real choice:
12/6/22/0/25 for legendary, 12/3/25/0/25 for mythic, 3.4% and 6.9% apart
respectively.

**What settles it is that mythic is the only currency with anywhere to go.**
Every remaining fragment purchase - rows 37, 38, 39 and 45 - is mythic.
Legendary's rows are finished: row 30 is 20/20 and row 44 is bought, which is
why the balance hit 6,991 before row 44 took 7,000 of it. Surplus legendary
now only feeds Idols. So the plan takes the mythic peak, **12/3/25/0/25**, and
pays 3.4% of legendary for it.

### The build order, measured rather than argued

Each remaining row was simulated at its cap on 12/3/25/0/25, **20,000 runs
each** (`evaluate(CURRENT, 20000, 21, upgrades)` with the row overridden).
Do **not** use `check` for this: it is hard-coded to 2,000 runs, which is not
enough to separate a sub-1% move from noise, and the first version of this
table was wrong because of it (CodeRabbit on PR #262).

| Buy | Legendary | Mythic | XP | Verdict |
| --- | --- | --- | --- | --- |
| *(nothing)* | 1.17692 | 0.30983 | 717 | |
| **37 -> 20** | 1.21987 (+3.65%) | 0.31169 (+0.60%) | 734 (+2.3%) | first: helps without costing mythic |
| **45 -> 1** | 1.17692 (0.00%) | 0.30983 (0.00%) | **1434.9 (+100%)** | second: Exp 2.00x and all caps +5 |
| **39 -> 20** | 1.27197 (+8.08%) | 0.29139 (**-5.95%**) | 739 (+3.0%) | third: it would delay row 45 |
| **38 -> 20** | 1.17692 (0.00%) | 0.30983 (0.00%) | 758.8 (+5.8%) | last: XP only |

At 2,000 runs the same table read +1.0% mythic for row 37 and -4.9% for row
39. Ten times the runs moved both: **+0.60% and -5.95%**. The order survived
but one of the reasons did not.

- **Row 37's mythic gain is not distinguishable from zero.** +0.60% is inside
  the noise this document already treats as noise at 12,000 runs, and it
  halved when the runs went up tenfold, which is what a sampling artefact
  does. What is solid is the sign of the *other* rows: row 37 is the only buy
  that helps at all (legendary +3.65%, XP +2.3%) **without costing mythic**.
  It goes first because it is free in the currency that gates everything, not
  because it earns more of it.
- **Row 39 is a trap in this position**, and this one is real: -5.95% mythic
  at 20,000 runs, larger than at 2,000, not smaller. +8.08% legendary looks
  like the best row on the list, but longer runs change the block mix, and
  mythic is what buys row 45. Bought first it would delay the one upgrade
  that matters most, in exchange for more of the currency that has no sink.
- **Rows 38 and 45 return bit-identical fragment rates**, not merely close
  ones: 1.17692 and 0.30983 to five places. That is the method validating
  itself. The seed is fixed, so a row that does not touch combat produces the
  very same runs, and any difference elsewhere in the table is the row's
  effect rather than a different sample. It also means their 0.00% is exact,
  not rounded.
- **Row 45's measured rates are unchanged and that is misleading.** The caps
  only pay off after a re-optimisation: Luck's cap goes 25 -> 30 and every
  split in this file assumes 25. `profile_from_game` reads row 45 and raises
  `CAP` itself, so a re-run on a fresh read picks the new bounds up - but it
  has to actually be re-run, and the read has to have *seen* row 45. A read
  that fails on another row does not infer the hidden row 45 as maxed, so
  check the read's `failed` list and that `engine_upgrades["45"] == 1` before
  trusting a post-purchase re-run (CodeRabbit on PR #262).

One caveat the table cannot show: each row is measured against the **same
base**, not against the others bought in sequence. The ordering argument only
needs the signs, which are stable, but the percentages will not simply add.

Costs are estimated from the documented base cost and the 1.2x ladder
(37: ~1,382 from level 13; 45: 5,000; 39: ~3,535 from 6; 38: ~1,912 from 14),
roughly **11,800 mythic in total, about 26 days at 18.6/h**. The plan never
pays from these numbers - the game's buy button does - they only time the
accrual tick and reserve currency in plan order.

## Open Points

- Not checked in game: the two spend speeds (play vs rabbit), and whether live
  mining continues while the bank is spent.
- Re-optimize after level-ups and upgrades (respec is free; removing Agility
  drains the stamina it gave).

## Wiki Pages Read (2026-12-08, MediaWiki API, wikitext)

| Page | Used for |
| --- | --- |
| [Archaeology](https://shminer.miraheze.org/wiki/Archaeology) | Idol tables (Minos row), skills, upgrades, block stats, mods, banked seconds, XP formula, Idol Tokens |
| [Archaeology/Costs](https://shminer.miraheze.org/wiki/Archaeology/Costs) | Idol cost formula, fragment and gem upgrade cost parameters |
| [Archaeology/Stats](https://shminer.miraheze.org/wiki/Archaeology/Stats) | Block spawn shares by stage, boss stages, HP/armor multipliers from stage 100 |
| [Guides/Archaeology Guide](https://shminer.miraheze.org/wiki/Guides/Archaeology_Guide) | Strength/Luck/Agility builds by level, 1-hit-KO thresholds, Minos/Dionysus priority, gem spending order |
| [Guides/Gem Spending Guide](https://shminer.miraheze.org/wiki/Guides/Gem_Spending_Guide) | Minos 5 gates "Items in Chests x13"; "Floor 12 maximum in Arch"; pause ticks while buying gem upgrades |
| [Store](https://shminer.miraheze.org/wiki/Store) | Gem Upgrade cap sources (Minos +1 per level, up to +5) |
| [Pets](https://shminer.miraheze.org/wiki/Pets) | Whale pet (Minos quest), leveling by gems spent |
| [Lootbugs](https://shminer.miraheze.org/wiki/Lootbugs) | Archaeology Banked Seconds gem buff (600 for 25 gems) |
| [External Resources](https://shminer.miraheze.org/wiki/External_Resources) | Archaeology simulators |
| [IoM Arch Optimizer source](https://github.com/lobogrande/IoM-Arch-Optimizer-Web) (commit 7de0f2d, cloned 2026-12-08) | Combat engine for the build search; `public/GameMechanics.md` for idol cost and random idol pick |
