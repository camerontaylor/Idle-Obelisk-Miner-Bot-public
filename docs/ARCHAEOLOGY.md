# Archaeology: Minos Idol and Early Fragment Farming

Research notes for the Archaeology menu, focused on getting the **Minos** idol
to 5 (Gem Upgrade cap +5). The bot does not automate Archaeology; this file is
for the owner's manual play and for any future feature.

Source: the game wiki (<https://shminer.miraheze.org>), read 2026-12-08 via the
MediaWiki API (`action=parse&prop=wikitext`), pages listed at the end. Nothing
here is verified in game yet. Lines marked **inference** are conclusions drawn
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

### Idols To Unlock and Idol Cost

- Idol cost (Archaeology/Costs): `108 * (1.1 - n/3250)^n`, capped at 999
  fragments ("Idol fragment costs cap out at 999"). Rare tier unlock counts:
  Apollo -, Iris 10, Minos 25, Leto 50, Poseidon 85, Chione 250.
- **Inference:** "Idols To Unlock" is the number of idols already bought in
  that tier (Apollo, the first rare idol, has none). The wiki does not say
  whether `n` counts per tier or across all tiers. If per tier, with the
  formula above:

  | Rare idols bought | Cost of that idol | Cumulative |
  | --- | --- | --- |
  | 1 | 108 | 108 |
  | 10 | 249 | 1,704 |
  | 20 | 597 | 5,878 |
  | 25 | 905 | 9,740 |
  | 27+ | 999 (cap) | 11,721 at 27 |

  So about 9.7k rare fragments for 25 Apollo/Iris idols, then about 5k more
  for Minos 1-5 (~14.7k in total). Apollo (cap 500, Transmuter Bomb Multi
  +0.20x) and Iris (cap 100, Golden Floor Multi) are the only rare idols
  before Minos, so the first 25 are spent there. **Unverified:** the fragment
  units. Blocks list "0.01" fragments each while idols cost 108+, so the game
  may show fragments on a different scale. Check one real price in game.
- Idol Tokens give a random idol without raising idol costs (Rare 23%
  weight). They cannot be aimed at Minos.
- Holding the idol buy button keeps buying and speeds up.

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

## Open Points

- In game: base damage, crit damage, how armor is applied, and the
  fragment display scale (0.01 per block vs idol prices of 108+).
- Does "Idols To Unlock" (and `n` in the cost formula) count per tier?
- Where the pause control is in the menu, and the two spend speeds.
- Whale pet level 8: leveled by a chance per gem spent anywhere (Pets page;
  pet unlock price 2000, `lvlreq=40` in the infobox).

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
