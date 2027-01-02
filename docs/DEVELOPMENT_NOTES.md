# Development Notes

Working notes for future sessions: game facts verified on the emulator, wiki
references, the local early-game workflow setup, verification methods and open
items. Architecture and feature behavior are described in
[PROJECT_CONTEXT.md](PROJECT_CONTEXT.md); this file records what was learned
while building the crafting worker (retired 2026-12-30), the obelisk fight, floor trips, surplus-ore selling,
auto-prestige and the bomb rotation (2026-11-22 to 2026-11-23). The dated list
of changes is in [changelog.d/](changelog.d/README.md) and, before 2026-12-31, [CHANGELOG.md](CHANGELOG.md).

Retired 2026-12-30 (owner decision of that day; docs/SIMPLIFY_PLAN.md
section 6): the crafting worker, its bar/ore/sell/floor templates and its
settings are gone. What it owned and the bot still uses moved to
`features/screen_readers.py` (the pixel-font digit reader, now with
`images/screen_readers/digits/`, and the floor Auto toggle reader with
`images/screen_readers/floors/floor_button.png`); the floor Auto guard keeps
its settings as `FLOOR_AUTO_GUARD` and `FLOOR_AUTO_CHECK_INTERVAL_S` in the
registry's `operation` section. Notes below that describe its menus, rows and
fonts stay as game facts; its templates, floor trips, surplus-ore sale and
timing knobs no longer exist.

## Environment of the Reference Setup

| Item | Value |
| --- | --- |
| Emulator | BlueStacks 5.22 (`C:\Program Files\BlueStacks_nxt\`), instance `Pie64` ("BlueStacks App Player"), ADB `127.0.0.1:5555` (found by the port scan; checked 2026-11-29, earlier notes said 5556). Six instances are configured (`Pie64`, `Pie64_1/3/4/6/8`, ports 5555-5635). Game package `com.checkbox.minershminer`, activity `RunnerActivity`. |
| Resolution | 900 x 1600 portrait. At 1080 x 1920 every template fails and the bot reports "game not running". |
| Game language | English |
| Game version (wiki) | v2.2.51 |
| Python | Project `.venv` (system Python lacks Flask); run tests with `.venv/Scripts/python.exe` |

## Game Wiki

Main page: <https://shminer.miraheze.org/wiki/Obelisk_Miner_Wiki> (content
licence CC BY-NC-SA 4.0). Pages used so far:

| Page | Used for |
| --- | --- |
| [Guides/Platinize Statues](https://shminer.miraheze.org/wiki/Guides/Platinize_Statues) (oldid 32984, edited 2026-11-28) and [Construct](https://shminer.miraheze.org/wiki/Construct) (read 2026-12-18) | "Complete Resource Checklist" (verbatim): the World 2 bars of Platinize Statues 7-9 (Lapis 3.6e12, Quartz 3.19e12, Glacialite 2.85e12, Twinklestone 2.58e12, Sandcasium 3.18e12, Clamite 2.92e12, Thunderstone 2.66e12, Crabrock 2.48e12, Frostbite 3.47e12, Icebloom 3.33e12, Pinguinus 3.08e12) are the default `SELL_BAR_TARGETS`. Statue 9 also needs 1e16 Tin bars (World 1, out of scope). The per-statue split comes from the Construct page via a summary (not verbatim); the guide says 32.5k gems in one place and 31,500 in its checklist. |
| [Update:V2.2.61](https://shminer.miraheze.org/wiki/Update:V2.2.61) and the official [patch notes](https://idleobeliskminer.com/patchnotes/completionbreakdown) (read 2026-12-09) | The wiki stops at v2.2.61 (2026-11-29; new event system). v2.2.62 (official notes, 2026-12-06): completion point breakdown screen; Use Item / Fire Bomb must be pressed before holding works (the bot never holds them); event: snowball firing manual or auto (offline always auto), snowflake stats dropdown moved to the top, see-through event background option, event buddies follow in the fight menu, UI and FPS fixes. No bomb, drone, challenge, prestige, sell or floor changes. |
| [Lootbugs](https://shminer.miraheze.org/wiki/Lootbugs) (read 2026-12-03, v2.2.61, edited 2026-11-09) | Spawn every 20 game minutes; free reward plus paid gem buffs (15-35 gems); "Banked Lootbug Cap" = stored lootbugs (Lootbug Lanterns +25); seasonal skins incl. Christmas from event wave 40; Golden lootbugs give the gem buff free. Nothing on the bank counter UI (seen in game). |
| [Ores](https://shminer.miraheze.org/wiki/Ores) (oldid 36839) and [Floors](https://shminer.miraheze.org/wiki/Floors) (oldid 36838), read 2026-12-28 by a fetch agent | Ore modifiers of World 2 and 3 (as in `features/ore_map.py`), "World 3 Modifier: Game Speed is reduced by 30%" |
| [Floors](https://shminer.miraheze.org/wiki/Floors) | Ore pairs per floor, 80/20 and 50/50 split, clear requirement (World 1: floor x 5). Re-read 2026-12-03 (oldid 33246, v2.2.61): pairs for floors 1-72 copied into `features/ore_map.py`; zones Stone 1-8, Magma 9-18, Virtual 19-24, Space 25-30, Cloud 31-36, Atomic 37-42, Deepsea 43-48, Beach 49-54, Valley 55-60, Jungle 61-66, Volcano 67-72; bars are named like their ore. |
| [Ores](https://shminer.miraheze.org/wiki/Ores) (read 2026-12-03, v2.2.61) | World 2 ore modifiers: Lapis 43-44 super crit+ only, Quartz 43-46 damage -50%, Glacialite 45-48 bomb damage -75%, Twinklestone 47-48 health +200%. |
| [Workshop](https://shminer.miraheze.org/wiki/Workshop) and [Workshop/Costs](https://shminer.miraheze.org/wiki/Workshop/Costs) (read 2026-12-03, partly via a summary) | Row list and costs; Transmuter Bar Multi costs Beepboopium / Radion-73 / Cranium (summary, not verbatim). Used for the first target. |
| [Construct](https://shminer.miraheze.org/wiki/Construct) (read 2026-12-03, marked partly out of date) | Research: Deepsea Veins unlock = Atomic veins + Lapis + Quartz bars (game shows 7550 veins, 85.2m each); statues' Normal / Gilded / Platinized costs. |
| [Ores](https://shminer.miraheze.org/wiki/Ores) | Floor range per ore (Tin 1-2, Copper 1-4, Mithril 3-6, Adamant 5-8, Runite 7-10, Citrine 9-12, Amethyst 11-14, Topaz 13-16, Obsidian 15-18, Demonite 17-18, VR-Tin 19-20) |
| [Craft](https://shminer.miraheze.org/wiki/Craft) | Ore per bar (Tin 5, Copper 6, Mithril 7, Adamant 8, Runite 9, Citrine 10, Amethyst 11), quantities 1x/5x/50x/500x/Max, Craft All at Obelisk 6 |
| [Prestige](https://shminer.miraheze.org/wiki/Prestige) | Minimum level 20; resets level, gold, ores, bars, contracts and "This Prestige" upgrades; keeps Relics, Artifacts, Veins, Drone Points, bomb charges, challenge progress and items; tip: sell ore and buy drone points before prestiging; level cap 30 + 5 per obelisk defeated |
| [Drones](https://shminer.miraheze.org/wiki/Drones) | Drone Points bought with gold (cost +1 gold per two points); spent on drone upgrades and suits. Whether drone upgrades survive prestige is not stated. |
| [Upgrades](https://shminer.miraheze.org/wiki/Upgrades) | "Upgrades are lost when prestiging" (the World Upgrades menu, bars and gold) |
| [Bombs](https://shminer.miraheze.org/wiki/Bombs) (stub; re-read 2026-11-25, v2.2.52) | Bomb types and base recharge times (Basic 30 s, Chain 60 s, Plenty 110 s, Exp 120 s, Infinity 160 s); Fire / Fire Slow (1.25 s) / Fire All. Infinity Bomb (Workshop unlock): "Damage Multiplier per Infinity Bomb fired", all bomb multipliers capped at 99999x; charges, firing and ordering not stated. Bombs do no damage to the Obelisk. |
| [Bombs](https://shminer.miraheze.org/wiki/Bombs) and [Veins](https://shminer.miraheze.org/wiki/Veins) (read 2026-12-06; Bombs rev. 26 Nov 2026, Veins rev. 9 Nov 2026) | Veinmorpher: skill tree unlock; 10% morph all ores to veins and a separate 10% all veins golden per fire, ores not marked so each fire re-rolls; base recharge 570 s; Workshop raises the chances (no numbers). Veins: a node that failed its golden roll never becomes rainbow even when morphed; one that failed only the vein roll but passed golden + rainbow becomes a rainbow vein when morphed. Vein income ignores ore and floor multipliers. |
| [Items](https://shminer.miraheze.org/wiki/Items) (read 2026-11-25; "75% up to date", v2.2.52, edited 2026-11-15) | Tier 1 items from Item Chests: effect, base duration, chest chance (Apple crit chance +10% 1:30 16%; Bread pickaxe radius 1.25x 1:30 16%; Drone Juice drone radius/speed +50% 1:30 16%; Banana Coffee mining speed 1.2x 2:00 10%; Pike crit damage +30% 2:00 10%; Eye of Newt triple rock +25% 2:00 10%; Rock Cake pickaxe damage +30% 2:30 5%; Juicy Plums crit chance/damage +25% 2:30 5%; Chaos Totem bomb damage 3x, recharge 2x 2:30 5%; Primal Meat pickaxe damage +100% 3:00 2.33%; Strawberries EXP 3x 3:00 2.33%; Charge Magnet refill up to 20 charges per bomb, instant, 2.33%; Blue Cow 2x game speed 10:00 0.2%; Skill Bit: 10 make a skill point). Durations are base values before Item Duration Multi. Stacking is not stated (measured, below). |
| [Chests](https://shminer.miraheze.org/wiki/Chests) (= Relics redirect; read 2026-11-25, "up to date", v2.2.52, edited 2026-11-24) | Item and Relic Chests fill from rock damage meters (plus Freebies: 1 Item Chest, 10% Relic Chest; Lootbugs; offline 0.3/0.1 per h); no cost to open; relics are permanent perks with tier odds Common ~48%, Rare ~30%, Epic ~14%, Legendary ~7%, Mythic ~1%; **Reroll costs 200 gems and redistributes all relics** (never automate). |
| [Store](https://shminer.miraheze.org/wiki/Store) (Gifts part, read 2026-11-25 via a summary, not verbatim) | Gifts unlock with the World 3 statue; Freebie pack every 10 min by default, bankable (confirmed in game 2026-11-27: banks 2). |
| Obelisk (main page section) | 30 s fights, 20 min cooldown, armor is subtracted from damage, damage carries over |
| [Ores](https://shminer.miraheze.org/wiki/Ores), [Floors](https://shminer.miraheze.org/wiki/Floors), [Prestige](https://shminer.miraheze.org/wiki/Prestige), [Workshop](https://shminer.miraheze.org/wiki/Workshop) (read 2026-12-07 via the MediaWiki API by a research agent; edit dates not seen; Floors cites v2.2.23) | Per-ore HP / XP / modifier for floors 1-102 (`ore_map.ORES`, World 1-2): XP per ore flat 435-450k on 37-44, then x~1.2 per floor pair; World 2 ore modifiers (43-44 Lapis "Super crit+ only", Quartz "Damage -50%", 55-58 "Ultra crit+ only", Health +200-500%); "floor and ore mods do not increase XP". Floor advance = floor x 5 clears in World 1, x 15 in World 2, x 35 in World 3 (times the Floor Clear Requirement multipliers). XP 250 x (1.2^L - 1) is the cumulative XP to reach level L+1 (correction 2026-12-08: the HUD shows cumulative XP, "13.0e12 / 14.6e12" at level 136; one level costs about 1/6 of the second number, 50 x 1.2^(L-1)). Exp Bomb marks rocks for 2x XP (+0.5x per Exp Bomb Bonus level, max 28); marks do not stack; per-charge XP and floor dependence not documented. Used for `tools/xp_rates.py` (kills/min) and the prestige predictor. |
| [Floors](https://shminer.miraheze.org/wiki/Floors) (v2.2.23), [Stats/Prestige](https://shminer.miraheze.org/wiki/Stats/Prestige), [Stats](https://shminer.miraheze.org/wiki/Stats), [Prestige](https://shminer.miraheze.org/wiki/Prestige), [Skill-Tree](https://shminer.miraheze.org/wiki/Skill-Tree), [Pets](https://shminer.miraheze.org/wiki/Pets), [Skins](https://shminer.miraheze.org/wiki/Skins), [Construct](https://shminer.miraheze.org/wiki/Construct), Template:GetArtifactCap (read 2026-12-08 via the MediaWiki API by a research agent) | Floor clear requirement: floor x 5 (World 1, 1-42), x 15 (World 2, 43-72), x 35 (World 3, 73-102), x 105 (World 4, 103-132); the Floors example "floor 119: 12496" is off by one (119 x 105 = 12495). The stat "Floor Clear Requirement" (Stats/Prestige: "the multiplier on the number of times a floor must be cleared") has these sources: Prestige Tier 2 artifact -5% per level (`GetArtifactCap|10`; the template adds 7 for all cap increases), Skill-Tree Easy Progressor -10% (3 points), Dwarf pet quest -2% per rank (cap 10, 11 with a Fishing tribute), Skins reward for owning 4 skins -8%, World 1 Platinized Statue of Rhythm (Xanz) -25%, and a Prestige Misc Card (no value given). Stats says different menus "usually" multiply and one menu adds. Nothing gives a minimum or a cap. Used for the floor clear note under Floors. |
| [Prestige](https://shminer.miraheze.org/wiki/Prestige) (re-read 2026-12-02 via a research summary, not verbatim) | PP = 12 x 1.084^(level - 10) x PP gain multiplier below level 200 (x (1 + 0.05 (level - 200)) above); depends only on the level reached. Basis of `prestige_check` ([AUTOPLAY.md](AUTOPLAY.md)). Level cap 30 + 5 per obelisk; XP past the cap does nothing. |
| [Events](https://shminer.miraheze.org/wiki/Events) (read 2026-12-02 via a research summary) | Current event system since v2.2.61, every other month (December: Christmas). Event ores spawn beside the miner's path; tap or hold to mine; a field cap overwrites the oldest ore; gifts every ~2 h; snowflakes fall and can be tapped (Auto Catch upgrade). Grid layout not documented (measured, see AUTOPLAY.md). |
| [Events](https://shminer.miraheze.org/wiki/Events) (re-read 2026-12-04, first ~80k of 221k characters verbatim, rest via a summary) and [Guides/Events Guide](https://shminer.miraheze.org/wiki/Guides/Events_Guide) (read 2026-12-04, verbatim) | Ore HP: Bauble 10, Cookies 40, Gingerbread 70, Sleigh Bells 110, Holly "200?"; tap damage only via upgrades (base not given); "you can also hold to tap" (hold hit rate not given); spawn interval and field cap not given as numbers (upgrades: -0.4 s spawn time, +1 / +2 max on field); a full field overwrites the oldest ore. Snowflakes: one every 6-10 s (guide), Golden (from the pool) and Rainbow (from the Golden pool), both start at x5 and multiply; colours not documented. Used for `event_collect` timing and `catcher.GOLD_FLAKE`. Not documented: swipe/drag behaviour, flake fall time, offline accumulation. |
| [Contracts](https://shminer.miraheze.org/wiki/Contracts) (read 2026-12-03, oldid 30728, "up to date (v2.2.61)"; first ~40k characters verbatim, the rest via a summary) | "Contract upgrades are not permanent; they will reset on Prestige." 10 points per contract; refunds (Respec) reset to max on prestige. Base max levels: Exp Gain 5, Prestige Point Gain 3, Vein Income 5, Golden Vein 5, Base Game Speed 10 (the game shows one more: 6, 4, 6, 6, 11). Nothing on the row unlock chain or the Complete button (seen in game). |
| [Upgrades](https://shminer.miraheze.org/wiki/Upgrades) rev 36343, [Workshop](https://shminer.miraheze.org/wiki/Workshop), [Workshop/Costs](https://shminer.miraheze.org/wiki/Workshop/Costs), [Ores](https://shminer.miraheze.org/wiki/Ores) oldid 36320, [Floors](https://shminer.miraheze.org/wiki/Floors) oldid 36502 (read 2026-12-20 by research agents; pages say "updated for v2.2.23") | World 3 Upgrades rows 1-20 (Pickaxe Damage +0.04x cap 50 at level 205, Omeletite; Pickaxe & Bomb Damage at 245, unlocked in game 2026-12-29; Base Game Speed at 260, Equinine, re-read 2027-01-02 at oldid 40263); Workshop World 3 rows and costs (Pickaxe Damage: Arcusite/Phalanxite/Guardium, base 5.1/4.1/3.1e12, x1.2 per level; the level 2-12 values came from a summary, level 1 matches the game); World 3 ore pairs 73-101 with HP, XP and modifiers (`ore_map`; the Floors 99-100 row was cut off, Ransomite there is from the Ores range). Used for the 2026-12-20 World 3 pickaxe targets. |
| [Upgrades](https://shminer.miraheze.org/wiki/Upgrades), [Craft](https://shminer.miraheze.org/wiki/Craft), [Progression Guide](https://shminer.miraheze.org/wiki/Progression_Guide), [Obelisk](https://shminer.miraheze.org/wiki/Obelisk) (2026-12-02, research summary) | Craft All exists; Buy All is not documented (measured in game: arm + confirm). Monuments: World 2 at obelisk 19, World 3 at 42. Obelisk HP and armor grow about 2.8x per level. |

| [Guides/Grainbow Strategy](https://shminer.miraheze.org/wiki/Guides/Grainbow_Strategy) (read 2026-12-03 via a research summary, revision 31348, edited 2026-11-06) | "Grainbow" means a **Golden Rainbow Floor**: Golden ×5 times Rainbow ×50, so ×250 ore from ore nodes (not veins). The guide says one such floor nets more bars than 30-60 min of offline farming with a maxed Transmuter. Needs a Rainbow Floor Chance Divine Relic (Obelisk 19 rewards / pack / Relic Chest; not before Obelisk 19 since v2.2.50) and a maxed Transmuter Bomb (Obelisk 18). Setup: Options → Gameplay "Make Transmuter Bomb Do No Damage" on, "Chain Bomb Ignores Floor Pauses" off, auto-pause on Golden Rainbow floors only, Autobomb off (ignores the pause). On the floor: one Transmuter + one Plenty, clean up with more Plenty/pickaxe. Chain Drone fuel (5 gems) +50% golden multiplier. No durations, caps or spawn chances given. |
| [Floors](https://shminer.miraheze.org/wiki/Floors) (special floors, read 2026-12-03 via a research summary) | Golden floor ×5, Rainbow ×50, Galactic Rainbow ×10 (only on a Rainbow floor); ore nodes only, not veins. |
| [Floors](https://shminer.miraheze.org/wiki/Floors) ("Floor Types", read 2026-12-28 via a subagent) | A Galactic Rainbow floor "ha[s] a chance to spawn when a Rainbow Floor spawns", so every galactic floor should also be a rainbow floor (inferred); Prismatic Rainbow is the next tier on top. No description of how they look. |
| [Construct](https://shminer.miraheze.org/wiki/Construct) (Statues, "Gilded Statue Costs", read 2026-12-03 via a research summary, page "90% up to date") | Gild costs in order: 1 Stone veins 5.30k + Adamant 283.34m + 1200 gems; 2 Magma 6.88k + Obsidian 410.85m + 1300; 3 Virtual 8.96k + VR-Demonite 595.73m + 1400; 4 Space 11.63k + Meteorite 863.81m + 1500; 5 Cloud 15.12k + Angelite 1.25b + 1600; 6 Atomic 19.66k + Radion-73 1.82b + 1700; 7 Stone 25.55k + Copper 2.63b + 1800; 8 Virtual 33.22k + VR-Tin 3.82b + 1900; 9 Atomic 43.19k + Enemite 5.54b + 2000. Row 3 matches the game's next gild (8960 / 595m / 1400, seen 22:41). Rows 5 and 7 match too (row 7 seen 2026-12-07 14:14: 25592 veins / 2.63e9 Copper / 1800 gems). The row-to-statue names do not match the game (we gilded "Appetite" with row 2's costs). |
| [Stargazing](https://shminer.miraheze.org/wiki/Stargazing) (read 2026-12-03 in full via a research summary, 261k characters) | Regular star: base 1/50 per floor clear. **Super Star**: 1/100 per regular star spawn, needs no unlock (Star Spawn Rate raises it, Double Star Chance does not); Triple / 10x spawn upgrades. Stars move to one of 5 preset floor sets at xx:00 and xx:30 device time and "slowly travel across the screen". Auto-catch (Taurus, Stargazing upgrades, Lootbugs, Elixir Drone, Starburst drone) covers super stars too. Super stars are the main upgrade currency. **Nothing describes the on-mine look.** Re-read 2026-12-18 (v2.2.64 header, by a fetch agent) for the Stars table: base max levels Aries/Taurus/Gemini/Cancer/Libra/Capricorn 20, Leo 3, Virgo 25, Scorpio 50, Sagittarius 15, Aquarius 10, Pisces 2 (then Ophiuchus ... Hydra, 23 stars); higher effective caps come from super star upgrades ("Star Level Caps +1", "Aries, Gemini, Cancer Cap +2", "Virgo, Aqua, Ophi Cap +1"), skill tree, pets and others. Unlock order: Aries, Taurus, Gemini fixed, Cancer-Aquarius random, then Pisces onward fixed. Used for `zodiac.BASE_CAPS` (maxed stars skipped). The page says nothing about maxed stars on the floors. |
| [Stargazing](https://shminer.miraheze.org/wiki/Stargazing) (read 2026-12-31, the Stars table and the Draco and Hercules cost tables only) | Every level cost of the sixteen stars for `game/star_costs.py` (the tables already in the repo are an unchanged prefix; seven costs agree with the game that day); base caps and the cap sources per star ("Aries, Gemini, Cancer Cap +2", "Virgo, Aqua, Ophi Cap +1", Archaeology Castor / Atlas / Hyperion, Black Hole levels, Construct statues, Fishing tributes, skill tree, pet skin); the names of the seven stars after Draco. Floors are not on the page: read in game. |
| [File:Super_Star.png](https://static.wikitide.net/shminerwiki/3/3d/Super_Star.png) (fetched 2026-12-03, 32×32, reuploaded 2026-11-02) | Currency icon only: pale blue star with a violet rim (OpenCV hue ~113). Used as the colour guess for the loose `catcher.SUPER` logger. That the mine sprite looks the same is unverified. |
| [Upgrades](https://shminer.miraheze.org/wiki/Upgrades) and the 66 "File:<Ore> Bar.png" images (read 2026-12-21 via the MediaWiki API) | Upgrade Pickaxe cost type "varies" (no per-level table). The 32 px bar sprites are committed as `images/workflows/menu/this_prestige/upgrades/bars/<Ore>.png`; drawn at 54 px they match the in-game cost icons (Omeletite, Tricerastone, four World 2 bars), used by `upgrade_rows.pickaxe_cost_bar`. |
| [Archaeology](https://shminer.miraheze.org/wiki/Archaeology), [Archaeology/Costs](https://shminer.miraheze.org/wiki/Archaeology/Costs), [Archaeology/Stats](https://shminer.miraheze.org/wiki/Archaeology/Stats), [Guides/Archaeology Guide](https://shminer.miraheze.org/wiki/Guides/Archaeology_Guide), [Guides/Gem Spending Guide](https://shminer.miraheze.org/wiki/Guides/Gem_Spending_Guide), [Store](https://shminer.miraheze.org/wiki/Store), [Pets](https://shminer.miraheze.org/wiki/Pets), [External Resources](https://shminer.miraheze.org/wiki/External_Resources) (read 2026-12-08 via the MediaWiki API) | Minos idol (Gem Upgrade cap +1, cap 5, 25 rare idols to unlock, Whale pet level 8 quest), idol cost formula, early block stats, Strength vs Luck builds, pausing banked seconds. Summary and inferences in [ARCHAEOLOGY.md](ARCHAEOLOGY.md); not automated. |
| [External Resources](https://shminer.miraheze.org/wiki/External_Resources) (read 2026-12-08 via the MediaWiki API) -> [Obelisk Ledger](https://idle-obelisk-ledger.vercel.app/) (damage calculator and Obelisk fight calc, v2.2.61) | Pickaxe damage from a stats export plus config (artifact levels, cards owned, challenges and contracts done, Alex card, Founders, worlds), per-menu current and max, active items (Rock Cake +30%, Primal Meat +100%, Hamburger (3 + 0.12 x workshop level) x, doubled by the Golden Hamburger tribute; Hamburger gated at Obelisk 37), armour check and fights needed. Used for the 2026-12-08 "no-prestige max damage" estimate below. Driven headless with playwright-core from `~/scratch/ledger/pw/scen.js` on saturn. |
| [Guides/Gem Spending Guide](https://shminer.miraheze.org/wiki/Guides/Gem_Spending_Guide) (rev 34786, 2026-12-07, WIP), [Pets](https://shminer.miraheze.org/wiki/Pets) (34723), [Skins](https://shminer.miraheze.org/wiki/Skins) (34119), [Skill-Tree](https://shminer.miraheze.org/wiki/Skill-Tree) (34190), [Cards](https://shminer.miraheze.org/wiki/Cards) (34730), [Store](https://shminer.miraheze.org/wiki/Store) (34189) (read 2026-12-08 via the MediaWiki API by a research agent) | Gem priorities for Obelisk 30-36 (gild all statues, Crab quest skin "the only relevant quest", Elixir drone card, Tons of Damage chain, Plat Strat ~32.5k) and card gild gem prices (ore/bar 50-230+, bomb 100-400, drone 1000, pet 750+, misc 1500). Wrong for this game version (seen in game 2026-12-08): skins do have gem prices in Pets -> Skins, and the Prestige/Stonks misc cards do not exist (Stonks is a skill-tree node). Used for "Gem spending state" below. |
| [IoM Arch Optimizer](https://github.com/lobogrande/IoM-Arch-Optimizer-Web) (source, commit 7de0f2d, cloned 2026-12-08) | Python combat engine used for the 2026-12-08 build search on the account (ARCHAEOLOGY.md); `public/GameMechanics.md` gave the idol cost formula (verified in game; the wiki formula is wrong) and the random idol pick per tier. |
| [Pets](https://shminer.miraheze.org/wiki/Pets) (v2.2.61 header; read 2026-12-10 by a fetch agent, the rank tables from its summary) | Happy-Bot: "Any level up at level 100 or greater has the chance to level up Happy-Bot"; quest "Level Up at Level 225+" (rank XP 150, 225, 335, ...; Poly Ore/Star/Vein multis +2% and banked freebies +1 per rank). Dwarf quest "Buy a World 2+ Base Upgrade" (rank XP 350, 630, 1135, ...; PP gain +12%, floor clear requirement -2% per rank). The wiki does not say how a multi-level Buy All counts; owner observation 2026-12-10: it counts fully (every level bought). Used for floor mode `pets` (CHANGELOG 2026-12-10). Re-read 2026-12-11 (with [Bombs](https://shminer.miraheze.org/wiki/Bombs), which gives no Exp Bomb XP formula, and [Experience](https://shminer.miraheze.org/wiki/Experience), a redirect to Prestige): Happy-Bot chance table 1/400 ... 1/7600 for levels 2-20, T4 Artifact Cap +1 per level, Unhappy-Bot skin +15 % chance; used for "Happy-Bot level-ups and surplus Exp". |
| [Sell](https://shminer.miraheze.org/wiki/Sell), [Craft](https://shminer.miraheze.org/wiki/Craft), [Upgrades](https://shminer.miraheze.org/wiki/Upgrades), [Drones](https://shminer.miraheze.org/wiki/Drones), [Drones/Costs](https://shminer.miraheze.org/wiki/Drones/Costs), [Calculator:DronePoints](https://shminer.miraheze.org/wiki/Calculator:DronePoints), [Contracts](https://shminer.miraheze.org/wiki/Contracts), [Pets](https://shminer.miraheze.org/wiki/Pets), [Ores](https://shminer.miraheze.org/wiki/Ores) (read 2026-12-09 via the MediaWiki API) | Gold economy: base sell price and ore per bar of every World 1/2 ore (bars cannot be sold), World 2 upgrade rows (bar + gold, unlock level, cap), upgrade cost formula (base x N to level 10, then x 1.3^(N-10) x N), drone point gold n (c + n/4), suit prices, contracts want World 1 bars until 2500, Dwarf quest bonus (no XP table on the wiki). See "Gold economy and Exp Gain". |
| [Contracts](https://shminer.miraheze.org/wiki/Contracts) (cost tables), [Construct](https://shminer.miraheze.org/wiki/Construct) (Platinized statue and monument costs), [Craft](https://shminer.miraheze.org/wiki/Craft) (craft chances), [Skill-Tree](https://shminer.miraheze.org/wiki/Skill-Tree) ("Who's Asking For All These Bars?": Obelisk 20, 32 points, Contract Points Earned +2, Triple Contract Point Chance +8%, +1 refund per prestige; "Please Sir Don't Make Me Prestige Again": Obelisk 43, +1 refund per level) (read 2026-12-10 via the MediaWiki API); [Upgrades](https://shminer.miraheze.org/wiki/Upgrades) (World 2 rows: Golden Vein Chance +0.5% x16 at level 115, Rainbow Vein Chance +0.25% x30 at level 195, Bar Output +1% x16 at level 135), [Drones](https://shminer.miraheze.org/wiki/Drones) (Veinseeker fuel: Golden Vein Multi +50% +10% per grade, fuel 2:40 +0:08 per grade, base grade cap 10; grade XP per fuelled second, scaled by game speed), [Veins](https://shminer.miraheze.org/wiki/Veins) (rainbow x20 multiplies the golden multi) | Contract resource build in [CONTRACTS.md](CONTRACTS.md): every row's base cost and scale (cost = base x 1.3^level x `contract_upgrade_cost_reduction` 0.632, checked against the frames to within 1 point; Pickaxe/Bomb Damage Per Contract are linear, 10 + 490n and 100 + 400n), maxing every row costs ~53.5k points against ~8k per long run; the costs "get more expensive per upgrade purchased" (per row). Platinized statues (Obelisk 35): 100k-850k veins + four bar types at 2.5-18e12 + 2500-4500 gems each; World 3 monument 750k Valley/Jungle/Volcano veins + 7500 gems. Craft chances multiply independently (expected 1 + (k-1)p per tier). |
| [Store](https://shminer.miraheze.org/wiki/Store) (Value Packs, Perks, Founders Bundle, Resource Packs, Gem Packs; version header 2.2.23; read 2026-12-10 via the MediaWiki API), [Founder](https://shminer.miraheze.org/wiki/Founder) (VIP Lounge tiers, supply drops; read 2026-12-10) | Real-money purchase evaluation ("Real-money store evaluation" below): value pack contents and Obelisk requirements, VIP points per pack (Skill Surge 160, Investment 320, others 560), VIP tier thresholds and effects, the codes `MOREVP` / `MOREVPS` / `CHOICEPARALYSIS` (wiki: show 30 value packs; not tried in game). |
| [App Store listing](https://apps.apple.com/us/app/idle-obelisk-miner/id6448125670) (read 2026-12-10) | US IAP prices: value packs and Founders Bundle $24.99, Investment Package and 2x Ore + PP perk $12.99, 2x Bar + 3x Bomb perk $9.99, Skill Surge and Mythic Gift Pack $6.99, Megabomb $1.99, Transmuter $2.99, Drone Value Pack $0.99. Gem pack prices are not listed. A web search found no community (Reddit, Discord) purchase guide. |

Wiki pages were last read 2026-11-23 (game v2.2.52 on the Prestige, Drones and
Upgrades pages). Add every newly used page to this table with what it was used for.

The wiki does not cover: drop amounts per floor, the floor-select UI, max
bomb charges, rock respawn timing. Those were measured in game (below).

## Game Facts Verified in Game

Measured at 900 x 1600, English UI. Coordinates are full-resolution pixels.

### Archaeology screens (2026-12-20, recorded frames in `tests/data/archaeology/`)

- The stats popup opens from the coloured-blocks icon at (147,155) in the
  Archaeology header (owner 2026-12-20; the green "i" at (813,157) is
  something else). While it is open the icon is drawn enlarged. How it
  closes is **unverified** (the bot taps the icon again and checks).
- The Archaeology page opens on the Upgrades tab, scrolled to where it was
  left (the recording opened at the gem rows, not the top).
- Maxed upgrade rows are hidden. On 2026-12-20 (level 44, stage 15) only the
  three gem rows and rows 20-23 were drawn; counting the hidden rows 8-18, 25
  and 26 at their caps makes the optimizer engine match the popup exactly
  (damage 118, stamina 170, armour penetration 61, crit, exp gain, mod
  chances), so rows 18, 25 and 26 are maxed (**inference** from those stats).
  Locked rows show "Highest Stage 17 / 18 / 20 To Unlock".
- Fragment gain read 2.55x against the engine's 2.49x with AXOLOTL 6; it fits
  Axolotl rank 7 (**inference**; the rank is not on these screens).
- The menus use one monospaced pixel font: every character is its own run of
  ink columns (pitch ~12 px in the popup and header, 15 px in the rows), so a
  whole line reads glyph by glyph (`core/mono_text.py`).
- Cards page: the Archaeology section is the last one; the common card (com1)
  has a gold frame with a rainbow strip along its bottom edge (meaning not
  known; read as gilded by the frame); f031 showed "Gilded Tier 1 Epic Arch
  Card" (the fourth card) and f032 "Polychrome Tier 1 Dirt Arch Card" (the first).

**Archaeology cards are named by their art (2026-12-26).** `read_cards` used to
name the first four slots by position, which went wrong without any failure when
the row grew to 15 cards. Reads saved before the change have no
`cards_named_by_art` field, and `tools/arch_optimizer.py --game-cards` refuses
them. What was learned about the tiles:

- The sprite and its tier numeral are drawn the same at every level seen (gold
  and rainbow on four cards, silver and gold on Epic II); only the frame and
  background change. So a card is compared on the sprite's own
  pixels. Grey matching of the whole art window cannot work: the right card
  scored as low as 0.73 and a wrong one as high as 0.89.
- Gilding a card must not need a new cut. Epic II failed (0.69) when it was
  gilded on 2026-12-26 because its template held 326 pixels of background
  shading. `tools/cut_arch_cards.py` now leaves those out. If a card is still "not
  identified" after a level change, add that frame to the tool and cut again.
- **The rule for any masked template:** cut from one sighting, it can hold
  background that nobody sees until the thing changes its look. Leave out what
  belongs to the background, and test the template on a state it was not cut from.
- A new card needs one labelled frame in that tool, a new cut and a bot restart
  (the templates are cached).

### List scrollbars (2026-12-26, list frames saved by the agent jobs)

- A full-page list draws a translucent scrollbar thumb at x 887-899, right of
  the list and left of the screen edge. Its brightness alone does not tell it
  from the page behind; its columns (x 888-898) against the columns just left
  of them (x 874-884) read its top and bottom rows (`core/scrollbar.py`, on
  the 12 strips in `tests/data/agent_jobs/thumb/`).
- The thumb's top at the list's top (the page's `list_tops`): y 216 on the
  Archaeology Upgrades tab and the Challenges list, y 497 on the Archaeology
  Idols tab, y 540 on Cards (the bar does not reach the edge of the list at 494; first
  taken as 494 without a frame of the top, corrected after a live scan), y 445 on Contracts (its track starts below the
  page header, which the older `upgrade_rows.scroll_thumb` read as the bar).
  The Digsite tab draws no scrollbar at all.
- The thumb is about 129 px high on the Archaeology Upgrades tab and 279 px on
  Idols, which tells an Upgrades list resting at y 497 from the top of Idols.
- At the top the bar is clipped, so its top reaches the edge slightly before
  its bottom stops moving; reading the top alone confirms early.
- 4 of 16 saved `scroll_capture` starts (six fast drags) began below the top,
  and nothing recorded it.
- **A card upgrade recolours the card's frame and the background behind its picture**
  (gold to rainbow seen on two cards, scans 1226-0210-4c6 and 1227-0510-mj3); the picture
  itself stays. The strip at the bottom of a card fills up between scans.
- On Cards the list moves about 6.5 px per px of the thumb's top (6.1 to 6.6 on every
  pair whose pixels gave a distance; within 8 px of it at 6.5). Good enough to choose between two distances
  that both fit the pixels, not to measure one. Other pages: not measured.
- **A list acts like a joystick (inferred 2026-12-27 from a few drags, a
  working rule, not a law):** it moves for as long as the finger is away from its press
  point, and faster the farther away. Moved px is about
  `0.0039 * distance * duration_ms / 2`. 650 px over 450 ms moved the Archaeology Upgrades
  list 540-598 px and Cards 528-618 px (measured; job 1227-0452-ah2); 700 px over 700 ms (`mid`) moved Cards
  about 955 px and 500 px over 1500 ms about 1450 px (job 1227-0402-buk). The last
  two figures are estimates made with the same scrollbar scale, so they are not
  independent. 866 px are visible on Cards. **A slower drag moves a list farther.**
  If the rule holds, the presets in `core/scroll.py` are not what their names say:
  `slow` (400 px, 1200 ms) and `mid` move a list about equally far (~940 and
  ~960 px) and `fast` (1000 px, 350 ms) the least (~680 px). None of the three has
  been measured row by row. An older changelog note (a 650 px drag in 600 ms moved a
  list "~1:1") is below what the rule gives, about 760 px. So one `mid` drag can skip a whole row:
  in the 2026-12-27 01:11 Cards scan the first row of the Drones section is cut
  off at the bottom of one frame and the next frame starts at Pets, with no
  frame showing that row whole. `scroll_capture` and `scroll_until` now share
  `LIST_DRAG_PX`/`LIST_DRAG_MS` (575 px / 450 ms, measured on Cards: 493-560 px,
  mean 515; the rule gives 505), and `scroll_capture` measures each frame pair and
  reports `complete`.

### Spending banked seconds (2026-12-28, frames of live runs at 14:15 and 18:23)

- **In turtle mode 60 banked seconds are spent per second** (25-26 per 0.43 s
  frame; turtle mode per the owner). The faster mode is not measured.
- Untapped crosshairs turn over within about one 0.43 s frame; one frame showed
  10. Detector limits measured at normal speed still hold.
- The word "Stage:" proves the tab as well as the two numbers do and is ~70
  times cheaper (0.1 ms against 7 ms): `arch_crosshairs.shows_stage_label`.
- **The instant mode's taps land (18:22:59, 25 s of spending, 214 taps, 8.5 a
  second).** Crosshairs still shown in the next saved frame, by time since the
  tap: 0-30 ms 9/12, 30-60 7/15, 60-100 7/18, **100-200 2/47**, 200-450 6/106
  (some of those are new ones). Crosshairs on screen per frame: 0.76, against
  1.68 with the basic mode at 14:15 (3.3 taps a second).
- Its reaction, frame drawn to tap: median 11 ms, p95 28 (18:18 run).
- **The "Banked Seconds:" label is the end marker** (measured 2026-12-31, 1,653
  saved Digsite frames): 0.996 or more on 1,647; on the other 6 a reward toast
  slid over it, each time for a single frame (< 0.9 s). So "gone" means 3 s
  without it on frames that prove the Digsite. That it goes away at zero is the
  owner's statement and one live score (0.135); no frame of an empty bank is saved.
- One finger taps 20 times a second at most. Not checked: whether the faster
  spending needs more, and whether the game takes two fingers at once.
- The basic mode shares what does not need the frame stream since the same day:
  the "Stage:" check, `due` (free when seen clear, growing retry intervals, new
  and gold first) and the 25 ms press and gap.

### Digsite crosshairs (2026-12-26, frames `tests/data/archaeology/digsite_*.png`)

- **The 15 live runs of 2026-12-27 (13:22-13:52), and what they taught.** One
  was the approved trial (`API request from 127.0.0.1`); the other 14 were the
  owner pressing the dashboard button. Every single run ended on `the Digsite
  tab is not showing`, and **nine ended on their first frame** (0 taps, 1
  frame, 0-2 s). The substantive five: 9 taps/18 s, 1/2 s, 4/18 s, 6/29 s,
  13/97 s. Totals: 33 taps, 33 crosshairs cleared, 1 retap, 0 blacklisted.
  - *The first frame is captured before the navigation finishes.* The session
    asked `next_frame(last_ts=0.0)`, and `frames.wait_after` honours
    `max_age` (1.5 s), so the loop could hand back a pre-navigation frame.
    This, not the detector, caused the nine instant deaths. Fixed by seeding
    `last_ts` with the arrival time.
  - *`missed` was always a retry counter*, never "the tap landed and did
    nothing" - the code taps the cell again (`features/arch_crosshairs.py`,
    the `cell in tapped_at` branch). Two agents read the name and the gloss
    rather than the branch and both reported an actuator failure that had not
    happened. Renamed `retapped`. **The thing worth alerting on is a
    `kept its crosshair` line**, which has never appeared.
  - *The one retap is predictable, not a fault.* A red crosshair lives ~0.9 s,
    the shared frame loop delivers at ~0.43 s and `CELL_COOLDOWN_S` is 0.6 s,
    so one frame of lag reads as "still there". Cell (3,2), frames 0.875 s
    apart, cleared on the retry. Expect a low persistent rate.
  - *A 97-second action-lock hold was observed* on the pre-slice code:
    `manual 'arch_crosshairs' queued - waits for 'event_collect'`, then
    `ran after 2s wait`. The ten-minute figure was never reached live.
- **An unproven frame is not a reason to end a session.** It authorises
  exactly one thing: do not tap on *this* frame. The proving frame is a
  per-tap property - every tap after a gap proves its own frame - so carrying
  on to look at the next frame weakens nothing. Conflating "do not tap here"
  with "abandon the session" cost nine of fifteen runs. The stopping rule is
  now `MAX_UNPROVEN_FRAMES` (12) **consecutive** unproven frames, which is a
  bound on an undiagnosed condition, not a cap on designed behaviour.

- **Crosshair taps are free: MEASURED 2026-12-26 21:45-21:51.** The owner
  tapped crosshairs by hand on the live Digsite while `tools/digsite_record.py`
  captured read only: 782 frames over 340 s, 776 on the Digsite, 0 errors
  (recording kept as the owner's own, not committed). **Extra stamina per
  crosshair hit: -0.076, sd 0.53, se 0.079, n=46; 95% interval -0.23 to
  +0.08. A cost of 1 stamina per hit predicts +1.000 and is 13.6 se away.**
  The pooled passes agree and are weaker: loose -0.017/s, strict -0.19/s.
  So a hit costs less than a quarter of a stamina point. This began as an
  owner observation and is now a measurement; the observation held.
- The test that carries that result is **per event, not per stretch**:
  compare the stamina drop in each interval where a crosshair disappeared
  against the rate in the intervals where none did (2.022/s against 2.198/s).
  It needs events, not regular blocks, which is why it survived a protocol
  that was not the designed one - the owner tapped irregularly ("a bunch of
  clicks with some gap"), giving 104 stretches of median 3.3 s instead of six
  of 30 s, so the paired stretch comparison was reported as inapplicable.
- These were taps rather than crosshairs expiring: **median crosshair lifetime
  0.9 s** (min 0.2, max 12.7). Even if only a quarter of the 46 events were
  real hits the bound would be +/-0.92 and a 1-stamina cost still excluded.
- **Stamina costs 1 per attack; the ~2.2/s drain is the attack rate.** The
  owner (2026-12-26): "1/2.2 presumably indicates the attack speed", and the
  stats popup reads `Atk Speed: 2/sec`. So the measured 2.2 stamina/s and the
  wiki's "1 stamina per hit" are the same fact in different units and **there
  is no discrepancy** - do not record one. Open and possibly related: the
  engine in `tools/arch_optimizer.py` reports `atk_spd` 1 against the game's
  2, one of only two popup values that have never reconciled; if the effective
  rate really is ~2.2/s, the engine may be modelling the base rate while the
  popup reports the effective one. Whoever looks at either should look at
  both.
- **Flurry returns stamina when it fires, so a rise mid-dig is an ability and
  not a restart.** Owner 2026-12-26: "One of the upgrades added stamina gain
  to one of the abilities (I think flurry). That's the occasional boost."
  The upgrade is **row 22 `FlurryStaminaGain+1,FlurryCooldown-1s`, cap 10, at
  10/10 on this account** - already reported by the reader, in `assumed_max`
  on every read. In 340 s: **35 gains totalling 278 stamina** against **706
  spent, so 39% of the spend was returned** (278/706; the dig's net drain was
  428). **30 of the 35 are +6 or +7** and total 203; the three +13, one +15
  and one +21 are two or three procs inside one 0.43 s frame. A dig restarting is a
  different thing: a refill to full with the stage reset (twice, e.g. stage
  39 -> 1 with stamina 1 -> 461). **They are not crosshair refunds:** 32%
  fell within 3 s of a crosshair disappearing against a 35% baseline.
  `digsite_measure` counts `restarts` and `gains` separately; calling both
  "restart" discarded a third of the recording.
- **Flurry fires on a kill, not on a timer and not per attack.** The gaps
  between gains are more irregular than random (median 4.5 s, range 0.2 s to
  49.5 s, cv **1.29**; a fixed cooldown would be near 0), and the rate falls
  over the recording - 9, 12, 7, 1, 5, 1 per minute - while the attack rate
  stays flat at ~2.2/s. Measured against the stage instead of the clock, over
  stages 11 -> 39:

  | | stages 11-27 | stages 31-39 |
  | --- | --- | --- |
  | gains per minute | 9.8 | 2.6 |
  | gains **per stage** | 1.19 | 0.89 |
  | seconds per stage | 7.3 | 20.2 |

  **Per minute falls 3.7x; per stage falls only 1.34x, while seconds per stage
  rise 2.8x.** So the gains track stages cleared, not elapsed time. Block
  health rises with the stage, so attacks per kill rise and kills per minute
  fall even though attacks per minute do not - which is what a kill trigger
  predicts, and what a timer cannot produce. A per-attack chance is ruled out
  by the same flat attack rate. (Hypothesis from the Archaeology session,
  checked against the frames; the residual 1.34x is unexplained and may be
  blocks per stage.)
- **This finding exists only because the capture ran 340 s instead of the 240 s
  designed for.** At four minutes the per-minute series would have read 9, 12,
  7 and "Flurry fires roughly every 5 seconds" would have gone into these
  notes as a fact. A window sized to the hypothesis can only confirm or refute
  *that* hypothesis; the unasked questions live in the overrun. Over-capture.
- **"Banked Seconds:" is conditional furniture - do not use it as a marker.**
  The owner: "banked shows there when there are more than 0 seconds." It is
  therefore present in every frame anyone captures for a fixture and absent
  exactly when the bank runs dry, which nothing predicts. It scored 0.135 on
  the live Digsite. `on_digsite` now requires "Stage: N" and the stamina bar's
  "N/M" to read, both always drawn; checked against all 23 saved Archaeology
  frames, where only the Digsite ones pass.
- The Digsite tab shows live stamina (`435/730`), the stage, the speed-mod
  counter and the banked seconds. `core.mono_text.read_line(img, roi, "large")`
  reads all four on the three frames: ROIs (120,335,300,365), (130,398,300,426),
  (284,560,390,590), (690,560,800,590); the bar ends read as "?" around stamina.
- The Archaeology page opens on the tab that was used last, not always on
  Upgrades (job 1225-2232-bba opened on Digsite). The tab strip marker
  (`digsite_tab_tpl.png`) proves the page, not the tab. The "Banked Seconds:"
  label proves the Digsite: 1.0 there, at most 0.454 on 29 other-tab frames.
- **On Upgrades the grid's coordinates are the stat -/+ and the cost buttons**
  (`config/screens.py` `_ARCH_NO_TAP` covers grid columns x 183, 290 and 717).
- Grid: 6 x 4 cells, pitch 107 px, first centre (183,710). A red crosshair is
  one flat colour, HSV (178,205,226), about 70 px across, 1029-1157 px at any
  spin angle; the worst cell without one has 245 px (HP bar). A loose red test
  matches about 8,000 px of a bare dirt cell.
- **Gold crosshairs MEASURED and detected 2026-12-27** (`find_gold`,
  `GOLD_*` in `features/arch_crosshairs.py`). A 15 min read-only recording of
  the live Digsite while the owner played and called out sightings:
  `tools/digsite_record.py --seconds 900`, 2,094 frames, 0 errors, 1,383 of
  them on the tab. **18 gold crosshairs.** Their pixels are hue **14-22**,
  saturation 154-195, value 182-230 - a gold sunburst about 80 px across, not
  a ring. The shipped window (hue 10-30, sat >= 150, val >= 175, >= 800 px) is
  wider than that on every axis and scores at most **203 px** on 32,788
  labelled cell-samples without one, against **2,560+** with: a 6.3x gap with
  nothing inside it. Over the whole recording: 283 true positives, **0 false
  positives, 0 false negatives**, all 18 events found.
- **The earlier JPEG estimate was wrong in a way that mattered.** It gave
  "hue about 17-22"; the real population starts at **14**. JPEG chroma
  subsampling averages colour over 2x2 blocks, so limits read off that file
  would have clipped a quarter of the hue range. Measure colour from PNG
  frames through the bot's own pipeline, never from a photo or a JPEG.
- **Gold crosshairs last far longer than red ones:** time on screen 0.8 s to
  23.7 s, **median 5.4 s**, against red's 0.9 s median. Each figure is a
  LOWER bound on the true lifetime, because the owner was tapping them as they
  appeared. So gold is the easier target for an actuator, not the harder one.
- **The lightning mod badge is part of the crosshair, not furniture.** One
  gold crosshair carried a bolt overlapping its upper left ("slightly goes
  under"). It cost nothing - that cell scored the highest of all 18 (2,837 px)
  - and when the crosshair went, the cell dropped to exactly 0 gold px in the
  same frame, which is what says the badge belongs to it.
- **The gold "XP" pickup does sit inside a grid cell** (cell (3,2) in the
  recording), so the old worry that it could not be told apart was not
  misplaced about geometry. It is wrong about colour: the pickup is a dull
  ochre and scores **under 40 px** against a crosshair's 2,700.
- **The tab check earned its keep, on a real frame.** Mid-recording the owner
  opened the stats screen: its brown-gold panels and "+" buttons cover all 24
  grid cells, and on the Upgrades tab those coordinates are the stat -/+ and
  the fragment and gem cost buttons. `on_digsite` refused all 8 such frames,
  so no tap would have been sent. The final GOLD_* window happens to refuse
  them on colour too (82 px worst cell), but a wider window well inside what
  anyone might pick (hue 8-38, sat >= 100, val >= 140) reports 24 crosshairs
  on that frame - so the colour test's safety there is a property of where the
  limits landed, and the tab check is what does not depend on that luck.
  `tests/test_arch_crosshairs.py` pins both facts.
- The speed-mod counter read 381e3 at 17:23 and 382e3 at 17:38 and 17:40.
  **Inference:** banked speed-mod attacks, so digs run at 2 hits/s; to be
  checked by counting stamina per second.
- Not checked: whether the mine itself keeps going while a menu page is open.
  Only the bot's own actions certainly stop.
- `tools/digsite_record.py` saves every new `/api/screenshot` frame (one per
  0.43 s, also while the bot is paused) for up to 15 min. Read only.
  `tools/digsite_measure.py <folder>` reads one back: per frame the stamina,
  stage and crosshairs, and a summary with the first and last stamina reading
  and their timestamps, the stamina spent per second while crosshairs were
  being tapped against while they were not, and a restart count (an emptied
  dig refills, so only falls count). Rehearsed end to end against the live
  dashboard 2026-12-26 19:06: 25 frames, all correctly reported as not on the
  Digsite because the bot was mining.
- `features/arch_crosshairs.read_state(img)` reads the Digsite's own stage,
  stamina, banked seconds and speed counter (`core/mono_text` "large"); the
  stamina bar's end caps read as "?", so the numbers are pulled out of the
  line. Every value is None off the Digsite.

### Currencies panel and Stat Pages panel (2026-12-18, live frames in `tests/data/currency_panel/`)

- The cart button at about (837,48) on the mine opens the "Currencies" panel
  (its title sits at (85,145,265,195)); the button left of it, about
  (755,48), opens the "Stat Pages" panel ("Stat Pages" title at
  (370,145,610,195)). Both cover the whole screen including the bottom bar,
  so the shared menu X at (550,1512) is not visible on them (0.25-0.27); they
  close with their own X at (450,1362) (`workflows/hud/panel_close_tpl.png`,
  1.00 on both panels, <= 0.28 on every other 900x1600 fixture). An older
  capture, `tests/data/metrics/stats_pages_1.png`, still had the shared X
  showing under the panel, which is why `_close_menu` checks the menu X
  first.
- The panel has six tabs in one row at y 173 (centres x 296 / 379 / 463 / 546
  / 630 / 713): chests, World 1 ores, World 2 ores, World 3 ores, locked, stars.
  Tab 4 is locked before World 3 (read as `ores_w3` since 2026-12-23). Tapping a locked tab does nothing (it stays dark). The selected tab is the
  one whose box has no red border: 0 red pixels against 830+ for the others;
  a locked tab also has 0 red but a box mean of 9.4 against 28-50.
- The panel fades in and a tab switch slides its list, and the tab button
  settles before the list does. A frame taken in between misreads the grid
  itself: live on 2026-12-23 20:01 a read of tab 4 found 17 slots instead of
  20, with Tricerastone and Duelysium missing from the middle. A settled list
  is exact: first box top y=218, box height 31-32, pitch 33-34 on all five
  fixture frames. `features/currency_panel.grid_regular` checks that and
  `settled_frame` waits for two consecutive frames that agree.
- Rows: dark boxes (25,20,15) at x=115, pitch 33 px from y 200, names in
  x 110-296 in the same white as the numbers. The game draws a slot for every
  entry of the tab, empty ones without text (2026-12-23: chests 18 of
  27 filled, stars 13 of 24, World 1 ores 26 of 26, World 2 ores 20 of 20,
  World 3 ores 18 of 20 on 2026-12-28). Numbers: one column at
  x 328-470 for chests and stars; ore at x 328-470 and bars at x 512-700 for
  the ore tabs. `core.digit_reader.read_cost_text` reads them unchanged.
- `features/currency_panel.py` names each row by comparing the binarised
  name text with the 89 masks in `images/currency_panel/names/`
  (`tools/cut_currency_names.py` regenerates them from the fixtures). A
  renamed or new row shows up as `row<index>` with the closest template and
  its score in `info["unnamed"]`.

### Star levels and maxed stars (2026-12-18)

- Owner observation: a star at its level cap leaves the Stargazing menu but its sign still shows on the floors (and its stars still spawn there), so parking on it wastes star time.
- Stargazing Upgrades "Super Star 10x Chance" (wiki Stargazing table, read 2026-12-22; level 13 = 2.21e6 confirmed in game by the owner): the cost zone changes per level. Levels 1-10 are Deepsea, Beach, Valley, Jungle, Volcano, Valley, Jungle, Volcano, Jungle, Volcano. From there odd levels cost Jungle and even levels cost Volcano up to 20, and the table continues to 25 (21-24 at 4.5e8-9.9e8, 25 Neon). The other Stargazing upgrades also cycle vein zones and cost Super Stars at levels 5, 10 and 15 (wiki, not checked in game).
- Stargazing (seen 2026-12-21, main menu tile at (666,547), Archaeology and Fishing now fill the fourth tile row): tabs Stars / Upgrades / Super Stars / ????? at y ~1400 (x 200/366/533/700); the menu reopens on the tab used last. Upgrades tab: "Upgrade Telescope" Lvl 13/23 (cost 0/63665 of the flaming rock), "Super Star 10x Chance" Lvl 9/20 (+1.80% > +2%, Volcano veins 740e3/1.00e6), then a row locked until Telescope 14. The cost box itself is the button (dark red (30,25,85) when short) with the amount on two lines. The stats export lists these levels in `stars_regular_upgrades_array` (index 0 Telescope, index 6 Super Star 10x) and the Super Stars tab's in `stars_super_star_upgrades_array`. Construct Research after the Volcano unlock shows only "Unlock Jurassic Zone Veins": Volcano veins 5.50e6 (the red totem icon), Omeletite 750e9 (egg), Resinite 750e9 (orange bar).
- World 3 (seen 2026-12-20 at level 209, Obelisk 42): Floor Select has a third world tab at (733, 131) with World 1's row layout (button 1 = floor 73) and the traits "Each Ore has a Modifier" and "Game Speed is reduced by 30%"; the first zone is "Jurassic" (73-74 Omeletite/Resinite icons). The panel lists only the floors reached this run and opens on the current floor's world. Upgrades: World 3 rows have a green frame (BGR ~23,102,17; locked rows darker, ~12,51,9) under a green "World 3 Upgrades" heading; row 1 "Pickaxe Damage" (1x > 1.04x, level 0 shows no level box) costs Omeletite 8.07e9 + gold 200e12; row 2 unlocks at level 210. The All Worlds "Upgrade Pickaxe" row (92/171) costs one bar and no gold, in a grey frame; the bar changes every few levels through the resources (owner 2026-12-20: "a couple of upgrades per resource, for all resources"; Omeletite 53.7e9 at 92-94, Resinite 59.6e9 at 95). Workshop World 3 (all World 1/2 rows maxed): Bomb Damage 0/28 (Omeletite/Resinite/Impactium 75e9 each), Morph Chance 0/33 (Resinite/Impactium/Tricerastone 2.1/3.1/4.1e12), Pickaxe Damage 0/33 (1x > 1.08x; Arcusite/Phalanxite/Guardium 5.1/4.1/3.1e12, x1.2 per level by the wiki), then rows locked at Obelisk 44 and 45 (the wiki lists 40/40/42/44/45/48/55/60).
- The stats export's `worlds_unlocked` is the number of worlds open: 2 until the World 3 Monument was built (2026-12-20 02:20), then 3. Building a monument shows a full-screen "WORLD N UNLOCKED! ... Tap anywhere to continue" celebration that blocks the game until tapped (the overlay guard taps it since 2026-12-20). The next monument (World 4) needs Obelisk 64.
- The stats export's `vein_researched_array` (a single float despite the name) counts the zone vein research bought (Construct Research "Unlock X Zone Veins"): 7 on 2026-12-06 (through Deepsea), 9 on 2026-12-08 (Beach and Valley), 10 on 2026-12-17 (Jungle), so Volcano bought = 11 (the `Unlock Volcano Zone Veins` target's `export_key`/`export_done_at`). `vein_2x_spawn_array` moved the same way (7, 9, 10) for the "Vein Spawn Rate 2x" rows. Not worked out: `statue_N_setK` (the platinized statues 1, 4 and 8 do not stand out: set1 reads 3 for most statues and 2 for statue index 3), the `regular_upgrades_array` indices of the World 2 rows; a target on those keeps the page checks.
- `workshop_array` in the stats export, World 3 rows, value = level: 18 Morph Chance, 19 Pickaxe Damage, 20 Turns Ores Gold (24 with the row at +3.60%, 0.15% a level), 21 Bomb Damage, 22 Hamburger Bonus (0 -> 2 on 2027-01-01 between two exports, with one level bought by hand and one by the bot). 23 Plenty Bomb Multi (19 with its row at 19/37, 2027-01-02). Index 24 was 0 with Sushi Fishing Ticks at 0: likely its place, not checked; do not use it before a level is bought.
- Workshop World 3 caps (read in game 2027-01-02, Obelisk 58): 37, Bomb Damage and Sushi Fishing Ticks 32. A cap is a base (25, and 20 for those two) plus the stats export's `bomb_workshop_cap_increase`: 10 on 2026-12-27 (caps 35 and 30), 12 now. The wiki's max (47 and 42) is with an increase of 22. When that number grows, raise `cap` in `game/upgrade_catalog.py` and the target levels. Maxed rows leave the page. The next row, Fishing Drone Power Multi by the wiki, unlocks at Obelisk 60.
- A reward toast ("+2 Item Chests") can lie over the cost amounts of a Workshop row; it is gone after about 2 s (2027-01-01 16:42).
- Construct cost text ("have/need") is read by `core.digit_reader.read_cost_text` on the Research rows (all three boxes) and the Platinize rows (veins, four bars, gems), and on the Gild row's veins and gems boxes, not its bar box nor the Workshop rows (frames in `tests/data/targets/`, checked 2026-12-19). Widening a box to the right can break a read (the platinize veins box reads only as laid out).
- The stats export's `stars_star_level_array` (23 floats) is each star's level in the wiki's Stars table order: index 0-11 = Aries, Taurus, Gemini, Cancer, Leo, Virgo, Libra, Scorpio, Sagittarius, Capricorn, Aquarius, Pisces, **index 12 = Ophiuchus** (confirmed 2026-12-24: the export read 1 there while the Stargazing Stars tab showed "Ophiuchus Lvl 1/3"). 2026-12-18 18:18: 15, 15, 15, 11, 1, 16, 5, 21, 15, 13, 4, 0. `stars_regular_upgrades_array` holds the Stargazing upgrade levels (index 0 Telescope, index 6 Super Star 10x).
- `stars_super_star_upgrades_array` is the Super Stars tab in on-screen order, read in game 2026-12-24 07:53 and matched against the live array `[5, 5, 5, 5, 6, 1, 0, 0]`: **0 Rainbow Vein Chance 5/10, 1 Double Contract Points 5/10, 2 Experience Gain 5/10, 3 Item Duration 5/10, 4 Base Game Speed 6/10, 5 Star Level Caps 1/2**, then two rows locked behind "2 / 3 Levels In Previous Upgrade". `features/zodiac.py` reads index 5 as the cap bonus.
- Star level caps (verified in game 2026-12-24 07:51, "Star Level Caps" at 1/2 so every cap is base + 1): the Stargazing Stars tab lists **only the stars below their cap**, so a star missing from the list is maxed — a reliable cross-check on `zodiac.maxed_signs()`. That day: shown Aries 20/21, Taurus 20/21, Leo 3/4, Virgo 25/26, Libra 17/21, Scorpio 45/51, Aquarius 8/11, Ophiuchus 1/3; hidden (maxed) Gemini 21, Cancer 21, Sagittarius 16, Capricorn 21, Pisces 3. Ophiuchus's base cap is therefore 2. Each star's sighting floors are listed in its row (Ophiuchus: 45, 48, 52, 56, 64).
- Archaeology upgrade buy buttons (in game 2026-12-25, first `arch_apply` run): a press at the centre of a lit buy button bought **nothing**. The row's cost box behaves like a button (dark when the cost is not met, bright when it is: mean red 141-160 lit, 76-93 dark, same calibration as the game's other Buy buttons), the tap went 3 px from its centre (730,490 against a box of x 658-801, y 445-541), the list had been still ~1.5 s, epic was 222 against a cost of 18.66, and an agent-job capture afterwards showed row 22 unchanged at 5/10 with its neighbours untouched - so the press landed and was ignored rather than mis-aimed. The press was the adb minimum of 100 ms (`TAP_HOLD_MS` 30 is raised to it). Navigation taps in the same run worked. An Archaeology run was in progress (Stage 21, 495e3 banked seconds, the three abilities on Auto), but the owner confirms a dig is **always** in progress and nothing stops it, so that is not a candidate: the owner buys these rows by hand during a dig. Unverified inference: the button may want a longer press. `features/arch_actions.py` now tries a second press of 320 ms and saves the frames of both attempts to `temp/archaeology/apply_frames/` either way.
- Archaeology fragment income, measured (2026-12-26, from the balances in three clean `temp/archaeology/apply_*.json` records at 23:08, 00:18 and 02:35): **legendary ~19.6/h** (55.2 -> 77.9 -> 123.0) and **mythic ~5.5/h** (2.7 -> 8.9 -> 21.6), each consistent to within 2% across both gaps. At level 52-57, stage 32-39 and the 18/13/1/0/25 split, so they are a before-figure if the split changes. On these rates row 30's next level (~140 legendary) is about an hour away and row 36's (~47 mythic) about four and a half hours; the full ladders are 47 h and 137 h. Earlier reads from the same files are not usable: the 21:16-21:34 ones predate the `KeyError: 'row'` fix and are not monotonic, and the 00:49 record has no balances at all because the run failed before the header could be read.
- Archaeology at level 60 / highest stage 44 (`arch_read` job 2026-12-26 09:53, max stamina 626, damage 364, armor pen 92, split 18/16/1/0/25 with 0 unspent): **the game hides a maxed upgrade row**, so "every unlocked row the list does not show is at its cap" is the right starting assumption for a profile, and at level 60 it reproduced 21 of 22 comparable stats-popup values exactly. The reader cannot name the rows past 36 yet; their engine numbers from the level-60 screen are **37** Super Crit Chance +0.35% / Ultra Crit Chance +1% (9/20), **41** Polychrome Archaeology Card Bonus +15%, **42** Fragment Gain 1.25x, **43** Stamina Mod Gain +2, **44** All Mod Chances +1.50%, **45** Exp Gain 2.00x / All Stat Point Caps +5 - the last five all cap 1 and all at 0, and row 45 raises **every stat cap by 5**. Unverified: their unlock stages (the every-second-stage pattern would put them at 36, 38, 40, 42, 44). Single popup values pin the rest: Super Crit Chance is 0.35% per level of rows 20 and 37 together (11.90% = 25 + 9), Ability Instacharge 0.3% per level of row 39 (0.90% = 3), Exp Mod Gain 0.1 per level of row 38 (3.20x = 2). The popup's "Atk Speed 2/sec" never matches the engine's hard-coded `atk_spd = 1.0`; that is a display convention, not a model error - the engine's predicted legendary income for the same profile (19.6/h) matches the rate measured from the bot's own balance history (19.6/h), which halving the hit rate could not.
- Archaeology fragment income does **not** come from depth (simulated 2026-12-26, 20,000 runs per split at level 60): the best depth split 13/22/0/0/25 earns 17.4 legendary/h against 32.2 for 4/7/24/0/25, which never passes stage 33. Fragments per minute is blocks broken x fragment gain, and depth rewards neither - Perception multiplies fragment gain, Luck drives the loot mods, and deeper blocks break more slowly. Legendary blocks appear from stage 12. **The depth half of this note is SUPERSEDED** - it was computed on a 7-card profile when the game has 15, and the 8 missing cards included both Mythic ones and a polychromed Legendary Tier 1, exactly the cards that cut deep-block HP. It said depth was no longer respec-limited (the best depth split passing stage 44 in 2 runs of 20,000, the same as the current split, so the record needing damage from row 36 rather than a split). The corrected 15-card model puts that at 27.3% of runs, about 130x higher, and the respec then took the record from 44 to 47 in roughly 50 minutes. The fragment-income half above stands: it was confirmed against measured balances. See docs/ARCHAEOLOGY.md, "Level 60, Stage 44: Farming and Depth Are Different Questions".
- Archaeology upgrade rows 37-45, read in game 2026-12-26 at highest stage 47 and now in `features/archaeology.py` `ROWS` with exact wording: **37** "Super Crit Chance +0.35%, Ultra Crit Chance +1%" (9/20), **39** "Ability Instacharge Ch. +0.30%, Maximum Stamina +4" (3/20, which settles the earlier doubt - row 39 is 3, and its +12 max stamina matches the game), **42** "Fragment Gain 1.25x", **43** "Stamina Mod Gain +2", **44** "All Mod Chances +1.50%", **45** "Exp Gain 2.00x, All Stat Point Caps +5". Rows 42-45 are **one cap-1 "mega" upgrade per fragment tier** (owner's observation, confirmed from the cost icons): 42 costs 9,000 rare, 43 8,000 epic, 44 7,000 legendary, 45 5,000 mythic, and row 41 is the common one at 10,000, already bought. **Row 44 is the first cap-1 legendary purchase**, and legendary's only other sink, row 30 (Crit Damage / Super Crit Damage, ~140 per level near the top), is maxed at 20/20 - which is why 1,739 had accumulated. **Row 45 raises every stat point cap by 5**, so buying it makes every calculated split stale (Luck 25 -> 30). The engine numbering is confirmed one-to-one against the optimizer's `UPGRADE_DEF`; the unlock stages are still the unverified every-second-stage guess, and the one datum is that all four cap-1 rows were on screen at stage 44.
- **Five unnamed rows cost about twenty named ones.** Until the entry above, every `arch_read` past stage 36 returned `complete: false`, and most of the damage was indirect: `engine_upgrades` (`features/archaeology.py:450`) will not assume *any* hidden row is maxed while an unidentified row is on screen, because the unseen row could be that one (PR #123 review). The rule is right - the cost of being wrong is a profile with invented levels - but it means **the marginal cost of one unreadable row is the whole inference**, not one row. Name new rows promptly.
- Archaeology cards (read in game 2026-12-26, agent job `look cards --scroll` plus three `tap_seen` taps): the section holds **15 cards in uneven groups** - Dirt, Common and Rare have tiers I-III, Epic, Legendary and Mythic only I-II - so a card's POSITION still does not give its name (it did not on 2026-12-24 either, when there were 7). Levels that day: dirt 3/3/3, common 3/2/2, rare 3/1/1, epic 3/1, legendary 3/1, mythic 2/1. Tooltips confirming the mapping: position 12 "Polychrome Tier 1 Legendary Arch Card", 13 "Standard Tier 2 Legendary", 15 "Standard Tier 2 Mythic"; `archaeology.card_level` (frame colour) agreed with all three. A card's **badge is its tier, its frame colour is its level**: standard -10%/+10%, gilded -20%/+20%, polychrome `0.35 + row 41` which is -50%/+50% once row 41 is bought (engine `core/player.py:270`, matching the game tooltip exactly).
- Archaeology cards, the **16th** (read in game 2026-12-28, level 65, highest
  stage 53): Epic III appeared, the first new card since the templates were
  cut, so the row is now Dirt I-III, Common I-III, Rare I-III, **Epic I-III**,
  Legendary I-II, Mythic I-II. The reader did exactly what it was built to do:
  tile 12 matched nothing (nearest `com3` 0.46, then `epic1` 0.45) and was
  reported in `failed` instead of being given a wrong name. `epic3` is the
  right name because the game groups the row by tier (tiles 10-12 are the epic
  tier) and because `epic3` is an engine block id with its own idol influence
  (`public/core/player.py:345`, `(0.05, 4)`), feeding the damage multiplier at
  line 409. Its sprite is a purple-and-green crystal axe with the numeral III;
  first seen gold (level 2).
- Archaeology cards, the **17th** (read in game 2026-12-29, level 67, highest
  stage 57): Legendary III appeared overnight, so the row is Dirt I-III,
  Common I-III, Rare I-III, Epic I-III, **Legendary I-III**, Mythic I-II. Same
  course as Epic III: tile 15 matched nothing (nearest `leg1` 0.42, then
  `leg2` 0.42) and was reported, not misnamed. `leg3` for the same two
  reasons (tiles 13-15 are the legendary tier; `leg3` is an engine block id,
  idol influence `(40.0, 0)` in `public/core/player.py:346`). Its sprite is
  the grey legendary block with a pickaxe head and a gold nugget, numeral
  III; first seen gold. Two equal low scores do **not** mean a bad frame: the
  first guess was a failed capture, and what settled it was counting the
  tiles (17 on screen, 16 templates) rather than reading the scores.
- Archaeology cards, the **18th** (first in the 2026-12-29 17:28 read, level
  67, highest stage 60; template cut 2026-12-30): Mythic III, `myth3` (engine
  block id, idol influence `(0.007, 4)`), first seen silver. It filled the
  second row of nine. The Cards page has a **"Fish" section under
  Archaeology** (two cards on 2026-12-30; in the fixtures since 2026-12-26):
  with two full Archaeology rows its cards sit where a third row would, so the
  reader ends the section at the next title bar (`next_section_top`; the bar
  fill is BGR 81,80,105, about 35 rows high, from the left edge to x 265).
- Archaeology **gem rows hide at their cap too** (2026-12-30): row 3 (Max
  Stamina, 47/50 the day before) and row 5 (Fragment Gain, 15/25) were gone
  from the list, and the popup agrees: Max Stamina 706 and Loot Mod Chance 13%
  are reproduced exactly with 50 and 25. A gem row's level box shows the
  smaller of the engine cap and Archaeology level + 4 (1/48 at level 44).
- The Archaeology **stats popup stays open between visits**, and while it is
  open the page has no tab body and the Upgrades tab does not answer a tap
  (2026-12-30 14:58, three reads). Its icon at (147,157) closes it; the icon
  is drawn differently while open (the closed-state template scores 0.51).
- **A missing card is not a small error.** On the current split the 15-card
  profile gave 1.15% of runs past stage 53 and the 16-card profile gives
  **2.25%** - the depth tail nearly doubled - with epic/min 0.876 -> 0.938 and
  mean stage 50.98 -> 51.22. `profile_from_game` treats a card absent from the
  read as absent in game, so an unidentified tile silently understates block
  kill speed, exactly as the 7-card profile did before 2026-12-26. Any
  optimizer run whose `check` output mentions a card that was not identified
  is on a wrong profile and has to be re-run.
- Cutting a template from **one** occurrence is weaker than it looks, and the
  weakness is the opposite of the obvious one. A card's mask is the
  intersection over its occurrences minus its level's background colours, so a
  single occurrence (epic3: 1014 sprite pixels, against 342-640 for cards with
  8-11) keeps pixels that *change when the card is gilded*. It will likely stop
  matching when epic3 reaches another level, and that failure is graceful
  (reported, not misnamed). Re-cut then.
- More occurrences make a mask **smaller**, which can make a sprite *less*
  distinctive, not more. Adding the 16-card frame improved every aggregate
  number (lowest right 0.935 -> 1.000, highest wrong 0.826 -> 0.795, smallest
  margin 0.132 -> 0.205) and yet made the Leg I / Leg II resemblance
  **symmetric**: leg1 now scores 0.795 as leg2, over `CARD_MIN_SCORE` 0.79,
  where before only leg2 scored high as leg1. Neither is misread, because the
  duplicate rule reports both tiles and keeps neither, but the pair is now the
  binding constraint on `CARD_MIN_SCORE` in both directions. The resemblance is
  also **level-dependent**: leg1 at level 3 reads as leg2 once its own template
  is gone, leg1 at level 2 stays under the floor.
- Agent jobs, first heavy use (2026-12-26, reading the card list): `tap_seen` does what it promises - frame a rectangle in a capture you already hold, including **one from an earlier job** (`<job id>/<name>`), and the bot re-finds it in a fresh frame and taps it; three taps matched at 0.999-1.00 and cost 10-11 s of action lock each, with the bot mining throughout. Two traps: `--seen` prints as two arguments in `--help` but takes **one** string with the reason inside it, and `--why` must come **before** the subcommand or the job records "not said". The real limit is that **a rectangle must be unique on screen**: tapping every cell of a uniform grid is refused ("the rectangle matches in two places (1.00 and 0.98)"), which is correct but means an N-cell sweep needs an anchor-plus-offset step that does not exist yet. `agent_job.py run FILE` takes an arbitrary step list and the engine already supports `wait` and `wait_stable`, neither of which the `look` CLI exposes.
- The floor panel's tab content animates in (2026-12-25, from crops the bot saved): the world tab button turns green before its list is drawn, and a frame caught in between shows a sign box overlapped by another element (the glyph still matches its own sign best, 0.61-0.76, against >= 0.97 settled), clipped to a 9-15 px sliver, or missing, so the floor is left out of the star floor list. The Currencies panel does the same (`currency_panel.settled_frame`). Any reader of either panel must wait for two frames that draw the same thing; `floors.settled_sign_frame` does it for the sign columns.
- Buying star levels (in game 2026-12-25): the Stars tab row of a star below its cap has its balance and a red button with the cost of the next level, in stars of that sign only; one tap buys one level, the surplus stays, the level text changes at once and the row flashes for under a second. At the cap the row disappears and the rows below move up (rows are 407 px apart, the list drifts after a swipe and scrolls past its end). The header above the list is fixed and its "Discover New Star" button (3,500 gems that day) is in the same column as the Buy buttons. Costs grow by a fixed factor per level (Aries 1.25, Scorpio 1.15, Aquarius 1.4, Pisces 1.69, Ophiuchus 1.8, Leo 3) and match the wiki's Stars table (read 2026-12-25; `game/star_costs.py`). Above base cap + 2 the wiki's costs jump by orders of magnitude for most signs.
- A star's level and the bought level caps are **permanent**: a prestige does not reset them, so an export taken before the last prestige still answers for them (`game_data.export_permanent`), while `export()` withholds it by design (owner 2026-12-19). Reading them the run-scoped way is what made star chasing park on maxed stars on 2026-12-26: between a prestige and the next hourly export - most of a 15-30 minute pets run - `maxed_signs()` was empty and `pick_sign()` had nothing to skip. The game-side cross-check is the one above: the Stars tab lists only the stars below their cap, so if the tab shows one star and the bot is parked on another, the bot's level data is missing rather than wrong.
- Hercules (discovered 2026-12-28, index 14 of `stars_star_level_array`): floors 68, 73, 76, 78, 83; level 2 costs 175e3; Star Supernova Chance +0.15% and Golden Ore Multi +8% per level. The next star needs Telescope 16. A sign template cannot be built from the Currencies icon: enlarged icons of the known signs score as low as 0 to 0.5 against their real panel glyphs (needed: 0.80).
- Draco (seen 2026-12-31, index 15 of `stars_star_level_array`): floors 82, 84, 86, 88, 90 (82 has the Arcusite bomb recharge penalty); "Lvl 3/22" with two bought cap levels, so base cap 20; level 4 costs 422500 (wiki table: 250e3 times 1.3 per level); Galactic Rainbow Chance +0.25% and Galactic Rainbow Multi +10% per level. The next star needs Telescope 17; the wiki lists Cetus, Phoenix, Eridanus, Lynx, Vulpecula, Corvus and Hydra after it. Until a star is added to `zodiac.SIGNS` its floor reads "?" and the `STAR_PRIORITY` orders (`cheapest`, `most_left`, `least_level`) drop it while another star can be ranked: the owner's `cheapest` list never went to Draco although it was the cheapest. Its glyph template is a crop from `temp/zodiac_unknown` (floor 86); the crops of floors 82 and 90 match it at 0.99.
- Star caps differ per star beyond the bought "Star Level Caps" (in game 2026-12-31, with that upgrade at 2): Aries 24/28, Gemini 22/28, Cancer 23/38, Capricorn 22/23, Aquarius 12/24, Ophiuchus 4/7, while Orion, Hercules and Draco read N/22. The wiki names the sources per star (Black Hole levels, Archaeology idols, Construct statues, Fishing tributes); the stats export has no cap, and `black_hole_level` was 0. The Stars page row is the only reliable source, so the bot keeps the cap of every row it reads (`zodiac.note_cap`, `temp/star_caps.json`) and reads the whole page every 30 minutes (`caps_read_s` of the `star_levels` step; owner 2026-12-31). Some sources are in the export (`stars_super_star_upgrades_array` 6 "Aries, Gemini, Cancer Cap +2" and 7 "Virgo, Aqua, Ophi Cap +1", `idols_array`, `statue_*`), but their sum gave Ophiuchus 6 where the page shows 7. A level in the export above base cap + 2 (Aries 24) is the sign that a cap was raised.
- Labelling a new sign glyph needs no capture of your own: the bot saves unmatched glyph crops to `temp/zodiac_unknown/f<floor>_<stamp>.png` in exactly the template format, so copying one into `images/floors/signs/<name>.png` labels it (Ophiuchus done this way 2026-12-24 from a floor-52 crop; it then matched a floor-48 crop at 0.983). A sign is only loaded as a template when it is also in `zodiac.SIGNS`.
- Sagittarius (purple arrow, floor 46 on 2026-12-18) is at its base cap 15 and stayed there from 04:13 to 18:18 although parked on: maxed. No star reads above its base cap, so no cap bonus is seen yet. `zodiac.maxed_signs()` uses the base caps; a bought cap bonus would need `BASE_CAPS` raised.

### Starburst drone fuel buff (owner 2026-12-18)

- The Starburst drone fuel shows a green-gold spinning-top icon with a timer in
  the HUD buff column (seen 2026-12-18 as the top row at (14, 620), above the
  pink Void fuel and the green game speed chevrons). Owner: it catches stars
  automatically, super stars included, so the bot skips its own star logic
  while it shows (docs/BUFF_ZONE_DETECTOR.md, "Starburst drone buff"). The
  auto-catch challenge that was the second reason for the skip is done (owner
  2026-12-24), so the redundancy alone is why the taps stay off.
- The icon is a real buff with a real countdown, not an "equipped" badge, and
  it is visible exactly while the buff is active: 2h30m at 07:51 and 1h19m at
  09:00 on 2026-12-24, 69 minutes apart. It ends within a second of the
  Starburst drone being taken off and comes back within a second of it being
  worn, because unequipping the drone really does end the buff. So a star park
  that wears Starburst (the `el_bear_plus` `star_parked` row) switches the
  bot's own star taps and tracking off for as long as the park lasts, and the
  `star_catcher` status reads "Starburst buff: stars skipped". Stars still
  arrive: the zone counter rose 126e3 -> 149e3 over that hour with no taps.

### How to click (settled 2026-12-12)

- A press is a zero-distance swipe, `input swipe x y x y <ms>`, of at least
  100 ms. The game ignores a plain `input tap`.
- `core/tapper` enforces a minimum for every tap and passive tap
  (`min_press_ms()`): over adb 100 ms (`MIN_EFFECTIVE_PRESS_MS`), over gRPC
  20 ms (`GRPC_MIN_PRESS_MS`; the game reads touches once per frame, see
  "Touch timing is per frame"). A hold under the minimum sends the minimum;
  longer holds go out as given. Never call `input tap` directly.
- Defaults since 2026-12-14 (owner: "change the time holding and between to
  40ms", both in the dashboard's tapping section): `TAP_HOLD_MS` 40 (100
  before; +-30 % variation, so 28-52 ms) and `INPUT_MIN_GAP_MS` 40 (120
  before). Over adb the hold still goes out as 100 ms and the gap is unused.
- Judge whether a bomb fired by the field (the set clears), not by the
  charge count: charges recharge about 1 per second, and free bombs spend none.
- Longer holds and drags (motionevent) are separate.
- Over gRPC (`INPUT_METHOD=grpc`, `tools/input_timing_probe.py`, first run
  2026-12-14 10:44, head 5fd46c5, bot stopped, bomb-slot selection): presses
  labelled 0/8/16-100 ms registered 2/10, 6/10, 10/10; two touches with no gap
  dropped the second 10/10; gaps labelled 8-120 ms registered 10/10; the
  11:02 cycle sweep (489d278) ended right 8/10 at "8 ms" and 10/10 from
  "16 ms". **The short labels are not the real durations:** that head slept to
  2 ms before each deadline, and `time.sleep` in a process spawned from a
  Claude Code session on saturn overshoots 16-40 ms (2-8 ms from an
  `ssh localhost` shell; measured 2026-12-14). Since 4ac41cf the probe sleeps
  only to 50 ms before a deadline and spins the rest. Frame-timed results with
  accurate durations: see "Touch timing is per frame" (frame stream probe).

### Touch timing is per frame (gRPC, measured 2026-12-14)

Measured with `tools/frame_stream_probe.py` (bot stopped, window 11:06-11:14,
bomb-slot selections, touches over gRPC, every frame watched through
`streamScreenshot`; raw rows in saturn `~/scratch/obs/frame_probe.jsonl`).
Durations below are the measured ones (spin waits), not labels.

- **Mechanism:** the game reads touch state once per frame (~60 fps,
  median frame interval 16.7 ms). A press registers only if a frame samples
  the finger down; a second touch registers only if a frame samples the
  finger up between the two. Success therefore rises linearly with duration
  / 16.7 ms and is certain from about one frame plus jitter:

  | press alone | registered | gap (each press) | second registered |
  |---|---|---|---|
  | 4.5 ms | 15/50 (30 %) | 4 ms (33 ms presses) | 15/62 (24 %) |
  | 8.5 ms | 37/69 (54 %) | 12 ms (33 ms) | 33/50 (66 %) |
  | 12.6 ms | 39/50 (78 %) | 20 ms (20 ms) | 47/50 (94 %) |
  | 20.5 ms | 49/50 (98 %) | 25 ms (25 ms) | 60/60 |
  |  |  | 33 ms (33 ms) | 60/60 |

- The bomb selection acts on the DOWN: it showed before the UP in 20/20
  300 ms holds, 33-47 ms after the DOWN (1-3 changed frames). Measured to
  the emulator's frame timestamp (when the guest produced the frame). The
  63 ms "press to first changed frame" in GRPC_MODE.md is a different
  measure: it polled `getScreenshot` (~7 ms per capture, host receive time)
  and watched another screen change, so it adds capture and poll delay.
- The display frame grid from the stream predicts success only loosely
  (8 ms presses: 12/34 with no display boundary inside the press, 20/26 with
  one): the game's input sampling has its own phase and jitter, so timing a
  press against the display grid does not make short presses reliable.
  Caveat: the boundaries were counted on a grid extrapolated from the median
  interval of the last 90 frames up to ~0.4 s ahead, not on the recorded
  frame timestamps around each touch; a direct analysis against the recorded
  frames (not kept per trial) is open. The duration result does not depend
  on it.
- Frame intervals: p5 13 ms, p95 22 ms, max 63-92 ms (occasional stalls). A
  stall or a lower frame rate (load, heavy scenes) widens the window a touch
  must cover; keep margin over one frame.
- **For future tests:** treat press and gap results as probabilities of
  "a frame sampled it"; record the measured hold and gap of every trial
  (`frame_stream_probe` does; `input_timing_probe` records only the
  requested durations, now spin-timed, so its rows cannot reveal a trial a
  scheduler delay stretched); never trust a short duration produced by `time.sleep`
  (next bullet); and re-measure if the frame rate changes.
- **Timer slack:** on saturn, `time.sleep` in a process spawned from a Claude
  Code session (this coordinator's and the automator's shells) overshoots
  16-40 ms (`sleep(0.01)` p50 +16-25 ms, max +40 ms, Python and Perl alike);
  from an `ssh localhost` shell it overshoots 2-8 ms. QoS clamps
  (`taskpolicy -t 0 -l 0`, `-c utility`) did not change it. The live bot is
  started by the automator's `obelisk-bot restart`, so its short sleeps
  (gap pacing, gRPC hold lengths, transmute phase presses) very likely carry
  the same slack. Confirmed from the bot's own transmute phase traces
  (`press` events, kind `phase`; saturn `~/scratch/obs/phase_trace.pr47.jsonl`,
  15,652 presses, and `pr30b`, 4,439):

  | measure (ms) | p5 | p25 | p50 | p75 | p95 | max |
  |---|---|---|---|---|---|---|
  | press call after its `due` (sleep overshoot), pr47 | -1.7 | 2.7 | 9.3 | 19.6 | 36.1 | 60.9 |
  | same, pr30b | -1.9 | 2.9 | 10.3 | 21.0 | 36.7 | 46.3 |
  | press call vs its target after the lateness correction, pr47 |  -13.4 |  | -2.1 |  | 20.2 |  |
  | `tap_dur` of a 100 ms gRPC hold, pr47 (includes any gap wait) | 102.8 | 110.6 | 125.5 | 151.8 | 175.1 |  |

  The adaptive correction (`phase_late`) centres the median but cannot remove
  the ~34 ms p5-p95 spread of the call time; with the 16.7 ms frame sampling
  that accounts for most of the [48, 107] ms landing bracket (TRANSMUTE_HOLD_PHASE_LATENCY_MS
  70 is its middle). Holds run ~25-35 ms long at the median (harmless: longer
  than needed). `_pace` gaps (INPUT_MIN_GAP_MS, 120 then; 40 since 2026-12-14) likewise run long.
  Cause (automator): launchd starts the Paseo daemon as a background
  "daemon" spawn type, which macOS lets coalesce timers; every child
  inherits it; `sshd` children start `Interactive`. **Fixed 2026-12-14
  11:25:** the bot now runs as its own launchd job with `ProcessType =
  Interactive` (infra 8f67e29 + d96e0db; `launchctl print
  gui/502/local.obelisk-bot.run` shows spawn type interactive (4)); a copy of
  the job measured `sleep(0.01)` overshoot p50 1.9 ms, max 6.3 ms. The
  [48, 107] ms bracket and the 126/175 ms hold times above are from before
  the fix. The transmute phase latency (70 ms) re-fit is on hold: since
  12:19 the low-floor bands run Plenty first (`TRANSMUTE_HOLD_BANDS`
  `60:long,1:pulse`), so the Transmuter-on-auto-fire mode it measures does
  not run; re-fit from `~/scratch/obs/phase_trace.interactive.jsonl` if that
  mode returns.
  The probes sleep only to 50 ms before a deadline and spin the rest.
- **Under load the thresholds scale with the frame interval** (window
  2026-12-14 11:19-11:25, `~/scratch/obs/load_run.sh`, rows in
  `frame_probe_load.jsonl`). Guest load = busy loops inside the emulator (4
  vCPUs); host load = 10 busy loops on saturn (10 cores). The game's frame
  rate fell and missed vsyncs (intervals jump to 33 and 50 ms):

  | load | fps | frame interval p5/p50/p95 ms | 20 ms press | 25 ms press + 25 ms gap | 33 + 33 ms |
  |---|---|---|---|---|---|
  | none | 58 | 13 / 16.7 / 22 | 49/50 | 60/60 | 60/60 |
  | guest 4 loops | 42-45 | 16 / 16.8 / 34 | 42/50 | 47/60 | 57/60 |
  | guest 8 loops | 34-37 | 16 / 33 / 50 | 33/50 | 41/60 | 53/60 |
  | host 10 loops | 28-32 | 12 / 30 / 66 | 32/50* | 34/60* | 46/60* |

  Failures are almost all `second_dropped` (the gap merged), a few
  `neither`. *Under host load about half the trials ran longer than planned
  (the probe itself was starved, as the bot would be), so those rows mix
  durations. The numbers do not hold under load: a press or gap must cover
  the worst frame interval of the moment, not 16.7 ms. At 30 fps the same
  linear model predicts ~25 ms -> ~75 %, 33 ms -> ~90 % (stalls of 50-67 ms
  at p95), close to what was measured.
- **Theory check** (Sonnet web research 2026-12-14; engine confirmed in the
  APK: `assets/game.droid` in base.apk, `lib/arm64-v8a/libyoyo.so` in the
  arm64 split = GameMaker runner, `RunnerActivity`): GameMaker reads input
  once per step (Begin Step/Step/End Step/Draw;
  `device_mouse_check_button_pressed` is true only in the step where the
  state changed). The runner is closed source, so whether it latches a DOWN
  that ends before the next step was open; the research predicted P = d/T
  for a state-flag runner and ~1 for a latching one, and the same for gaps
  (merge vs one-edge-per-step queue). **The measurements fit the state-flag
  model** for both press and gap (linear in d/T and g/T), i.e. this runner
  does not latch short presses and merges an UP+DOWN inside one step.
  Research also flags GameMaker's touch double-tap -> `mb_right` mapping
  (`device_mouse_dbclick_enable`): two quick taps at the same point could be
  read as a right click; the probes tap different slots, so untested.
  Sources: manual.gamemaker.io `device_mouse_check_button_pressed`,
  manual.yoyogames.com Event Order, awakewiki.org reversing/frameworks/gamemaker
  (`RunnerActivity`, `libyoyo.so`, `game.droid`), dev.to "lost clicks and key
  presses on low FPS" (generic per-frame polling).
- **Implication:** at a steady 60 fps ~25 ms press and gap suffice; only
  artificial load (busy loops, 28-45 fps) made 33 ms fail 5-23 %. Owner
  2026-12-14: load that heavy is not expected (even adb spam loops did not
  cripple the game), so the defaults are now 40 ms press and 40 ms gap (were
  100 and 120). Next: log real load and frame rate (`tools/perf_logger.py`),
  then test 40 and 30 ms under normal play to see whether anything breaks.

**Load of the frame stream** (`streamScreenshot`, RGB888 900x1600, 2026-12-14,
bot stopped): 57.5-58 fps delivered, no dropped `seq`, delivery 3.6 ms after
the emulator's frame timestamp (p95 4-6 ms). qemu CPU 124 % without the stream,
116 % with it (no measurable rise; the guest already renders every frame).
The Python reader used ~25 % of one core (process), ~15 % in the reader thread
(protobuf scan + a panel-crop read per frame; the 4.3 MB pixels are not
copied). Compare scrcpy at full size: ~170 % of the guest's CPU in the
software H.264 encoder (2026-12-06). The stream holds the GIL often: a timing
thread in the same process needs `sys.setswitchinterval(0.0002)` and spin
waits.

**Load and frame-rate log** (`tools/perf_logger.py`, launchd job
`local.obelisk-perf-logger` on saturn since 2026-12-14 16:25): every 15 s one
JSON line in `logs/perf/perf-YYYY-MM-DD.jsonl` of the live checkout (14 days
kept) with host load, qemu and bot CPU %, guest load and CPU %, and the game's
frame timings from `dumpsys SurfaceFlinger --latency` on the game's
`SurfaceView[...RunnerActivity](BLAST)` layer (actual present times of the
last ~128 frames: fps, interval p50/p95/max, frames over 33/50 ms). No images
move: one `adb shell` of cat and dumpsys (~40 ms). Summary:
`python3 tools/perf_logger.py --report --hours 6 --bucket 30`. First samples
(bot running, 16:25): 59 fps, p95 20 ms, worst 33-37 ms, no frame over 50 ms;
host load 4-5, qemu 120 %, bot 2-4 %, guest 118 % of 400 %. The frame-time
layer only exists while the game is in front; the logger re-finds it after an
activity restart.

**Throttling `streamScreenshot`:** the request (`ImageFormat`) has no rate
field; the emulator pushes a frame whenever the guest has new content. What is
available: a smaller `width`/`height` (the emulator scales, so less data per
frame), `transport` MMAP (frames go to shared memory; the client reads the
newest one whenever it likes, no per-frame gRPC payload), or unary
`getScreenshot` at the rate the client chooses (7 ms per call). Reading the
stream slowly leaves it to gRPC flow control and the emulator's reactor
(probably dropped frames, visible as `seq` gaps; not tested).

### Core timings (2026-12-12)

- **Base rates (owner):** auto-fire 1.25 s, manual mining 1.0 s; both scale
  with game speed, which the game reported as 2.08x on 2026-12-12.
- **Auto-fire period:** 0.582 s measured (sd 18 ms) = 1.25 s at about 2x speed
  plus small buffs. The auto bomb lands on the timer-bar reset (±1 frame).
- **Timer bar:** the fill is linear in time, t = 0.514 * fill + 0.019 s.
- **Field refill:** 0.450 s after a clear (floor 2, Stone).
- **Tap to landing:** 0.257 s median (n = 5, v3), counting the screenshot's
  age. A press was the 100 ms minimum effective press then (see "How to click").
- **Every-tick window:** a hand bomb landing 0-133 ms after the auto landing
  hits the same set.
- **Sources:** clips v1-v3 (triton `~/obelisk-video/2026-12-12/`), the
  control run (saturn `~/scratch/th-trial/control/`), owner.

### Clicks against bombs (owner observation 2026-12-11)

- Bombs and drones take about 1.25x as long as clicks (pickaxe taps / holds)
  to clear a floor, and clicks land before the bombs, so a floor cleared by
  clicks loses the bomb effects (ore / bars, veins, Exp). Background mine holds
  (MINE_HOLDS) are therefore off while bomb effects matter; the Grainbow run's
  holds came after its bombs. Use clicks where effects don't matter (early
  floors of happy-bot runs). A finer click strategy is open.
- The pickup (hold) radius now clears the whole field with one hold
  (owner, 2026-12-11): `mine_holds.HOLDS` is a single point.

### Precaution shots and the phase-pressing exception (owner 2026-12-13)

Read with "How to click" (saturn-autoplay): owner rule - every input goes
out on a frame captured and checked for it ("precaution shots"), the normal
process. A timing optimisation may relax that only as a documented
exception that says what is relaxed, why it is mostly safe and why it is
needed. The one exception so far: the inverted hold's phase timing presses
on the clock, authorised by the last frame that passed every gate within
0.6 s, with cheap non-frame checks before each press; see
[INVERTED_HOLD.md](archive/INVERTED_HOLD.md) 12 "Exception: phase pressing".

### Bomb marks and hand fire (owner observation 2026-12-12)

- One quick click on Fire in slow mode fires exactly one charge (a normal UI
  tap); the bomb lands at once, and only a held Fire then fires per tick
  (one per 1.25 s). A click was the tapper's 100 ms press then (see
  "How to click"; the hand press keeps `TRANSMUTE_HOLD_HAND_PRESS_MS` 100).
- A hand fire does not disturb the auto-fire bomb's tick; only the order of
  the two is unpredictable.
- Marks are independent: a Transmuter mark and a Plenty mark both apply on
  the same rock set. The Transmuter applies a Plenty mark 25 % of the time.
- Bomb of Plenty marks every ore it hits, which is all of them, and kills
  them at once.
- The game option "Make Transmuter Bomb Do No Damage" is on (owner: always),
  so with drones paused a Transmuter on auto-fire only marks; nothing clears
  until another bomb, a drone or a click does.
- Owner rule: drones must be on whenever a workflow leaves the mine screen,
  or the no-damage Transmuter wastes its charges while away.

### Auto-fire period and refill on floor 59 (gRPC frame grabs 2026-12-16)

Measured by the agent (not an owner observation) on floor 59 (ice) with Plenty
on auto-fire, from read-only gRPC grabs (~200 captures/s, monotonic stamps):
- **Period 617 ms** (16 resets, sd 16 ms; a floor-43 screenrecord the same
  night 616 ms) at game speed 2.03x. The period setting was 600 (2.08x);
  at 600 the phase prediction drifted 14-76 ms ahead (early). Since 2026-12-16 the
  period is 1250 ms / `GAME_SPEED` (2.06x 607 ms, 2.12x 590 ms measured);
  after a speed change follow AUTOPLAY.md "When the game speed changes".
- **Refill 0.51-0.54 s after a clear** (79-111 ms before the next Plenty),
  later than the 0.45-0.48 s of floor 2 (Stone). The window for a
  Transmuter landing before Plenty is ~80-110 ms wide there.
- Penguin rocks survive a Plenty hit and show damage labels on the clear
  frame; a Transmuter mark is the rainbow bomb icon plus a value label on
  every rock of the set.
- The pulse trial's results: CHANGELOG 2026-12-16.

### Transmuter marks on any zone: the bomb icons (2026-12-28)

- Every bomb that marks a rock draws its own small icon at the rock's upper left;
  icons stack downwards (gold, Plenty, Transmuter). They are fixed pixel art in
  exact colours, on every zone. `transmute_marks.count_icons` counts the
  Transmuter's.
- The white number on a damaged rock is not a mark: it also shows on sets no
  bomb icon is on. The value-label detector of 2026-12-16 (`count_labels`) is
  gone; why it was wrong: [TRANSMUTE_STATS.md](TRANSMUTE_STATS.md).
- The Fire button darkens (~160 ms) on the frame the hand bomb lands.
- Per frame (clips of floors 20, 84, 87, 95, 96; 2026-12-29): a refill lowers the dark pixels
  in 29 or more of 64 rows of the field, anything else in 18 at most. The size of the drop
  does not tell: 0.015 on the dark ground of floor 20, while a vanishing banner takes 0.035.
  Banners ("+3:57 3x Vein Spawn Rate") slide from y 550 up to 340 and fade; vein
  portals move the dark share by up to 0.019 a frame. The icon's key colour covers
  11-14 pixels an icon and nothing else in the field. Clicks light the whole field but
  hide no icon. Three pixels on the bomb panel's fixed parts tell mine from menu
  (`features/rock_frame.PANEL`: 573 mine frames, 431 menu frames, no error). Pixels on
  bomb icons do not: an effect covers them (floor 20, five frames).
- Pitfall: `ScreenshotStream.next` returns the newest frame only. A tap blocks for its
  press, so a frame loop that also taps misses frames; use `on_frame`.
- Touch delay, live on floor 81 (2026-12-29): 41-43 ms median for Fire and for a click, p95
  45-50. Plenty's landing alone kills ~78 % of the sets there.
- Whatever kills a rock set off Plenty's beat shifts every set after it: the next comes a
  fixed R after the death. Time kills from the landing, not from the tag.
- Transmuter icons come on the frame on which the Fire button goes dark (36 of 36); a press on the
  refill's own frame marks nothing (0 of 9). A second Fire tap 40-60 ms after the first tagged 7 of 8
  sets live (floor 73, 2026-12-29); 100 ms after it, 24 of 24 (floor 90).
- Open (reactive pulse): whether a hold strikes repeatedly.
- The Transmuter stock is not a fire counter: it regenerates between ticks,
  craft_and_buy restocks it, and about 1 in 5 fires does not lower it.
- **Refill (floors 78 and 84): 433 ms after the last rock died**, whatever killed
  it, at a ~546 ms auto-fire period. A set finished late comes back late.
  Measured on more floors since: 0.819 x period - 18.5 ms, about 1.02 s / speed - 18 ms
  ([TRANSMUTE_STATS.md](TRANSMUTE_STATS.md), "Period and refill").
- **Free Cherry charges**: the green number over the Cherry's icon is how many are
  pending (`floors.cherry_stack`). One Fire tap in slow mode spends one, whatever
  bomb is selected; the selection keeps the fire mode. Frogger can add a charge
  every 5.85 s (owner 2026-12-28).
- **Game speed by floor** (owner 2026-12-28, in game): 3.30x in World 1 and 2, 2.31x
  in World 3, 1.73x on floor 92: the World 3 trait (0.70x) and an ore's "Game
  speed -25%" multiply. The wiki does not say how they combine.

### Auto-fire timer bar and bomb landing (screen recordings 2026-12-12)

Source: `adb shell screenrecord` clips on saturn (triton
`~/obelisk-video/2026-12-12/`, README there): v1 Bomb of Plenty on auto-fire,
45 s, 86 ticks; v2 the Transmuter on auto-fire alone, 32 s, 48 ticks. Floor 2
(Stone), drones / Chain / floor Auto off, mining indication on, 900x1600,
42-60 fps variable (v2 drops frames: gaps up to 0.22 s). Measured with
`tools/phase_calibrate.py clip` (frame times from `CAP_PROP_POS_MSEC`);
analysis by the phase-calibration agent, not an owner observation.

- **Timer bar**: above the auto-fire Stop button, a white frame (rows y 1040
  and 1048) with a green fill on black, interior x 92-147, y 1042-1047
  (`hold_phase.BAR_ROI` (92,1042,148,1048), 56 px; the bot's own
  coordinates: `floors.AF_BUTTON` (120,1073) sits just below). Same look
  with Plenty and with the Transmuter in the slot. The reader answered on
  all 4354 frames, star showers included.
- **Linear fill**: time since the last reset = 0.514 s x fill + 0.019 s
  (v1; v2 0.512 / 0.019), residual sd 0.010 s. Full at 0.533 s, held full
  for 0.053 s (sd 0.007), then empty on the next frame.
- **Landing = reset**: every one of the 86 v1 clears (the set goes dark)
  falls on the frame where the bar drops to empty, and the v2 Transmuter hits
  (the marked rocks shake) do too. No visible flight time: within one frame
  (17-23 ms).
- **Period 0.582 s** (v1 mean 0.5813, median 0.5829, sd 0.018 tick to tick,
  two long ticks 0.665 / 0.701; v2 0.579, sd 0.007). A fixed period drifts up
  to 0.07 s against the ticks over 45 s, so the phase is re-read from the bar
  on every frame. **Discrepancy**: the fast tests' 0.71 s (from Transmuter
  charge counts and the recharge, INVERTED_HOLD 10) does not match the bar.
  The bar is the direct measurement; the game speed (2x item) may also have
  differed between the sessions.
- **Refill 0.450 s after a clear** (sd 0.020, median of 85), 0.133 s before
  the next auto landing. **Discrepancy** with the fast tests' ~0.75 s "field
  cycle" (press-interval based, so it included the tap and capture delays).
- **Field look**: dark share (HSV V < 45) of the rock field
  (`transmute_marks.ROI`) 0.02 on a fresh set, 0.14 just after a clear, 0.08
  on v2's half-cleared field (`hold_phase.field_state`; Stone only).
- **One frame predicts the next landing** to a p95 of 18 ms (v1, simulated
  captures every 0.2-0.6 s); rare outliers up to 0.13 s on the long ticks.
- **Windows this gives on floor 2**: inverted (Transmuter on auto, hand
  Plenty): one clear per auto tick (1.72/s) if the hand bomb lands 0-0.133 s
  after the Transmuter (later: the refill misses the next tick, every other
  tick, 0.86/s; earlier: an unmarked set is cleared). Pulse (Plenty on auto,
  hand Transmuter): the hand bomb must land 0.45-0.58 s after the Plenty,
  between the refill and the next Plenty. A fixed 0.6 s pulse with
  0.74-0.82 s real gaps drifts through that 0.13 s window, which explains
  the 105/109 unmarked frames.
- **Hand press latency** (v3 clip `v3_trans_auto_hand1200`, 5 presses,
  100 ms `adb shell input swipe` at Fire, Fire Slow, floor 2; analysis by
  the phase-calibration agent with `tools/phase_calibrate.py presses`):
  from the decision frame's arrival on the host to the hand Plenty's clear
  (frames stamped at arrival, so the screenshot age is included) 0.240 /
  0.244 / 0.257 / 0.276 / 0.355 s, median 0.257, sd 0.042. capture -> clear
  in video time 0.246-0.367 s; tap_start - frame arrival 6-12 ms. The
  screenrecord clip starts ~0.35 s after `host_before_record`. Control run
  (transmute-hold session, saturn `~/scratch/th-trial/control/`, copied to
  triton `~/obelisk-video/2026-12-12/control/`): a 100 ms swipe fires in
  Fire Slow 3/3 (first frame after it, 0.36-0.41 s after the swipe start,
  already dark), `input tap` 0/7, the hero alone 0/8 in 2 s.

- **Live phase trial 1** (2026-12-12 ~21:05, floor 2, transmute-hold
  session, triton `~/obelisk-video/2026-12-12/phase-trial/`): auto period
  **0.600 s** that evening (sd 5 ms from 146 resets; 0.582 at 16:03), bar
  ramp 0.531 s x fill + 0.019 s (0.885 of the period), refill 0.481 s after
  a clear (sd 0.023). Worker latency on the arrival clock (capture 0.226 s,
  `adb` swipe call blocking 0.216 s): median 226 ms, the 70 prompt clears
  221 +- 22 ms; 12 of 82 presses cleared only later (up to 1.4 s).
  Analysis and fixes: archive/INVERTED_HOLD.md 12 "Live trial 1".
- **Live phase trial 2** (2026-12-12 ~21:37, same setup, Void drone fuel
  active - the pink spinning-top buff, which changes which ores load):
  period 0.600 s, refill 0.468 s, worker latency from the swipe call 239 ms
  (video); capture 0.236 s median (0.20-0.31), swipe call 0.197 s.
  archive/INVERTED_HOLD.md 12 "Live trial 2".

### Transmute hold (experiment, owner 2026-12-11)

- Inverted variant (Transmuter on auto, Plenty / Veinmorpher by hand at a
  sweepable interval): design in [INVERTED_HOLD.md](archive/INVERTED_HOLD.md), not built;
  experiments wait for the Jungle vein upgrade (owner 2026-12-12).

- Idea: Bomb of Plenty on the game's auto-fire, and the Transmuter fired at
  the same time in the bomb panel's **slow** fire mode, so both mark the
  rocks. If it pays, variations replace plain Plenty or Transmuter auto-fire.
- `TRANSMUTE_HOLD` (features/transmute_hold.py, live setting, Home card
  "Transmute hold"): `long` holds Fire (658,1413) with one finger
  (`core.tapper.hold_until`, `input motionevent DOWN` / `UP`) until anything
  else wants the screen; every sender now counts as a waiter on the input
  gate (`tapper.input_wanted`), so a star tap lifts the hold within one 50 ms
  poll plus one ADB `UP`. Each hold is capped at `TRANSMUTE_HOLD_MAX_S` and
  preceded by one Fire tap (v2.2.62: "Fire Bomb must be pressed before
  holding works"). `pulse` taps Fire once per auto-fire period;
  `alternate` taps Fire, then holds the mine field `TRANSMUTE_HOLD_MINE_MS`,
  once per `TRANSMUTE_HOLD_CYCLE_MS` (the hard-floor variant; clicks pre-empt
  bomb effects, so compare it with care).
- Bomb choice (owner 2026-12-11, "whenever we would choose either resource
  bomb (and the other isn't empty) we use this, with BoP in auto"): with
  `TRANSMUTE_HOLD` on, `bomb_policy.transmute_hold_pick` turns a policy pick
  of "early", Plenty or the Transmuter into Plenty on auto-fire, applied in
  `floors.manage_autofire` after every other rule and before the 3x
  Experience buff and the prestige's forced bomb. Not while Grainbow hunted or
  might hunt (its own Transmuter rule), not when either stock is empty or
  unread, and on a guessed floor only where Plenty is already applied. The
  switch logs `[FLOORS] auto-fire: Bomb of Plenty (..., transmute hold: ...)`.
  Exp-over-Transmuter (`early_or_exp`) still wins: it picks the Exp Bomb, not
  a resource bomb. The worker waits while the Transmuter is empty.
- Exp floor (owner 2026-12-12, live `68ce27a`, `EXP_MIN_FLOOR` = 60 live,
  `LIVE_KEY`, 0 = no limit): no Exp Bomb below it. The rule is a guard after
  all rows that can pick Exp (3x buff, star and value rows, Exp over
  Veinmorpher): below the floor the pick becomes the Veinmorpher when its row
  qualifies, else the resource bomb (the larger stock, or **Plenty alone
  under `DEEP_RESOURCE_BOMBS plenty`**, live `5bd9c50`'s
  `bp.resource_fallback`), else off. The substitute goes
  through guard 3's stock-known rule (`_unread_stock`): a pick whose charges
  were not read is never named, the slot is kept and the reason says which
  stock is unread. The prestige's
  forced bomb is exempt (row 1 is an input). Two things to know:
  - The table uses the **guess** on a floored-but-unread floor (`facts.floor`
    is exact else guess) and guard 7 runs after guard 1, so it wins over
    "guessed floor keeps applied": an applied Exp below the guessed floor is
    replaced. The owner asked for it ("A guessed floor uses the guess"); it
    only ever moves away from Exp.
  - The deployed live call passes `exact or floor` where `floor` already
    reads None off an exact floor, so **live never blocks on a guessed
    floor** while the table does. Base code, to be routed: `floors.py` line
    `bp.exp_floor_block(want, exact or floor, ...)` should read
    `exact or guess`. The reverse shadow mirrors live (the exact floor only),
    so the journal will show a table/legacy difference on a guessed floor
    with Exp below the floor until that lands.
  - `floors.star_exp` also returned False below the floor, so a Grainbow run
    put its Transmuter back; the shadow mirrored that gate.
- Trial forcing (owner 2026-12-11, "force on hold floor only"): the deep run
  rarely picks a resource bomb (star parks take the Veinmorpher / Exp), so
  `TRANSMUTE_HOLD_FORCE` `hold_floor` makes Plenty + the hold replace any pick
  on `DEEP_HOLD_FLOOR` in runs without prestige, not on a real star park or
  while a target farms (`floors.transmute_force_here`; the hold itself sets
  `star_floor_active` with `_parked_final` on that floor, which counts as not
  parked, as in `star_park_bomb`). The 3x Exp buff and the prestige's forced bomb still come
  after it. Set it back to `off` after the trial. Since review follow-up 2
  the switch only widens the pick on that floor: it never turns the hold on
  with `TRANSMUTE_HOLD` off, never suspends it elsewhere, and never acts in a
  run that prestiges (the table mirrors the legacy `transmute_force_here` /
  `transmute_hold_pick(on=..., force=...)` pair).
- Gates: Plenty in the auto-fire slot with "Stop" shown, mine HUD, known floor
  >= `TRANSMUTE_HOLD_MIN_FLOOR`, no rainbow, not paused, action lock free and
  no workflow waiting. A Fire input needs the frame to show the Transmuter
  selected (gold frame) **and** the slow mode icon: in Fire All mode two Fire
  taps would fire every charge. Setup (open the panel, select the Transmuter,
  cycle the mode button (658,1328) to slow, at most 3 taps) takes the action
  lock without waiting, at most every 20 s; the bomb rotation's Fire All
  helper undoes it every 10 min and the next setup redoes it.
- Cycle timing (owner 2026-12-12: "close to the 1.25 tick"): live, `alternate`
  managed ~87 Fire taps per 5 min. Measured per step: forced capture 185 ms,
  `read()` 10-40 ms, an ADB `input` call 27-40 ms (Fire tap ~0.14 s, mine hold
  ~0.84 s), and the cycle timer started after the capture with a 1.5 s
  default, so a cycle took ~1.75-2.1 s. On top of that the worker yields to
  workflows holding the action lock (~35-40 % of the wall time in that
  window: event_collect, floor_manager, craft_and_buy, buff_totem); that is
  intended. Fixed: the cycle runs from the start of the step,
  `TRANSMUTE_HOLD_CYCLE_MS` 1250 / `TRANSMUTE_HOLD_MINE_MS` 700 by default.
  The 5-minute summary reports the measured Fire-to-Fire interval
  (`cycle X.XXs avg over N`). No frame is reused (review follow-up 1, B2):
  the bomb rotation (Fire All every 10 min) resets the mode and the selection
  with no tapper input, so a 3 s-old verification could tap Fire in Fire All
  (the whole stock) or on the wrong bomb; every Fire tap now follows its own
  capture showing the Transmuter selected and slow.
- Logs `[TRANSMUTE_HOLD] ...`: start, each change of what it waits for, setup
  results, and a 5-minute summary (holds and seconds held, Fire taps, mine
  holds, skipped, gave way, setups, Transmuter / Plenty counts first -> last).
- Fire rates (owner, 2026-12-11): a single Fire tap fires one charge; Fire
  held in **slow** mode fires one per 1.25 s, the same as auto-fire (so a
  long hold doubles the marking: Plenty from auto-fire, the Transmuter from
  the hold, about 0.8 charges/s each); held in **rapid** mode it fires
  hundreds per second. Hence the slow-mode check before every Fire input.
  `pulse` defaults to 1250 ms to match. Selecting a bomb does not change the
  auto-fire slot (bomb panel notes), so Plenty keeps firing.
- Pulse clicks (owner 2026-12-20, [PULSE_CLICKS.md](PULSE_CLICKS.md), built on
  branch `feat/pulse-clicks`, off by default): after each phase pulse's auto
  landing `_click_burst` sends up to `TRANSMUTE_HOLD_CLICKS` manual mine
  presses at `mine_holds.HOLDS[0]` over gRPC (never adb), clamped before the
  next Transmuter tap and stopped by busy/input want/stop/frame expiry. The
  gate `TRANSMUTE_HOLD_CLICKS_GATE=marks` needs a fresh frame showing the set
  marked; other keys are `MIN_FLOOR` 73, `DELAY_MS` 40, `WINDOW_MS` 360 and
  `PRESS_MS` 0 = `TAP_HOLD_MS` (all `LIVE_KEYS`, summarized by the status tag
  `pulse@phase-40+c{n}d{delay}w{window}{x|g}` and the `clicks` trace event).
  `tools/click_trial.py run/analyze` patches the arms through the settings
  endpoint, restores on exit/SIGINT, and cuts panel/metrics/frames/trace by
  arm window into `report.md` and grids.
  - Live since 2026-12-20: n 4 from floor 77, with floors 77+ on the pulse.
  - Trial on floor 84, same day (PULSE_CLICKS.md "Trial results"): sets/min
    10.6 with no clicks, 13-15 at 2-3 presses per tick, 17.7 at 4.8.
    With clicks, refills land a median 324-442 ms after a landing (no clicks:
    356-481), before the next Transmuter, so there is no phase shift.
  - Owner: clicks after the marks keep the bomb effects.
  - On deep floors ores die one by one (vein rocks last), so the dark-share
    clear does not apply; use `click_trial.refill_metrics`.
  - Still open: the stage-2 `CLICKS_STOP=cleared` stop, and yield per set
    (the resource panel is too noisy over 4-min arms).

### Upgrades and Craft
- Upgrade costs are `have/need` with a bar icon, a coin icon (gold), or both.
  The "Upgrade Pickaxe" row (All Worlds Upgrade) costs Demonite.
- Per-row **Buy** is bright red when affordable (mean R about 165), dark when not (about 80).
- **Buy All** arms on the first tap (orange) and buys every affordable upgrade on the second.
- Craft page quantity buttons 1x and 5x (green = active); the game keeps the mode. In 5x the ratio column shows the cost of one press (5 bars).
- Scrolling (2026-11-27, 20 dumped frame pairs): a slow 400 px / 1000 ms drag
  moves the list 782-807 px (the game scrolls about twice the finger travel),
  so a page step is already about two thirds of the 1225 px list and larger
  drags would leave `list_shift`'s measurable range (about 975 px). The fast
  1100 px / 300 ms drag before reaching the top moves the list less than one
  slow drag (inferred from the number of confirming drags in the log). A
  120 px reference band also matched a similar row one row pitch (about
  345 px) away at 0.93 vs 0.95, which caused most "list position unknown"
  stops; a 240 px band measures 18 of the 20 saved pairs.
- Cycle timing (2026-11-27 20:17-21:04 log): a round took 60-80 s of Smart
  Craft's own time: 4 list walks (scan and buy pass for Upgrades and
  Workshop), each starting with 2-4 drags to the top, about 2.3 s per page
  (1.0 s drag, 0.8 s wait, screenshots of about 0.22 s). Bomb yields add about
  22 s every 45 s.
- The Upgrades list ends in identical "Unlock At Level N" rows; scroll
  measurement treats them as ambiguous ("list position unknown"), which ends
  the scan correctly.

- Two-cost Upgrades rows exist (2026-11-25 live: Pickaxe Crit Chance tin 0/2 + copper 10/2); their first cost icon starts at x=158, left of the single-cost icon (x=340). The cost-icon search area therefore starts at x=150 (was 180, which missed the tin cost). On 251 saved frames the wider area changed no other read.
- "Upgrade Pickaxe" (All Worlds Upgrade, first row of the list) changes its bar type with its level: adamant (11-22), Demonite 28/95 (2026-11-23), copper 10/15 at level 2/171 after the prestige (2026-11-25). Upgrades-page "Pickaxe Damage" rows were all Maxed then, so this row is the remaining pickaxe damage source.
- Free upgrade rows (2026-11-25 22:08, after the 21:51 prestige): "Upgrade Pickaxe - 1 > 3" showed "Free!" instead of a cost icon, with a lit Buy button (user: a prestige upgrade lowers pickaxe costs and, upgraded far enough, makes the first and sometimes the next levels free). Template `free.png` (removed with the worker): 1.0 on the row, at most 0.81 on locked "Free Bomb Chance" rows. The row has no level box at level 0. Frame: `tests/data/targets/upgrades_pickaxe_free.png`.
- Pickaxe priority live (2026-11-25, after the 20:49 prestige): Upgrade Pickaxe went from level 0 to 14 in 55 min, bought first in each round.
- Pickaxe bar sequence seen 2026-11-25 (prestiges at 07:35 and 09:19): tin to level 2, copper 2-4, mithril 4-6, adamant 6-8, runite 8-10, then citrine (inferred from the next costs). Level 9 -> 10 (runite 50) waited 55 min (08:20-09:15) because runite ore was short and the floor trips went for the larger citrine/adamant shortages; level 2 -> 3 (copper 15) waited 17-30 min with 500-900 copper ore in stock because `next` crafted copper for the cheaper rows (2, 4, 8, 10, 12, 14) one purchase per round, and rows were bought in icon order (y=843 before 397). Fixed 2026-11-25 (pickaxe priority).
- 2026-11-25: the pickaxe was not upgraded for hours: `next` mode took the cheapest copper need (Crit Chance's 2, met with 10) and ignored the pickaxe's 15, and Crit Chance itself waited for the unseen tin. Fixed: unmet needs only, wider cost area.
- Each Upgrades row costs either bars or gold (coin icon, e.g. Pickaxe Crit Damage 0/60, Free Bomb Chance 0/80); no row with both was seen on 30 saved rows (2026-11-24). Gold rows have the same Buy button (bright red = affordable).

- Level boxes: Upgrades rows show "level/max" (e.g. 5/10, 6/171) above the right end of the row, 82-90 px above the cost icon top, x 690-830; rows at level 0 show no box. Workshop rows always show one (0/1, 2/4), 84-92 px above. Read by the digit reader (`features/screen_readers.py`, 2026-11-24 frames).
- 2026-11-24 12:51-13:00: every buy step ended at "gold Buy at y=672 had no visible effect -> stop buying" (a lit gold row whose purchase the averaged cost-text check could not see), so no bar upgrade was bought. Fixed: level-box check, polling, skip only that row.

### Workshop (Permanent -> Workshop)
- After a prestige (floor 5, 2026-11-24) the Craft page has no rows for adamant/amethyst/citrine/runite/topaz (inferred: their searches failed while mithril's row was read); each search cost 9-14 s per round until such bars were remembered as not craftable for 5 min (30 min at first; the user: new ores unlock often).
- "Unlock At" rows: `unlock_at.png` scores 0.857-1.0 on locked rows; the label "Bomb Of Plenty Unlocked" scores 0.79, hence the extra rule "below every Buy button".
- The third cost column renders digits one sub-pixel shifted; its '4' (and, 2026-11-24 13:00, its '3': `digits/3_4.png`, "263/", "39/") matched no reference clearly, so every third-column cost with a 4 (amethyst/runite/citrine "14/", "74/") was unreadable and the row skipped (248 times in one log, 2026-11-24). Added `digits/4_3.png` from a live frame; on 239 saved frames only the failing frame's reads changed (both rows now read). Regression crops: `tests/data/screen_readers/`.
- Header "Spend Bars on Permanent Upgrades!"; rows cost up to three bar types,
  each shown as an icon with `have/` on one line and `need` below (grey text).
- Rows seen 2026-11-23: Basic & Chain Damage (Mithril 85, Adamant 68, Runite 51),
  Chain Bomb Amount (Adamant 211, Runite 169, Citrine 127), Unlock Infinity Bomb
  (Runite 350, Citrine 300, Amethyst 250), Plenty Bomb Ore Multi (Citrine 300,
  Amethyst 250, Topaz 200); below them "Unlock At Obelisk Level 5..8".
- Upgrades are permanent. Priority chosen by the user: regular Upgrades first,
  Workshop with what is left.
- Three glyph variants (`1_3`, `1_4`, `2_3`) were added from Workshop text.
- 2026-11-27 (live frame `tests/data/skill_tree/workshop_cherry.png`):
  Chain Bomb Amount 4/4, Infinity Bomb Unlocked 1/1 and Bomb Of Plenty Ore
  Multi 3/3 show a green **Maxed** button instead of Buy; below them
  "Unlock Cherry Bomb" 0/1 (amethyst 600, topaz 500, obsidian 400), then
  "Unlock At Obelisk Level 6, 7, ...". Maxed rows have no Buy button, so a
  page of them must not end a scan. Bar icons can match a few px off their
  true position (topaz +2 px), so the cost text boxes start at icon x + 49.

### Lootbug popup
- Current layout (68 saved frames, 2026-12-03..24, 900x1600): "Buy Checked" at
  (409, 617), below it one row per offered gem reward, 77 px apart from y 716
  (checkbox x 90, icon x 159, count "3x", text, Buy 1x, Buy All). An empty box is
  flat gray 55 inside, a tick is >= 51 % white. Loot messages scroll over the
  rows for a few seconds and dim or hide them. Buy Checked with a total of 0
  closes the popup normally (seen 2026-12-24 01:27:04). The game remembers ticks.
- Rewards seen: Game Speed 2x, Star Spawn Rate 2x, Auto-Catch +100%, Vein Spawn
  Rate 3x, Ore Income 2x, Bomb Recharge 10x, Cherry Charges, Item Chest, Relic
  Chest, Arch Banked Seconds, Fishing Ticks +19 (first seen live 2026-12-27,
  green arrow icon, 32 gems; template `images/Lootbug/rewards/fishing_ticks.png`
  cut from `tests/data/lootbug/popup_fishing_ticks.png`: own row 1.00, best
  other icon 0.33, best other reward icon on its row 0.41). Never seen here, so
  not in the settings: 2x Highest Stage (wiki, Lootbugs page, read 2026-12-24).
  To add one: a `LOOTBUG_REWARDS` row in `config/registry.py` and its 52x52 icon
  in `images/Lootbug/rewards/`.
- 2026-12-27: before Fishing Ticks had a template, 55 popup reads that day
  (05:25-15:41, at most one a minute) hit an unknown row: 26 at y=870 (best
  icon score 0.408), 20 at y=793 (0.398), 8 at y=716 (0.399), 1 at y=947
  (0.399), all `checked=True`, and each waited out `_TICK_MAX_UNREADABLE` x
  0.5 s (about 3 s) before buying without it. At 15:07 the popup (frames
  0108-0116, 15:07:48.4-50.0; rows Ore Income 12, Arch Banked Seconds 22,
  Fishing Ticks 32, all ticked, Buy Checked 66) **closed between frame 0116
  (15:07:50.014) and 0118 (50.548)**: 0118 shows the three rewards applied
  ("+4:58 Double Ore Income", "+959 Archaeology Banked Seconds", "+19 Fishing
  Ticks"; gems 1521 -> 1455). The old loop read the missing popup as two more
  "not rows" waits (0118, 0120) and returned False at 15:07:51.608 ("reward
  checkboxes not as set -> retrying"), though nothing was mis-set. The
  bundle's `inputs.jsonl` (73 records) ends with the Lootbug tap itself
  (`swipe 487 809`, `features/lootbug.py:_click:93`, 15:07:46.395; log
  15:07:46.364 "tap lootbug at (490,805) jitter=+/-4px") and has **no record
  after it** up to the bundle (15:08:03.7), so the Buy Checked tap that closed
  the popup was **not this bot's** (source unknown). The bot then spent 4
  attempts on the empty mine (Buy box score 0.274-0.284) and at 15:08:03.729
  reported exhausted -> incident + workflow error although the purchase had
  succeeded. Now the first fresh frame without the popup returns "gone"
  (`_apply_reward_choices` logs "popup closed while reading reward rows ->
  nothing left to set") and `_buy_when_visible` ends the run as `no_lootbug`
  (no Buy retry, no incident).
- 2026-12-27: the three other failed lootbug runs that day (05:44:08,
  06:45:58, 10:46:12; their bundles are gone) never saw the popup: attempt 1
  scored 0.16-0.34 two seconds after the tap and all three sat at a floor
  change (banners 27->30 at 05:43:46-44:04, 12->16 at 06:45:43-55, 43->44 at
  10:46:04). The next run bought: 05:44:18 tapped a Lootbug at (488,812),
  06:46:17 tapped the one still at (490,812) (the watcher had hit it at
  06:45:59 and 06:46:16), and 10:47:20 found the "open Buy dialog" at
  (409,617) and bought, so that tap's dialog had opened after the 60 s
  suppression. The two "exhausted" lines at 14:14:40 and 15:05:17 are the
  banked-lootbugs path (`loot_all` then a Buy search) and count as `banked`.
  Fixed 2026-12-28 after the pattern recurred (watcher escalation, two
  exhausted bursts in the 08:00 hour that day, frames confirmed no popup ever
  opened): `_buy_when_visible` now re-detects the Lootbug on a Buy-box miss
  and re-taps it if still visible, instead of only retrying the Buy search.
- Open: more than 9 rewards at once (a large bank) may scroll; only the 9
  visible rows are read. A box that is already right leaves no log line, so the
  log cannot tell "already set" from "not offered".
- Older layout, two offers (the points below):
- This setup shows two offers: a free one (green **Free** button, centre about
  (283, 881)) and the same bonus for longer at 15 gems (red button). Offers
  vary (Gems +2, Game Speed 2x, Ore Income 2x); the buttons do not.
- The popup X sits at about (450, 1034); a 15 s timer closes it otherwise.
- The shipped `lootbug_buy_bonus.png` ("Buy Checked") belongs to another game
  layout and scores about 0.15 here. Local settings use
  `Lootbug/lootbug_free.png` (ROI 150,780,420,980) and `LOOTBUG_CLOSE_POPUP`
  with `Lootbug/lootbug_popup_close.png`. The paid offer is never tapped.

Timing (2026-11-24): a lootbug could stay on screen for minutes. Scans ran only every 180 s, and when one was seen the feature needed the action lock and retried every 15 s without waiting for it; bombs and other features kept winning (255 postpones in one log, e.g. 10:33:41-10:35:57). The run itself (bug tap, Free/Buy, X) takes 6-8 s, mostly the fixed waits `LOOTBUG_POST_CLICK_DELAY_S` (2 s) and `LOOTBUG_BUY_RETRY_S` (3 s). Now: scan without the lock every 15 s, wait up to 45 s for the lock when a bug is visible, re-detect on a fresh frame after waiting.

### Freebies (Store -> Freebie Pack)
- Claim works with the shipped templates. The shipped `close_menu.png` (white X,
  thick border) scores about 0.71 here, so the shop stayed open after a claim.
  `FREEBIES_CLOSE_TEMPLATE` is now configurable; local setting
  `workflows/menu/close_menu_tpl.png` (1.0 on the shop screen).
- The pack showed 5 gems (gems 372 -> 377), while `FREEBIES_DIAMONDS_PER_CLAIM`
  is 28, so gem statistics overstate. The pack banks up to 2 claims; the
  feature claims one per cycle.
- 2026-11-27 (user and live frame `tests/data/freebies/store_freebie_pack.png`):
  Main menu -> Store (Permanent row, tile at about (166,400)). The Store
  opens with "2x ... Income" offers, then "Resource Packs": the
  **Freebie Pack** row shows a refill timer ("3:27"), "Banked: 0/2", the
  contents (5 gems, 1 item chest, 10% relic chest, 10% skill bit) and a
  Claim button: dark red when nothing is banked, **green** when packs are
  banked (live frame `tests/data/freebies/store_banked_lit.png`, "Banked:
  2/2", "Full in: 0:00"; the red-channel check first assumed failed every
  visit). A claim lowers "Banked" at once (2 -> 1 -> 0 within about a
  second, no popup); two claims raised gems 1341 -> 1351 (2026-11-27 20:57). Below: "Full in: 13:27". One claim per 10 min, two banked at most.
  The bottom-right shop icon sometimes shows a promotional sale instead of
  the Store, so the feature goes through the menu. `read_text` reads the
  banked "0/2"; the timers (hourglass, ':') do not read. The user claimed
  one pack by hand: gems 1332 -> 1337.
- 2026-12-05 (owner, live frames): the bank cap is now 13 (statue gilds add
  "Banked Freebie Cap"), and one Claim tap takes every banked pack. The
  bottom-right shop button is a **freebie gauge**: red with a green fill from
  the bottom proportional to banked/cap; when full it turns fully green with
  a chest and red "!" icon (`tests/data/freebies/mine_gauge_*.png`). About
  06:30 new Store offers ("Gotta Go Fast Bundle", a timed Founder's Bundle)
  pushed Resource Packs down: the Store now opens with the Freebie Pack label
  at y 1445 and its Claim button under the bottom toolbar (y >= 1470), which
  stopped all claims until `fix/freebie-gift`. The toolbar also cuts the '/'
  of "Banked: 13/13".
- 2026-12-05 09:00 (live): one Claim tap took all 13 banked packs (Banked
  13/13 -> 0/13, `tests/data/freebies/store_after_claim_0_13.png`). The pack
  now gives 10 gems, 1 item chest, 32% relic chest and 12% skill bit; the
  refill timer showed 3:16 per pack and "Full in: 42:53" for 13.
- Owner rule (2026-12-05): prefer passive main-page indicators over
  periodic navigation; a watcher on frames the bot already takes is the
  ideal case. Freebies now follows the shop-button gauge
  (`fix/freebie-passive`); apply the same rule to other features.
- Open: the left HUD column (about (50,440)) shows a faded wrapped-gift icon
  with a count (121 on 2026-12-05 00:00, 176 at 08:50). It is not the
  Freebie Pack; what it is (December event gifts?) and what a tap does are
  unknown. Needed from the owner: a screenshot after tapping it once.

### Sell page
- A row's own **Sell** button sells **one** ore per tap.
- **Sell All** sells every unlocked row; first tap arms it (orange), second tap sells.
- 2026-12-09 (v2.2.61): the Sell All button (about 612-755 x 1392-1458) shows the total sale value ("$19.1e9", orange "$21.1e9" when armed); the "Toggle / Sell All:" label left of it is the stable template. Drones page Upgrades tab: "All Drone Upgrades Maxed!", 1.35e6 drone points held; drone suits below cost drone points (Veinseeker 1.00e6 affordable, Starburst 2.50e6, Elixir 5.00e6, Void 10.0e6); not bought by the bot.
- The box left of each row locks it: row dimmed, Sell button dark (mean R about 51 vs 172). Locked rows are skipped by Sell All. Lock state persists.
- 2026-12-09 19:20 (v2.2.62, tried with the bot paused, state restored): the two buttons bottom left are **Lock All** (closed padlock, about (166,1425); Sell All then shows "$0") and **Unlock All** (open chest, (266,1425)); one tap on a row's lock box (x 80, 19 px below its "Sell <ore> for:" line) toggles that row. **Quick Jump** (top) second button (538,135) scrolls to the "World 2 Ores" header: Lapis to Crabrock visible, Hailstone and Frostbite after one scroll (rows exist up to the deepest ore seen). The row labels match dimmed (locked) and normal alike (scores 0.91-1.00 own row, <= 0.77 others). The owner had locked Sandcasium (restored). A row's count box shows the ore count and its value ("84" / "1.83e6"); after a Craft All only remainders are left. Measured: the Sell All total on a World 1 star floor at level 158 grew ~2e9 per minute ($6.30e9 -> $8.38e9 in ~1 min), against ~0.3e9 per minute of HUD (Midas) gold.
- Contracts page 2026-12-09 19:25: Ore Sell Price +15 % was 5/12 (+75 %, next 174 contract points; the owner bought it by hand); the current contract wanted 4.16e6 Meteorite bars (contract 469, 545 points).
- The digit reader cannot read most multi-digit counts on this page (different glyph rendering); sales are verified by a change of the count box instead.

### Prestige buffer: the Exp hold model (2026-12-09, saturn)

Measured on the level-162 run (prestige 19:47:30, manual by the owner;
temp/metrics.csv, bot.log), model in `tools/prestige_hold.py`:

- Exp Gain 24 at 20:41:38 (54 min). The gate could have opened at 20:24-20:31
  (one level bought 20:24; the 20:31 pass missed the row, template fixed
  ~20:35), so ~42-44 min is the normal arrival.
- Floor 54 with the Exp Bomb: ~88e12 XP/min at Exp Gain 24, ~118e12 after a
  Buy All took it to ~33 (20:54-21:02; ratio 1.29 = 5.95 / 4.60). Without
  the Exp Bomb on 54 at Exp Gain 0: 2.8e12 (20:34-20:41), so ~7x less.
  Floor 34 star park with the Veinmorpher: ~3e12.
- XP per level: cumulative XP to leave level L is 250 x 1.2^L (163 reached at
  1.70e15). PP grows 1.084^L, so PP ~ XP^0.442.
- Exp supply: regen 12.7-14.5 charges/min (held, no rotation); the
  battery/D20 rotation (`bomb_basic_rotation_all`, every 19-33 min) adds
  ~220-380 each (20:10 +~376, 20:30 +354, 20:55 +~223, 21:26 +244), ~11/min.
  Firing burns ~85/min gross (net -72 between rotations).
- Results (arrive 42 min): with unlimited Exp the best level is 166-168
  (flat to 170, -5 % at 172, x1.37 vs the 162 run); with a stock S at
  arrival the best level is where the charges run out (S 1000 -> 162,
  1460 -> 164, 1823 -> 165-166, 2500 -> 167); two levels past that cost
  ~10 %. Steady state (no carry-over): a run makes ~24.5/min x run length,
  which lasts ~17 min of hold, about level 162-163.
- Inference: the remaining lever is the arrival time (54 -> 42 min is worth
  ~17 %); gold income was inflated by the owner's Midas drone fuel.

### Happy-Bot level-ups and surplus Exp (analysis 2026-12-11, saturn)

Owner 2026-12-11: the Exp Bomb sits at its cap and pets-mode runs waste it;
spend surplus charges on short World 1 runs for Happy-Bot, accepting fewer
prestige points. Model: `tools/happybot_model.py`.

- Wiki Pets (read 2026-12-11): every level-up at level 100+ rolls for a
  Happy-Bot level; the chance table lists 1/400, 1/800, 1/1200 ... 1/7600 for
  pet levels 2-20 (1/(400 x (n - 1)); the page does not say whether the value
  is for reaching or leaving that level). Effect: T4 Artifact Cap +1 per
  level. The Unhappy-Bot skin (pet level 5, 1800 gems) adds +15 % chance and
  Contract Upgrade Cap +1. The account had Happy-Bot 3 on 2026-12-10 and 4 on 2026-12-11 (owner), so
  levels 4-10 need ~14,000-16,800 level-ups at 100+.
- Exp cap: the stock read 2573 from 07:24 to 07:37 (metrics `bombs.exp`), and
  pets runs (prestige 163, ~50 min) end with ~2000 charges left.
- Pets runs now give ~1.2 level-ups at 100+ per minute (63 per ~51.5 min;
  `tools/xp_rates.py --runs`, 13 runs 2026-12-10/11). A run to 163 spends
  ~91 % of its XP from level 100 on levels 150-163, and the Exp Bomb only fires
  after Exp Gain (floor 49+, `floors.econ_override`).
- Model result (unverified): fire the Exp Bomb on World 1 floors and hold
  floor 42, prestige ~130-140 (runs of 9-15 min) gives ~2.3-3.2 level-ups per
  minute, about 2-2.6x now. Firing from level 120 roughly pays for itself
  (charges fired <= supply per run); firing from level 100 uses ~1.5-2x the
  supply, which the surplus pays for a few hours. Pushing the prestige level up
  with surplus charges lowers the rate (each level costs x1.2).
- Main unknown: the Exp Bomb multiplier on floors 20-42 (measured 10-30x at
  35-44 on 2026-12-03, ~40x on floor 42 at 140-149 on 2026-12-10, n = 4; none
  below 35). It moves the best prestige level between ~130 (10x) and ~140 (30x).
- Costs: prestige points per hour ~40-50 % of now (PP x1.084 per level); no
  World 2 bars, so the Dwarf quest (World 2 base upgrades) stops.
- Needs a code change: in pets mode `PETS_PRESTIGE_LEVEL` alone would not fire
  any Exp (the Exp Gain gate never opens before floor 49).
- Owner 2026-12-11: built as floor mode `happybot` (no floor cap; World 2 when
  the run gets there, for faster Exp and some Dwarf XP). Pure or hybrid: the
  pets runs give ~1.1-1.4 level-ups per minute, while the same runs' own
  curves give ~1.7 for a prestige at 120 and ~1.5 at 130 without any World 1
  Exp (level 120 at ~9 min, 130 at ~12-16; CHANGELOG 2026-12-10), so short
  runs win even when Exp runs low; the mode is pure, and the stock only moves where the bomb starts.
  A charge's extra XP scales with the floor's own XP (~2e10/min on 22, ~9e11
  on 42), so a short stock waits for floor 30 (`HAPPYBOT_EXP_FLOOR`) and a
  surplus (>= `BOMB_EXCESS`) starts on 22 (`HAPPYBOT_EXP_EXCESS_FLOOR`). Each
  prestige is reviewed with `tools/run_review.py`; going back to pets while
  the stock rebuilds is only worth it if the reviews show bomb-less short runs
  below the pets rate.

### Pet skins, quests and skills for the current goals (2026-12-11, research)

Owner 2026-12-11: Happy-Bot is level 4 (owner); buy Unhappy-Bot (1800 gems)
at level 5. Wiki read the same day (MediaWiki API: Skill-Tree, Cards, Pets;
the pages are marked v2.2.23, gem prices match the game's 2026-12-08 skins
screen):

- Skills: "Have You Tried Getting Luckier?" (22 points, Obelisk 17): all pets
  level-up chance +15 %, chest meter fill 15x; it was not in the 2026-12-08
  maxed list (ownership not checked). "Tons Of Damage" (36, Obelisk 23):
  pickaxe x2, ultra crit +15 %, Exp +100 %. "Who's Asking ..." (32, Obelisk
  20). Polychrome ("rainbow") cards: "This Is Gonna Take A While.." (40,
  Obelisk 26) unlocks them; a card must be gilded first, then 10 Polychrome
  Shards; shards drop at the polychrome card odds (World 1 ore 1 in 5e9
  against 1 in 5e6 for the card), and every pet level-up gives one. Poly
  ore/bar/vein/star card 2x against 1.5x gilded. "Polychrome Power" (50,
  Obelisk 26): +0.03x pickaxe, ore sell and Exp per poly card.
- Skins: Whale Meltdown Moby (1600) -2 gems per gem lootbug buy; the bot made
  36 lootbug buys in 5 h on 2026-12-11 (bot.log), ~170 a day, so ~340 gems a
  day (inferred: every buy paid in gems). Totem Marshall (1700) +2 % Rainbow
  Vein chance, Totem level-up +15 % (Totem levels on golden vein depletion;
  9 -> 10 plus Happy-Bot 10 make the 90 total pet levels for the Leprechaun,
  2750 gems: game speed +1.5 %, golden floor multi +1.25 %, rainbow floor
  +0.25 % per level, levels on rainbow floor clears). Penguin Monarch Waddle
  (1400) ore sell +50 %. Axolotl Dorp (1500) fuel duration +10 %.
- Quest skins (base XP, multiplier): Crab (1500) "Trigger Battery Cap
  Increases" (25, x2), Plenty and Exp Bomb multiplier +0.5x per rank; ~5200
  battery bombs a day (metrics `bombs.battery`, 2026-12-10/11) at 0.1 % make
  ~5 triggers a day. Duck (2500) void portal rainbow veins (no Void drone).
  Rabbit (3000) contracts at 750+. Penguin (3500) Golden Rainbow floors
  (Grainbow off). Axolotl (4000) relic chests (Archaeology fragments +3 %,
  supernova +3 % per rank).

### Pets, skins and skills read in game (2026-12-11 ~09:20, saturn, bot paused)

- Gems 1306 (5321 at the 09:17 prestige; the owner bought the Axolotl quest
  skin, 4000, for Archaeology). Skill points 27, skill bits 30.
- Pets: Total Pet Levels 84; all eight first pets 10/10 including the Totem
  (Kexxy the Totem); Happy-Bot 4/10, "Level Up: 1/984 chance on level up at
  Level 100+", "Rolls since last level up: 401" (the game counts rolls); next
  pet slots at 90 (Leprechaun) and 100 total pet levels.
- Quests: Crab rank 2/10 (2/100; Plenty and Exp Bomb Multiplier +1.50x),
  Dwarf 5/10 (399/6615; PP +72 %, floor clear -12 %), Whale 1/10
  (2503/2900), Axolotl 0/10 (0/250, unlocked); Duck, Rabbit, Penguin and
  Totem need their quest skins (Totem quest skin 5000).
- Skins owned: Crab, Dwarf, Duck, Rabbit skins; Crab, Dwarf, Axolotl, Whale
  quest skins. Not owned: Penguin, Axolotl, Whale (Meltdown Moby 1600, owner:
  "soon"), Totem skins; Duck, Rabbit, Penguin, Totem quest skins.
- Skill tree (read-only crawl, `~/scratch/obs/sk_crawl.py`: taps each owned or
  buyable node and OCRs its panel with tesseract): owned include Have You
  Tried Getting Luckier? (pets +15 %), Stonks, Gasoline Guzzler, Wait My
  Ultra Crits Can Crit?, Optical Phenomenon, PP Go Up, Easy Progressor, Do
  These Upgrades Ever End, Y'all Got Any More Of Them Veins?. Buyable: Who's
  Asking For All These Bars? (32; 5 points short). Tons Of Damage and This Is
  Gonna Take A While.. are not reachable yet (locked nodes are not read).

### Gold economy and Exp Gain (2026-12-09, saturn, v2.2.62)

- **Exp Gain (World 2 row, Sandcasium bars + gold, unlocks at level 125, cap 100) is a separate multiplier, x(1 + 0.15 L)** (owner, Stats page): total Exp Gain 1452x with L0, 2324x with L4 (x1.60), 6683x a couple of minutes later (x4.60 = L24). Sandcasium drops only on floors 49 (80 %) and 50 (50 %), so runs that prestige at 149-150 around floor 48-50 bought it late or never; the 2026-12-08 prestige target (149) was fitted to XP rates without it. Same run after the buys (18:40-18:48): 33-44e12 XP/min on 49-51 with the Exp Bomb, 7-10e12 on 52 without (old model: 5.65e12 / 2.4e12 on 52). Level 153 came 38 min into the run.
- World 2 Upgrades at level 148, floor 48 (frame `tests/data/metrics/upgrades_w2_rows_gold_1.33e9.png`, HUD gold 1.33e9): Bomb Damage (Lapis) L25, next 1.39e6 bars / 3.02e9 gold, 13.1e6 bars held (gold-blocked); P.Dmg Per Statue (Twinklestone) L14, next 101e3 / 350e6, 3.04e6 held; level-1 costs (bars / gold): Exp Gain 1615 / 8.75e6, Ultra Crit (Clamite) 6460 / 47.2e6, Bar Output (Thunderstone) 8075 / 50.7e6, Omega Crit (Crabrock) 9690 / 54.2e6, Bomb Ultra Crit (Hailstone) 11305 / 68.2e6. **Gold, not bars, limits the World 2 rows.** Wiki cost formula (Upgrades page): base x N up to level 10, base x 1.3^(N-10) x N after; it gives Exp Gain cumulative ~1.65e6 bars / 8.9e9 gold for L20, 7.8e6 / 42e9 for L25, 36e6 / 190e9 for L30. Inference (unverified): Midas income on floors 49-51 is of the order 1e10 gold/min, from the owner's L0 -> L24 in a couple of minutes.
- Early in a run (level 95, frame at 18:08) World 1 rows cost 22-36 bars and 150-625 gold against 0.6-20e6 bars held per type: the row caps bind, not the bars. 2026-12-06 stats export (a deeper run): every capped World 2 row was maxed; the uncapped rows were Bomb Damage 37/50, Statue 37/100, Exp Gain 32/100, Statue 2 34/100.
- Drone points: 4.40e9 gold bought +6143 points (frame `tests/data/prestige_prep/drone_upgrades.png`), about 716k gold per point; the wiki calculator charges n (c + n/4) gold for n points at price c (+1 gold per 2 points bought). Starburst Suit (2.50e6 points) needs ~2.15e6 more, about 2.7e12 gold.
- Contracts ask for World 1 bars until 2500 contracts are done (wiki). Contract upgrade levels stopped changing after level ~145 in the 2026-12-09 runs (metrics `contract.*`); contract floor trips still ran late (18:34 and 18:44 to floor 5, 17:56 to 42).
- Ore value: price per ore (wiki Sell, x `ore_sell_price_multi` 747 for this account) rises ~15 % per ore in World 2 (Lapis 5.30 ... Hailstone 19.39; World 1 ends at Cranium 3.80); ore per bar 100 (Lapis) + 10 per ore. Every rock drops the same base amount, and below floor 55 floors clear once per tick, so gold per minute during the climb follows the price. The "$19.1e9" Sell All seen at 17:09 was ~4 min of Demonite challenge farming on floor 18 with Plenty, not a deep-floor rate.

### World 2 row caps and hidden maxed rows (2026-12-15, saturn `temp/upgrade_rows.jsonl` 2026-12-14 15:40 to 2026-12-15 14:00)

- Caps this game shows (`upgrade_rows.KNOWN_CAPS`): Bomb Damage 47; P.Dmg Per Statue, P.Dmg Per Statue 2 and Exp Gain 97; Golden Vein Chance, Pickaxe Ultra Crit, Omega Crit and Bar Output 13 (no level above 12 was ever read; the wiki's 16 for Golden Vein Chance and Bar Output does not match); Pickaxe Super Crit, Bomb Ultra Crit and Lootbug Loot Multi 18. Increase Upgrade Caps (+1 per level, never bought yet) can raise them.
- The cap reader took an 8 for a 0: "16/10" Bomb Ultra Crit and "13/10" Lootbug Loot Multi are 18 (the cost-font finding above). Fixed 2026-12-28: `upgrade_rows.level_cap_at` reads the box with the cost font first (min score 0.85, then 0.80; the box border reads as a leading point or slash) and falls back to the hud font. Verified on the 29 level boxes of the 2026-12-28 19:07 Upgrades scan, transcribed by eye at 3x.
- One Buy All pass takes a 13- or 18-cap row from 0 to its cap; the game hides it before its level box (drawn from level 1) was ever read, so `maxed_rows` credited 0. Per finished run the stored `w2_total` had a median 87 against 142 rebuilt with the known caps (57 runs, 5086 vs 7862 levels).
- A row missing from a "complete" scan far below its cap is a missed read, not a maxed row (Exp Gain and P.Dmg Per Statue dropped out of the 15:40-16:20 scans on 2026-12-14, before the heading-anchored scan): `maxed_level` credits the cap only within 20 levels (`MAX_MAXED_JUMP`).
- Per-run report: `python tools/w2_upgrade_report.py [--rows]` (run splits from the level drops in `temp/metrics.csv`).
- By Buy All setting (whole runs only, `--since/--until`; strategy `pets` throughout):
  - Buying limited (`EXP_GAIN_TARGET` 24, 2026-12-14 16:21-20:21, 11 runs): no W2 level by minute 16 in any run; median 31.5 by minute 18; the final median of 130 comes mostly from the pets prestige's own Buy All. 294 levels per hour.
  - Always Buy All (20:21-04:28, 21 runs): first level at minute ~8-9; median 43 by minute 10, 78 by 14, 104 by 16, 123 by 18, 135 by 20; final median 138; 427 per hour.
  - Buy All with the Exp Bomb gated on Exp Gain 24 (since 2026-12-15 05:09, 19 finished runs): median 42.5 by minute 10, 73.5 by 14, 94 by 16, 119.5 by 18, 134 by 20, final 150 in longer runs (median 24 min); 362 per hour. Three runs (10:08, 10:47, 12:42) bought nothing until minute 15-28: star-buff parks held floors 23-30; without them it matches the window before.
  - By floor (`--floors`, both Buy All windows): the first levels are bought on 43-44 (Bomb Damage and Pickaxe Super Crit, ~40 levels); 45-48 add ~20 per floor (Golden Vein Chance maxed on 45-46, P.Dmg Per Statue from 47-48); 49-51 add 20-40 (Exp Gain and Pickaxe Ultra Crit from 49, Bar Output on 51-52); from 52 little (Omega Crit on 53; Bomb Ultra Crit and Lootbug Loot Multi only on 55-56). The pets prestige's Buy All adds a median of 0-3.
- What limits buying (cost lines of 222 scans, 2026-12-15 05:36-14:20, `upgrade_rows.shortfall`): bars, in almost every scan and on every World 2 row; gold alone blocked a row twice (Bomb Damage on floor 43, just after arrival). Gold left before the pets prestige's Buy All: median 2.6e12 (48 prestiges since 2026-12-14 20:21), and that Buy All spends a median 0. Gold is not the limit; the bars of each floor's ore are.
- Owner 2026-12-16: the **Triple Contract Chance target is level 15**, not 20 (~1.79e10 Rafflenium Bars and 5.13e12 gold from 0, ~9 h on floor 65 at ~2e9 bars/h); built as `target_upgrade` page `upgrades` ([UPGRADE_TARGETS.md](UPGRADE_TARGETS.md)), step "Triple Contract Chance 15" in `config/config_workflows.py` (enabled 2026-12-16). Gold is not a constraint; while armed, Craft + Buy stays pickaxe-only on every floor to keep Buy All from spending the target's Rafflenium on other rows. Review round (PR #101): a hidden row completes only when the wanted level reaches the row's known cap (highest of read now, this run or `KNOWN_CAPS`; an unknown cap never completes); run-upgrade levels are stored under `_upgrade_levels` (separate from legacy `_level:<name>`); incomplete scans never count as row-not-found; unread level/bar cost never arms; cached bomb counts are cleared before each arming read; `farm: false` and empty `level` are rejected; cancellation stops between frames, swipes and the Buy tap; target lookup and `_step_active` search all workflows and the armed page is saved with the armed identity across restarts. Calibrated 2026-12-16 at level 177 (frame `tests/data/metrics/upgrades_w2_triple_contract_2_20.png`): the row's crop is tracked, and its Buy button spans x ~687-820, y row top+3..top+93, so (760, 48) is inside it; the button is dimmed while the bar cost is not met. Buy All buys this row too (it read 2/20 at the first scan after level 175, before the target armed). Not yet seen live: one tap of the row's Buy.
- Rainbow Vein Chance (World 2 row, unlocks at player level 195, +0.25 %/level, cap 30): live frame 2026-12-17 ~04:53 at player level 196 (frame `tests/data/metrics/upgrades_w2_rainbow_vein_chance_4_30.png`) reads **4/30, Cyrogem Bars 495e6/1.56e9, gold 101e12/620e9** (row top 962). Owner target 15: the formula gives 0 -> 15 about 9.0e10 Cyrogem Bars (8.6e10 from 4) and 3.6e13 gold, ~40 h at 2e9 bars/h. `ore_map.best_floor(["Cyrogem"])` is floor 71 (80 % Cyrogem / 20 % Pinnaclite, game speed -25 %); floor 72 is 50/50 with Pinnaclite; **floor 70** (50/50 Blood-Onyx/Cyrogem) has no speed penalty, owner asked to farm there. New optional `farm_floor` step field (page `upgrades` only, 1..999) overrides `ore_map.best_floor`; step "Rainbow Vein Chance 15" queued after "Fuel Save Chance 13". Crop `w2_rainbow_vein_chance.png` scores 1.0 own row, <= 0.39 other rows, <= 0.57 other crops (`w2_golden_vein_chance`). Not yet seen live: this target arming and buying.
- Plenty (minutes with `autofire_bomb` = plenty on floors >= 41, one sample a minute): at most 1 minute in 31 of 40 Buy All runs. Within the gated window (05:09 on, star-park runs left out), 7 runs with >= 5 Plenty minutes against 9 with <= 1: same by minute 14-16 (74 vs 74, 92 vs 100), then 137 vs 116 at 18, 154 vs 130 at 20, 170 vs 135 at 22, final 170 vs 150 (+13-26 %). Small samples, and the Plenty runs are not chosen at random (the gate fires Plenty while Exp Gain is below 24).
- Prestige timing for W2 levels per hour (median total at a mark / mark): 258/h at 10 min, 334 at 14, 390 at 16, 410 at 18, 405-411 at 20-22, 390 at 24. The rate in the last 2 minutes drops below the average after minute 18-20, so the optimum for W2 alone is ~19-21 min of run time; earlier is worse (minute 0-8 buys nothing, a fixed cost). Window B runs (median 19.4 min) sit on it; window D runs (median 23.5 min) are ~3-5 % past it. Analysis scripts were ad hoc (`~/scratch/w2an/` on saturn), built on `tools/w2_upgrade_report.py`.
- First numbers (57 finished runs, median length 20 min): no W2 level by minute 5, median 39 by minute 10, 77 by 15, 131 by 20 (29 runs), 142 by 25 (14 runs); median final 142; 370 W2 levels per hour of run time. Rows that end a run at their cap: Golden Vein Chance, Pickaxe Ultra Crit, Bar Output, Pickaxe Super Crit; Omega Crit, Bomb Ultra Crit and Lootbug Loot Multi usually stay at 0 (unlocked late in the run).

### Upgrades page cost lines (2026-12-15, the six `tests/data/metrics/upgrades_*.png` frames)

- Each unlocked row draws two cost lines side by side: the bar cost (its
  resource icon at x 158-208, then "have/need" at x 213-387) and the gold cost
  (coin at x 400-446, then "have/need" at x 455-629), both at dy 60-83 below
  the row's top edge. They read like "3.04e6/101e3", "1.33e9/350e6",
  "11.8e12/50.7e6", "0/1615": a bar *have* of 0 and a matching need.
- The cost font is the hud/xp shape set drawn 16-19 px tall and 8-10 px wide
  (a digit's height jitters a pixel as the text moves), with the xp "e"
  (11-14 px), "/" (21-24) and a 1-2 px point. The crisp 19 x 8 hud templates
  read its "8" as "0" (9 of 609 glyphs, all "8"), and the hud reader's ink
  threshold (>= 170) sees nothing of a dimmed line.
- A row the player cannot afford draws its **bar** line dimmed (peak ~128 on
  the 25 background) and its gold line still white (255); the Buy button is
  dark too. Both lines read from a box normalised to its own peak, so the
  dimming carries no extra information for the reader (it is a useful
  affordability hint for a future reader, not used here).
- One Buy All at level 133 (2026-12-14) spent 2.24b of 2.51b gold; runs end
  with gold unspent while rows sit at 30/47 and the like, which is why the
  costs are logged beside the levels (`costs` in temp/upgrade_rows.jsonl and
  the `[UPGRADES]` shortfall clause).
- The record's `gold` is the scan frame's own HUD gold (`digit_reader.read_gold`
  reads it on all six Upgrades fixtures, 11.8e12 / 11.2e12 / 1.33e9 / 840e9 /
  7.05e9, the dimmed frame included), not `metrics.latest("gold")`: that metric
  is written by the level scan and can predate the Buy All the scan follows
  (CodeRabbit review, 2026-12-15). The metric is only the fallback when no
  scan frame's HUD reads.

### Floors
- HUD button at about (843, 658) opens Floor Select; Auto toggle at about (843, 867): green = on, dark maroon (median BGR about 8,4,41; seen 2026-11-24) = off. The old reader only knew bright red and reported off as "not recognised".
- Picking a floor in Floor Select appears to switch Auto off (inferred 2026-11-24 from the log: Auto was on before the 19 -> 11 trips and off afterwards; not watched directly). The floor Auto guard therefore reads Auto before moving.
- Floor Select shows World 1 as a fixed two-column grid (odd floors left at x 342, even right at x 692, row 0 at y 184, pitch 51.65); current floor is green, unlocked red. 21 rows fit, so World 1 needs no scrolling.
- The number under the floor button is the clear counter, not the floor. `tests/data/floors/mine_floor6_no_sign.png` is named after that counter; the frame is Magma with Topaz and Obsidian, so floor 15 or 16.
- Floor-change banner (2026-12-03 sweep, `~/scratch/floor_samples/` on saturn, 44 floors): every floor change shows zone name, a dark box "Floor NN" and the ore split ("80% / 20%" on odd, "50% / 50%" on even floors) at about x 300-600, y 260-450. The word "Floor" sits at (386, 368) for two-digit and (394, 368) for one-digit floors. It is gone 4 s after the change and was missed once at 0.5 s (floor 9, first pass), so it lasts about a second; the Stars worker's three-frame bursts caught it 26 times in 7 h of debug frames, including 30 -> 31 -> 32 within one burst during a climb. Digits are the HUD font's shapes at 8 or 9 px width (`images/digits/floor/`); the HUD font itself misreads two-digit 8s as 0 (18 -> 10, 38 -> 30). The banner fades out: a half-transparent frame read "Floor 39" as 89 (2026-12-04 04:06), so only banners whose box fill is opaque (BGR about 41,40,52) are read.
- Floor banner over menus (2026-12-15, captured in game on saturn with the bot paused: floor 1 with floor Auto on, then the main menu, then the Event screen; frames in `~/scratch/obs/banner/`): over a menu the same banner (zone art, "Floor NN" box, ore split) is drawn in the top-left corner, shifted by (-275, -150) from the mine position (the word "Floor" at (111, 218) for two-digit and (119, 218) for one-digit floors). Box fill and digits are identical to the mine banner. Older fixtures show it on the Upgrades page (24, 34) and the Construct Statues page (17), so it appears over every menu page tried. Not covered: the Floor Select panel (its title "Floor Select" sits higher, at y 133, and is not read) and the Contracts page (not captured).
- Floor banner timing (2026-12-15, 230 read-only `screencap` frames at 0.19 s, `~/scratch/obs/bdur/`, during a live post-prestige climb): readable (opaque) for about 1.0 s (6 frames; the next frame was a fading one that the opacity check refuses), the same over the Event screen (floor 17). During the hold the banners looked as if they stayed up over menus, but the floor changed every 0.6-0.7 s there; the next floor's banner replaces the old one. Readers: the star stream checks every frame it captures (~0.43 s, mine only), about 2 frames per banner; the worker checks the newest cached frame of any slot every 0.5 s (a cached frame stays readable up to 3 s, so the poll does not have to fall inside the banner's second, but a newer frame from another slot hides an older banner frame). Off the mine only workflow captures feed it, so menu banners are read only when a workflow captures inside the second. Live logs 2026-12-15 ~00:00-15:40: 1564 one-floor banner steps and 155 jumps skipping 414 floors (1x81, 2x16, 3x10, 4x4, 5x18, 6x19, 7x6, 9x1), about 81 % of floors passed were read.
- Zone art (sweep, histogram distance between neighbouring floors): Stone 1-8, Magma 9-18, Virtual 19-24, Space 25-30, Cloud 31-36, Atomic 37-42, Deep Sea 43-44. Virtual and Space change their art between pairs too. Within a zone the ore pair and its mix decide the colours, but the odd and even floor of one pair cannot be told apart by colour (80/20 vs 50/50 is drowned by which rocks happen to be left).
- `floors.on_mine()` is False on floor 1: it looks for the "up" floor arrow, which floor 1 does not have.
- After a prestige: floor 1, floor Auto stayed **on**. After a prestige taken while parked on a star floor (Auto off from the floor tap), Auto stayed off and the bot's star-floor hold kept the floor Auto guard away for 8 minutes (2026-12-03 11:42-11:50, levels 64 -> 71 within a minute once Auto was back on). Fixed: a prestige clears the hold, and the guard drops it when the HUD shows no zodiac telescope twice.
- Prestige -> World 1 cleared (floor 42): 37.4 min in the 11:42 run (first `world1_clear_min`, logged 12:19:37 at level 127), including about 8 min stuck on floor 1/3 (the old immediate star-floor move right after the prestige), and up to 3 min of check lag: about 26-30 min normally. Logged per run from now on.
- Owner (2026-12-03, not measured by the bot): floor progress is close to deterministic until a little into World 2: mining is effectively instant and each floor has a clear counter (clears needed). Deeper World 2 delves are where it would matter to detect when kill rate no longer justifies the higher exp per floor, and when to unpause the Chain Bomber.
- The auto-fire slot icon is drawn dimmed while auto-fire is off; slot templates (Exp, Plenty, Transmuter) were cut with auto-fire on and score 0.99-1.0 against at most 0.65 for the other bombs.
- Zodiac floors move: 3, 9, 22 in the morning of 2026-12-03, 9, 19, 29 at 14:50 (the bot reads them from the panel each time).
- XP per minute (2026-12-03 13:56-14:49, `~/scratch/obs/xp_rate.py` idea: XP gained between 60 s level scans, level-ups bridged with interpolated XP needed): the climb without the Exp Bomb gives 3-5 levels per minute up to level ~110 (floor 17-28), about 1 level per minute at level 120 (floor 35). Exp Bomb bursts give 5e12-1.5e13 XP/min at levels 125-135 (10-30x the base), at floors 35-38 and 39-44 alike, until the charges run out (0 at 13:22, 13:55, 14:17, 14:48). With no charges on World 2 floor 44 (Damage -50%, Super crit+ only modifiers): 2-4e11 XP/min, about one level per 30 min; World 1 floors 28-35 without the bomb gave 6e11-1.2e12 XP/min.
- Floor Select lists only the floors reached in the current run; the World 2 tab reads "Clear Floor 42 To Proceed" (no buttons) until World 1's floor 42 is cleared (seen 2026-12-03 11:55, 13 min after a prestige, floors 1-17 listed, miner on 15).
- Floor clear requirement and run timing (2026-12-08). Use these to calculate the prestige time offline while floors clear in one tick (up to 54, survey 2026-12-08).
  - Clears to advance = floor x 5 (World 1, 1-42), x 15 (World 2, 43-72), x 35 (World 3), x 105 (World 4) x the account's Floor Clear Requirement multiplier (wiki, see the wiki table).
  - Account multiplier: **0.315** now. The owner read a requirement of 58 on floor 37 on 2026-12-08 (185 x 0.315 = 58.3). The stats export of 2026-12-06 (`temp/stats_export/stats_20261206_1200.json` on saturn, not in git) had `floor_clear_requirement_multi` **0.36**.
  - Decomposition (inferred from both values, not shown in the game): Prestige Tier 2 artifact x Skill-Tree Easy Progressor (0.9), multiplied across menus. 0.36 = 0.40 x 0.9 (12 artifact levels) and 0.315 = 0.35 x 0.9 (13 levels, the base cap 10 + `artifact_cap_increase` 3, so maxed).
  - Not present: the Dwarf pet quest (`pet_quest_array` all 0; up to -20%), the 4-skins reward (-8%; it would give about 54) and the platinized Statue of Rhythm (-25%; needs obelisk level 35, the export had 31).
  - Requirement at 0.315: 1.575 x floor in World 1 (floor 34 = 53.6, 37 = 58.3, 42 = 66.2), 4.725 x floor in World 2 (43 = 203, 48 = 227, 54 = 255, 60 = 284), 11.0 x floor in World 3. The game's rounding is unknown; 58 for 58.3 fits rounding down or to the nearest.
  - Cumulative clears to arrive on a floor (sum of the floors below it): 37: 1049, 42: 1356, 43: 1422, 48: 2485, 49: 2712, 54: 3917, 55: 4172.
  - Clear rate (the floor-change banner times in `temp/floor_banners/` on saturn against the requirement above, 2026-12-08): **0.80 s per clear** on every stretch of the 13:37 run (floors 8-37: 0.78-0.82), so one clear per tick holds in World 1. Several earlier runs that day ran at **0.62-0.66 s per clear**, probably speed buffs (lootbug Game Speed, Founders 2x game speed, items). The export had `game_speed_multi` 2.06, and the contracts' Base Game Speed is bought during each run. Which buff gives the 1.25x is not measured.
  - At 0.80 s, from the start of a run: 37 at ~14 min, 42 at ~18 min, 48 at ~33 min, 54 at ~52 min. At 0.63 s: 48 at ~26 min, which fits the "48 at ~28 min" runs.
  - World 2 floors (43+) have no banner stretch measured yet, so the rate there is assumed, not checked. Stars and star-floor parking add time that this model does not include.
  - The 13:41 screenshot showed "3" under the floor button while the banners put the miner between 18 and 26, so it could not be matched to a floor. The owner reads that number as the requirement.
- Not yet verified: whether a floor tap asks for confirmation; whether leaving a floor resets its clear counter.

- The drone point counter on the Drones page (about x 765-895, y 172-202) uses the same pixel font as the workshop numbers; the digit reader read 6, 5 and 6 correctly on three saved frames (single digits only so far).
- The floor Auto toggle is read by colour (green on, dark red off) at a fixed spot below the floor button; workflow template matching cannot do this (grayscale), hence a code feature.

- Deep floors by hand (owner, 2026-12-05 16:20-16:58, user observation): where
  the drones are slow or ineffective, a resource bomb (Transmuter or Plenty) on
  auto-fire plus holds on the mine field (the range buff widens a hold) cleared
  floors fast and paid for pickaxe upgrades. "Transmuter applies Plenty" is
  bought, so the Transmuter alone marks both. The bot does this with
  `MINE_HOLDS` (features/mine_holds.py). Hold damage and clear times are not
  measured yet.

### Obelisk
- After the 2026-11-24 prestige the damage warning stayed; the old workflow opened and closed the obelisk every 60 s (about 5 s of lock and 3 taps each).
- Main-screen timer at about (840, 490) shows yellow `0:00` when ready.
- The 20 min cooldown starts after the most recent fight (user observation 2026-11-23); a skipped fight does not start it.
- The fight needs a **hold** on the obelisk at (450, 800); a fight lasts about 34 s. ADB commands time out at 30 s, so the workflow holds 5 x 8 s.
- After the fight: Exit, then "Return To Mines".
- The red "Warning: Pickaxe Damage is lower than Obelisk Armor" box (`damage_warning_tpl`) means a fight deals 0 damage; the workflow closes without fighting, so the 20 min cooldown is not spent.
- Timing, 2026-11-23: checks ran only every 8-14 min although the interval was 250-300 s, because a long lock holder held the action lock for 5-8 min per cycle (log: `postponed - another feature busy`). It paused for waiting workflows after that.
- When the obelisk's HP reaches 0, the Fight tab shows an orange **Claim
  Victory** button (about (450, 1230)) instead of Attack, and the main-screen
  timer keeps showing `0:00`. Claiming returns to the mine with "Obelisk Level
  N!" and "New Menu Unlocked! Check the Menu Hub". Obelisk 4 was claimed
  2026-11-23 (rewards: obelisk level 3 -> 4, level cap 45 -> 50, Skill-Tree).
- A plain `adb shell input tap` on Claim Victory was ignored; a short press
  (the bot's tapper, or a 90 ms swipe) works.

- The Fight tab shows "Pickaxe Damage N" top right (red when below the armor) and the obelisk stats (Obelisk 5: Hp 2.15m/6.14m, Armor 614, Fight Duration 0:34 on 2026-11-25, player level 48 after a prestige, pickaxe damage 253; frame `tests/data/items/obelisk_damage_warning.png`). Reading both numbers would let the bot try items only when they can lift the damage over the armor (not built; how item bonuses combine with the base damage is unknown).

### Prestige
- Prestige page: "Earn Prestige Points (PP) at level 20+"; shows the PP gain.
  The HUD top-left shows `PP(+gain)`.
- First automatic prestige ran 2026-11-23 17:54: 29 -> 230 PP, level 45 -> 1, cap 45 -> 50.
- The Prestige page keeps its scroll position. The Prestige box is at the top, above Artifacts and the PP upgrades; a scrolled-down page hides it (seen 2026-11-23 21:45, after Obelisk 4 added rows).
- The Drones page also keeps its scroll position. On 2026-11-23 23:12 a single mid swipe did not reach the top, the fixed-coordinate Max/exchange taps missed, and the prestige ran with unspent gold. Fixed with templates and three fast swipes.
- Saving workflows from a WebUI editor that was opened before a file edit overwrites that edit (22:51: an interval change dropped the Prestige scroll step).
- Wiki (Prestige page): Drone Points are permanent (kept on prestige), as are Relics, Artifacts, Veins, bomb charges, challenge progress and items. The wiki does not say whether drone upgrades bought with Drone Points are kept; unverified.
- The Drones page has top tabs Drone Upgrades / Drone Suits / Suit Upgrades and remembers the last one; the exchange panel is only on Drone Upgrades (2026-11-24: the page was on Drone Suits and every `buy_drone_points` since 05:00 failed, 30 times).
- Drone suits (seen 2026-12-06, v2.2.61; frames in tests/data/drones): the tabs are now at the bottom (Upgrades / Suits / Fuel, about y 1395); the page reopens on the last tab. Suits tab: header "Drone Slots Available: N/2", grid first row #1 Bomb Bear, #2 Chain Bomber, #3 Midas, #4 Frogger (tile centres x 114 + 168 i, y 448). An equipped tile has a white border. Tapping an equipped suit frees its slot; with both slots full the other suits show "Capped!" and ignore taps. Owner setup: Midas + Frogger; since 2026-12-09 Midas + Veinseeker (5th tile, x 786; bought for 1.00e6 drone points: +14% vein spawn rate, fuel effect +50% Golden Vein Multi). The golden clear swaps Midas for the Chain Bomber and puts it back.
- Suits grid, whole panel (2026-12-12 20:07, v2.2.61, frames `tests/data/drones/suits_row2_*`): 11 tiles in rows of five, x = 114 + 168 * column for every row. Row 1 Bomb Bear, Chain, Midas, Frogger, Veinseeker; **row 2 Starburst, Elixir, Void, Angler (locked), Prism (locked); row 3 Minotaur (locked). Equipped that evening: Starburst (fuel 24:39) + Elixir (59:16); Void is owned.** The panel is anchored on its top border (BGR 98, 97, 127 under a black band) at y 387 / 385 / 185, row 1 top at border + 11 and rows 107 px apart; this replaces the y-448 row-1 assumption and the first-row-only read. Equipped tile: white ring >= 300 px; padlock: orange >= 300 px; "Capped!": white text >= 200 px. The first interim pair swap (20:14:22) wrote Chain + Midas and dropped Elixir (its random buffs stop). Owner 2026-12-12: Plenty -> Chain + Midas, Veinmorpher -> Void + Starburst; goals are super stars and gold. **Owner ~22:15 reversed the Veinmorpher half (live a4052c1): Void + Elixir, so the Elixir buffs keep running while star chasing; the Plenty pair frees Elixir.** A mixed floor that alternates the two bombs now changes two slots per switch.
- Third drone (owner 2026-12-22): three suits can be worn at once; the wiki names the skill "Three's A Crowd" (40 points) as its source. Wiki [Drones](https://shminer.miraheze.org/wiki/Drones), [Guides/Platinize Statues](https://shminer.miraheze.org/wiki/Guides/Platinize_Statues) and [Skill-Tree](https://shminer.miraheze.org/wiki/Skill-Tree), read 2026-12-22: the only three-suit set recommended is Void + Chain + Elixir (bars with Plenty). Open: the first live three-suit swap, and a saved frame of the three-slot Suits tab for `tests/data/drones`.
- Fuel tab: per suit a fuel timer and "1 fuel -> time" (Chain 2:49, Midas 2:15, Frogger 1:51, Bomb Bear 2:28); 235 fuel in stock. Chain Bomber fuel effect: +100% Golden Floor Multiplier (Grade 5/12). The timer only runs while the suit is equipped (7:04 -> 6:56 over ~15 s equipped, then unchanged while unequipped). Owner: that is why the Chain suit goes on only for a golden clear (setting GRAINBOW_CHAIN_SUIT).
- Stats export (2026-12-06, v2.2.61; re-checked 2026-12-17, v2.2.64): Main menu -> Stats (opens scrolled to where it was; the button is below the last row, about (124,1064) when scrolled down; 7 swipes of 950 px reach it from the top) -> "Export Stats To JSON". The first tap only turns the button orange (armed, BGR ~61,131,229 against ~67,57,177); the second shows "Stats JSON exported to clipboard!". The JSON (~11.5 KB, keys `stats` (283 entries, same set in v2.2.62 and v2.2.64), `time`, `version`) goes to the Android clipboard only. **Since 2026-12-17 it is read over the emulator's gRPC endpoint** (`EmulatorController.getClipboard`, `core/emu_grpc.py`; the emulator runs with `-grpc 8554 -grpc-use-token` since GRPC mode): `features/stats_export.py`, workflow "Stats: export JSON" (step `stats_export`) and `tools/stats_export.py`. The 2026-12-06 Chrome paste page (`adb reverse` + a textarea) is obsolete; it was needed only while the emulator ran with `-no-grpc` (`cmd clipboard` being unimplemented in the shell is not a permission block: scrcpy reads the clipboard as the shell user). Pitfall (2026-12-17): after the game copies, Android 14 draws a clipboard preview bubble over the bottom-left corner (about x 15-445, y 1400-1590: Craft, the pins, part of the bottom bar) and the status bar for 3-4 s, and every gRPC read shows a "Shell pasted from your clipboard" toast. The close X at (550,1512) is not covered; any other tap there in that window can hit the bubble. Contents: derived multipliers and chances (`game_speed_multi`, `experience_multi`, `pickaxe_damage`, `floor_clear_requirement_multi`, ...), level arrays (`regular_upgrades_array` 93, `contracts_array` 34, `gem_upgrades_array`, `workshop_array`, `pet_array`, `relics_array`, `stars_*`, `skill_tree_nodes_array`, `drones_suit_*`, `idols_array`, ...), `current_floor`, `obelisk_level`, `xp_level_cap`, drone suit flags. Not in it: any balance (ores, bars, gold, gems, XP, bomb charges), the player level, times prestiged, run time or contracts completed (the Stats page shows "Times Prestiged" and "Gameplay Time" as text only). `time` is UTC days since 1899-12-30 (46373.0887 = 2026-12-17 02:07:39 UTC = 13:07 on saturn). `game_speed_multi` is not the speed the menu shows: 2.2248 in the export against 2.26 in the menu (owner, 2026-12-17 ~15:08) and auto-fire clears measured 553.8 ms apart (`tools/mark_detector.py track grpc 45`; `stats_export.measure_period` twice: 553.7 ms over 21 clears and 553.6 ms over 13 = 2.257x). It was about 1.6% low then. At 18:18 the hourly export read 2.2572 against a measured 553.5 ms (2.26), so the gap is not permanent: the export value can lag (cause unknown; the earlier skin-bonus guess is unsupported). `GAME_SPEED` is set from the measured period, not from the export; each hourly `[STATS] game speed:` line shows both.
- Owner 2026-12-06 and the export: golden_floor_chance 100 (so every rainbow floor is a Golden Rainbow), golden_floor_multi 12.81, rainbow_floor_chance 2.5, rainbow_floor_multi 51, chain_fuel_grade 5. The export also has `is_drone_<suit>_equipped` / `_equipped_and_fueled` flags, `current_floor`, `xp_level_cap` (185) and `experience_multi`.
- Golden Rainbow floors and the Exp allowance (STAR_EXP_MIN_FLOOR): of the Grainbow runs 10:42-11:48 that ended with Exp put back on auto-fire, 0 of 23 still had the paused rainbow on the first frame, against 49 of 99 otherwise. Exp on auto-fire ignores the drone pause and clears the golden floor before the run.
- A swipe with the default area (0,102,900,1457) and direction down starts the finger at (450,122), on the Drone Suits tab; the workflow swipe therefore uses area [80,420,820,1350]. Confirmed live 2026-11-24 10:50: with tab tap and this area the page showed Drone Upgrades, Max (0.91) and Exchange (1.0) were hit and the prestige ran.
- The Max quantity button stays selected (green) after use; `drone_max_tpl` (cut from the red state) still matches it at 0.91 because workflow matching is grayscale.
- The exchange costs about 302 gold per drone point at this stage; with less gold (135 at 10:50) Exchange does nothing and the prestige still runs (the workflow cannot see whether points were bought).
- Drones page "Exchange Gold for Drone Points": quantity buttons 1x/5x/25x/250x/Max at y 250 (Max x 716), exchange button at (450, 352).

### Items, chests and relics (2026-11-25, live frames in `tests/data/items/`)
- Chests page (main menu -> Chests): meters "Item Chest Meter 104m/136m", "Relic Chest Meter"; button "Open All N Chests" with quantity 1/10/100/1000/All (All was selected). The first tap arms it (orange "Confirm? Open All N Chests"), the second opens. Result: a grid of item icons with "+N" and rarity borders (grey, green, purple, orange). 146 chests gave Apple 22, Bread 22, Drone Juice 28, Banana Coffee 21, Pike 16, Eye of Newt 15, Rock Cake 8, Juicy Plums 5, Chaos Totem 3, Primal Meat 3, Strawberries 3 (no Charge Magnet or Blue Cow), matching the wiki chances.
- Relics page (main menu -> Relics): Reroll (top left, 200 gems), Open Relic (one), Open All (top right), unopened count at the right of the Summary row (71). Open All opens everything with one tap, no confirmation; a "Loot from: 71" list follows ("Tap anywhere to close"). 71 chests gave e.g. 10x Pickaxe Damage +3%, 7x Pickaxe Damage +10%, 4x Prestige Point Gain +15% (prestige points +90 -> +144).
- Item bag: the backpack button bottom right of the mine screen (`item_interface/nav/item_interface_closed_tpl`; open: `item_interface_opened_tpl` 0.99). Slots in two rows (x about 141-681, y about 1162 and 1249, 90 px apart) with a count at the bottom right; the order and positions change with the items held (user: items only show when held or in use). Tapping a slot selects it (yellow border) and shows icon, name, duration with hourglass (Bread 1:46: the base 1:30 times an item duration bonus) and the effect; **Use** lights up. The item templates score 0.97-0.998 on the live bag; `skillshard_tpl` no longer matches (0.595) and `BlueCow_tpl` scores 0.929 on Drone Juice (no Blue Cow held), so it needs a high threshold or a new crop.
- Using an item while its buff runs **adds** its duration: two Bread uses 5 s apart showed a green "3:14" timer on the slot about 18 s later (2 x 1:46) and the count went 22 -> 20. Active buffs are visible as that green timer on their slot.

### Skill Tree and Skill Bits (2026-11-27, user and live frames in `tests/data/skill_tree/`)
- Main menu -> Permanent -> Skill-Tree (tile about (500,400)). Header "Use
  Skill Points to unlock permanent perks!". Right side: "Skill Points" (about
  (765-890, 285-315)) and "Skill Bits" counters, both readable with Smart
  Craft's `read_text`; the pink "+" button above them opens the Store to buy
  Skill Points (user), it does not combine bits.
- The tree scrolls vertically only and starts from one node at the top.
  Owned nodes: gold frame. Buyable nodes (children of owned nodes; user):
  light stone frame, ring brightness about 86. Not yet buyable: dark stone,
  about 42. Locked by obelisk level: lock icon with a blue number (70, 71,
  72 at the end of the tree), about 33; the panel shows "??????????" and
  "Unlocked at Obelisk Level 23". Costs are only shown for buyable nodes
  (user). Connecting lines are about 6 px wide.
- Tapping a node selects it (white outline): the bottom panel shows the name
  and effect (top node row 2 left: "Swing Harder", Pickaxe Damage +20%) and a
  cost button at about (777,1383): star icon and cost "1", dark red (mean red
  85) with 0 points. The large cost digit is not readable with the existing
  glyphs.
- Skill Bits: in the item bag, the selected Skill Bit shows "Combine 10 into a
  Skill Point!" and the normal Use button (red, lit even with 4 bits).
- Item bag counts render at sub-pixel offsets: a second and third '4' and a
  second '2' were needed (`images/items/digits/`).

### Gem spending state (2026-12-08 ~20:00, saturn, read-only menu visit with the bot paused)

- Gems 761. Store: a Skill Point Pack is 125 gems. Gem Upgrades: Pickaxe Damage 10/12 (3x -> 3.20x, 200), Bomb Damage/Capacity 6/12 (225), Banked Freebie Cap 2/4 (250), Chest Meter Fill Rate 2/7 (300), Items In Chests 5/7 (650), Ore Sell Price 2/4 (850). All Gem Unlocks owned. Freebie pack: 10 gems, 1 item chest, 37% relic, 12% skill bit; bank 14.
- Pets: all seven (Crab, Dwarf, Duck, Rabbit, Penguin, Axolotl, Whale) at level 10/10 (Total Pet Levels 70); Totem locked (not checked further).
- Skins (Pets -> Skins, gem prices): owned Crab (Sizzle McSnaps), Dwarf (Torvald), Duck (Not A Duck), Rabbit (Fluffy), Dwarf quest skin, Whale quest skin. Not owned: Penguin skin 1400 (ore sell price +50%), Axolotl 1500 (fuel duration +10%), Whale 1600 (Lootbug gem cost -2); quest skins Crab 1500, Duck 2500, Rabbit 3000, Penguin 3500, Axolotl 4000.
- Pet quests (rank 0/10 each): active Dwarf ("Buy a World 2+ Base Upgrade", XP 337/350; prestige points +12%, floor clear requirement -2% per rank) and Whale ("Gain Gems via Gem Bomb", 458/1000; gem bomb gem chance +0.10%, banked lootbugs +1). Locked behind quest skins: Crab "Trigger Battery Cap Increases" (25 XP/rank; Plenty and Exp bomb multiplier +0.50x each), Duck "Deplete Void Portal Rainbow Veins" (1000), Rabbit "Complete Contracts at Contract 750+" (650), Penguin "Clear Golden Rainbow Floors" (2500), Axolotl "Gain Relic Chests" (250; Archaeology fragment +3%, supernova +3%).
- Skill tree: 6 skill points and 15 skill bits unspent. Next pickaxe node "Wait My Ultra Crits Can Crit?" costs 12 points (pickaxe damage +200%, omega crit chance +10%). Nearby locked nodes: Optical Phenomenon (rainbow floor chance +1%), Stonks (freebie +200 gems / +20 items / +10 relics chance +1% each), "Who's Asking For All These Bars?" (32 points), "I'm Running Out Of Creative Names", "I Have Wares, If You Have Coin". Maxed: Swing Harder, Ultra Crit node, Demolition Expert, Hefty Hammers, Relic Rampage (+596%), Mechanical Evolution, Treasure Hunter, Chronokeeper, Gem Bomb.
- Cards: gilded are the Gem, Cherry, Battery and D20 bomb cards and the Pet misc card. Misc cards in this version: Lootbug, Freebie (gems +1 -> +2), Contract, World 1, World 2, Blue Cow, Alex (pickaxe damage +10% -> +20%), Pet, Code; one drone card (Chain Drone). Swiping across the card grid selects a card (and shows Gild); swipe at x 870. The Gild cost was not probed.
- Construct -> Statues: all nine World 1 statues gilded; "Obelisk 35 To Unlock Platinum Statues!".

### Real-money store evaluation (2026-12-10, research only, nothing bought)

Owner: which in-app purchases are the best value, on a minimal budget, with
permanent features that cannot be had otherwise preferred over buying time
(gems, relics).

- Account state (Store frame `tests/data/freebies/store_row_cut_full_13.png`,
  2026-12-05): Founder, VIP Lounge Tier 4 at 2880 points (the Tier 4
  threshold), "All Perks Owned!", all gem unlocks owned. Value packs on offer:
  Progression Booster and Gotta Go Fast, 40.99 in local currency (US $24.99),
  +560 VIP each, labelled "746% Value". Founders see the next two packs of a
  fixed order; the wiki's codes `MOREVP`, `MOREVPS` and `CHOICEPARALYSIS`
  show 30 (not tried in game).
- The gems in a pack (3,250-5,250) are under a day of gem income (about 7k a
  day, [OBELISK_PLAN.md](OBELISK_PLAN.md)), so a pack's value is its permanent
  effects. Gem packs and the Mythic Gift Pack (relics, gifts, one mythic
  chest) are time purchases only. Banker's, Bigger Banker's, Capitalist and
  Golden Lootbug mostly duplicate what the bot already does (it claims freebies
  and lootbugs) or add gem income.
- Recommendation, in order (all US $24.99, requirements met):
  1. **Vein Extractor** (Obelisk 19): 1.15x vein income, +5% Golden Vein
     chance, +2% Rainbow Vein chance, 1.25x Golden Vein multi. Inference from
     Golden 20% x6.77 and Rainbow 2% x20 (Stats 2026-12-10), with the effects
     multiplying independently: (1 + 0.20 x 5.77)(1 + 0.02 x 19) = 2.97 now,
     (1 + 0.25 x 7.46)(1 + 0.04 x 19) x 1.15 = 5.80 after, about 1.9x vein
     income. Veins gate the platinized statues (100k-850k each) and the World 3
     monument (750k each of three zones).
  2. **Bomber Extraordinaire** (Obelisk 30): +10x Transmuter multi, +5x Plenty
     multi, 1.10x bomb recharge and capacity. Bars for targets and
     platinizing; more Exp Bomb charges.
  3. **Pet Trainer** (Obelisk 17): 2.00x Exp gain (stacks with Founder 1.25x),
     1.2x pet level-up chance, 1.1x vein spawn, +1% rainbow floor chance.
  4. Progression Booster (on offer): 1.15x veins, 1.2x golden floor, 1.10x
     recharge, +5% triple star. 5. Gotta Go Fast (on offer): +10% game speed.
- Two packs reach VIP Tier 5 (3920; +1040): supply drops 2 min sooner, +6%
  double drop, +1% 10x craft, +1x Plenty multi, Golden Lootbug +6%.
- Time purchase worth knowing: Skill Points Galore (Obelisk 4): 100 skill
  points + 3,550 gems, enough for Tons Of Damage (36), "Who's Asking For All
  These Bars?" (32) and "Wait My Ultra Crits Can Crit?" (12) at once; about
  two days of gems at 125 per point.
- Later: Insider Trading (Obelisk 34 + Stonks), Craftmaster and Drone Catalyst
  (Obelisk 35), fishing bundles (37+).
- Unverified: the codes, which packs were bought after 2026-12-05, the vein
  formula (independence assumed), the wiki's version header (2.2.23).

### Max-damage estimate without prestiging (2026-12-08 20:33 export, Obelisk Ledger)

- Inputs read in game: obelisk level 33 (next fight Obelisk 34: HP 57.0e18, armour 1.48e15 after reductions, fight 3:15); all artifact tiers maxed (T1 160/160 = 16 per artifact, T2-T4 95/95 = 19); challenge 47 in progress (46 done); contract 222 in progress (221 done, 2772 points banked); 127 cards owned (40 ore, 46 bar, 13 bomb, 9 misc, 1 drone, 7 pet, 8 vein, 3 archaeology); Founder (Stats banner); Alex card standard. `item_uptime_array` index 13 (Blue Cow) was the only active item.
- Ledger at export (level 127): 2.15e11 calculated vs 3.17e11 in game (x1.47 unexplained; not items).
- All Upgrades maxed (World 2; World 3 rows need player level 205+, cap is 195) plus contract upgrades Pick. Damage per Contract 3/3 (+1% x 221 per level) and Contract: Pick. Damage 5/5: **4.69e14**. With Rock Cake + Primal Meat (x2.3): **1.07e15**, still 4.0e14 short of the 1.48e15 armour. Golden Hamburger x3 on top (owner: event item-box reward, 3x; the ledger locks the Hamburger below Obelisk 37, so multiplied by hand): **3.2e15**, 2.2x the armour. Scaled by the x1.47 calibration gap: 6.9e14 / 1.58e15 / 4.7e15.
- Ledger "ways to beat Obelisk 34" (items on, maxed run): Tons Of Damage skill alone, or ~105 more contracts done (221 -> 326), each enough on its own.
- `contracts_buy` buys only the first ("unlock") level of Pickaxe Damage per Contract with `CONTRACT_PLAN` prestige; levels 2-3 would add +221% each at 221 contracts. Since 2026-12-11 `CONTRACT_PLAN` fight (and deep, later) buys it to 3/3 (docs/CONTRACTS.md "Bot implementation").
- Stats export capture (2026-12-08, obsolete since 2026-12-17: `tools/stats_export.py` reads the clipboard over gRPC): `~/scratch/ledger/srv/paste.py` (127.0.0.1:8999 textarea that posts on paste) + `adb reverse tcp:8999 tcp:8999`, Chrome on the emulator via `am start -a android.intent.action.VIEW -d http://localhost:8999 com.android.chrome`, tap the box, `input keyevent 279`. The Stats tile is at (166,1195); Export is at (124,1064) after scrolling the list to the bottom (two taps).

### Chaos Totem multiplies the Elixir 10x Bomb Recharge (verified 2026-12-11)

- Bomb charges gained in 20 s, read by the `buff_totem` workflow (bomb panel
  counts, `[BUFFZONE]` lines). Elixir 10x alone (2026-12-10 23:15, totem not
  used): gem +22, cherry +22, battery +20, d20 +18, exp +45, chain +87. Elixir
  10x plus one Chaos Totem (2026-12-11 00:26, used 4 s after the buff showed):
  gem +48, cherry +46, battery +46, d20 +40, exp +96, chain +185, so x2.1-2.3
  for every bomb: the totem's 2x multiplies the Elixir's 10x (about 20x), it
  does not add (10x + 2x would be x1.1). One run each, measured with auto-fire
  on, so the counts are net of firing.

### Plat Strat readiness (2026-12-10 ~21:25, saturn, read-only menu visit with the bot paused)

- Gems 1165. Skill-Tree: **25 skill points**, 24 skill bits. "Who's Asking For All These Bars?" shows cost 32. "This Is Gonna Take A While.." and "Three's A Crowd" show an empty cost box (prerequisites not met). Tons Of Damage, Ctrl+F 'Stars', Saving For A Rainy Day, I'm Running Out Of Creative Names, Block Bonker and Avada Keda- are not owned (dark frames; owned nodes have gold frames).
- Cards: ores 41 owned, 1 gilded (Tin ore, the first); bars about 46 owned, 0 gilded; bombs 13 owned, 4 gilded; misc 11 owned (Lootbug, Freebie, Contract, Contract Point gain +1, World 1 golden floor +6%, World 2 rainbow floor +6%, Golden Vein Multi +8%, Drone Experience +5%, Alex, Pet (gilded), Item Duration +1%); no Void misc card; one drone card (Chain, grade cap +2, gilded +5); 7 pet cards (no Leprechaun/Happy-Bot/Totem cards); 9 vein cards; 3 archaeology cards. The Gild button was not pressed and the gild cost was not read.
- Drones: owned Midas (grade 6/10), Elixir (2/10), Bomb Bear (0/10), Chain (7/12), Frogger (0/10), Veinseeker (0/10). **No Void Suit**: Drone Suits page, 10.0e6 drone points (we have 1.02e6; Starburst 2.50e6 also unbought). All Drone Upgrades maxed. Generator level 17 (coal 17,111, fuel 395). Gold -> drone points at the time: 25.9e9 gold -> +3551 points.
- Pets: Total Pet Levels 82 (seven pets at 10, Totem 9, Happy-Bot 3/10, "1/745 chance on level up at Level 100+"). Next pet slot (Leprechaun per the wiki: 90 levels, 2750 gems) shows "82/90 Total Pet Levels To Unlock"; later slots at 100, 140, 180, 235, 310, 340.
- Stargazing: 8 stars discovered (Aries, Taurus, Gemini, Cancer, Libra, Sagittarius, Capricorn, Aquarius); Telescope 8/23, level 9 costs 100 super stars (6 held). Star Spawn Rate 7/20 was affordable (45,141 of 30,994 of a vein currency); not bought.
- Pet quest page (Whale): Gem Bomb Gem Chance +0.20%, Banked Lootbugs +2.

### Max-damage estimate, 2026-12-10 19:14 export (Obelisk Ledger v2.2.62)

- Export `~/scratch/ledger/export/stats_20261210_191402.json`, taken at player level 152 on floor 61 in a prestige run. Stats showed Pickaxe 39.5e12 at level 151, the same as the export's `pickaxe_damage` 3.952e13. Manual ledger config, read in game: contracts done 414 (Contracts page "Contract 415"), challenges done 53 (Stats "Challenges: 53/100"), cards owned 136 (Stats "Cards: 136/1631"; assumed to be the owned count), artifacts maxed (Stats 460/460), Founder. Obelisk level 33 (Stats).
- Ledger now: 2.5e13 calculated vs 3.95e13 in game (in game x1.58; it was x1.47 on 2026-12-08, the gap is unexplained, possibly the owner's permanent pizza buff).
- Upgrades menu: +3,347% now vs +55,058% maxed. Biggest rows not bought in today's runs: Pick. Damage per Statue (Lv 155) 0/100 +418%, Pick. Damage per Statue (Lv 120) 0/100 +261%, Pick. Damage (Lv 165) 0/50 +100%, Upgrade Pickaxe 64->92 +104%; contracts: Pick. Damage per Contract 1->3 +157% (+78% per level at 414 contracts), Contract: Pick. Damage 1->5 +11%.
- All run upgrades + contract upgrades maxed, no skills, no gem changes (`scen2.js`): **2.19e15**; with Rock Cake + Primal Meat **5.04e15** (x1.58: 3.46e15 / 7.96e15). Obelisk 34 (1.48e15) falls in one 20 s fight. Obelisk 35 armour 4.15e15 is cleared by 1.21x (ledger) to 1.92x (calibrated); scaling the ledger's Obelisk 34 fight time by HP and damage-over-armour gives about 3.7 min (2 fights) to under 1 min (inferred). Tons Of Damage would add +101% on top; the Hamburger is not needed for 35.
- Scripts: `~/scratch/ledger/pw/scen2.js` (max run), `probe2.js`/`probe4.js` (current breakdown, ranked best upgrades). The ledger's "5445% off your save" warning after maxing is expected (it compares the sandbox to the save). The paste server must run outside the Claude sandbox or the emulator's `adb reverse` connection gets an empty response.

### Challenge ready indicator (2026-12-09, owner and live frames in `tests/data/challenges/`)

- Owner: a yellow dot on the main-menu button, and the same dot on the menu's Challenges tile, means the current challenge can be collected. Seen 08:28 with "Extreme Challenge 1: Reach Floor 46 With No Upgrades (Contract Upgrades Are Allowed!)" at 1/1, reward 10 Extreme Challenge Coins, and a red **Complete Challenge** button at (450,606) on the Challenges page.
- The dot: solid yellow disc, 20 px, at (405-424, 1472-1491) on the menu button and (605-624, 338-357) on the Challenges tile. It drops `challenges_tpl` to 0.855, so the claim uses `challenges_label_tpl` (the tile's text, 1.0 with or without the dot) and taps 64 px above it.
- Live 08:33: one tap on Complete Challenge collects (no confirmation); the button then disappears and the dot goes. The button matched only 0.855 live (animated), so the threshold is 0.7. Unverified: whether the dot can mean anything else.

### BlueStacks memory leak (2026-11-29, Windows event log and process reads)
- Windows System log event 2004 ("low virtual memory condition"): 36 events on
  2026-11-29 between about 11:00 and 12:10, HD-Player.exe (PID 570740) at
  234.9-235.5 GB; Code.exe and Discord.exe under 1.5 GB. The VM later shut
  down ("unhandled exception", user), and Wallpaper Engine crashed (user).
- The new HD-Player (started 13:24) had 10.2 GB private memory at 14:08 and
  10.6 GB at about 14:34, so most of the first 10 GB is probably the start
  allocation; the leak rate is not measured yet (the emulator restart worker
  logs uptime and private memory at TXT level every check).
- Non-elevated processes get PROCESS_TERMINATE and
  PROCESS_QUERY_LIMITED_INFORMATION on HD-Player, but not its command line
  (WMI CommandLine and Get-Process Path are empty). The instance is found by
  the PID that listens on the ADB port in `netstat -ano`.

### Workshop, Construct and floor ores (2026-12-03 frames in `tests/data/targets/`)
- 2026-12-27 17:31 (level 229, Obelisk 47): Workshop World 3 caps are now 35. New rows, all 0/35: "Turns Ores Gold" +0.15% (Telophite 8.10e12, Steamstone 7.10e12, Equinine 6.10e12), "Hamburger Bonus" +0.12x (Dynamite 40.1e12, Manhattite 30.1e12, Vaporium 20.1e12), "Plenty Bomb Multi" +0.50x (Genevium 280e12, Palmite 270e12, MVPD-1988 260e12); the next rows unlock at Obelisk 55 and 60. Bars read off the icons (`images/workflows/menu/this_prestige/upgrades/bars/`) and agree with the wiki. Construct Research: "Unlock Roman Zone Veins" (Jurassic veins 20.5e6, Duelysium 7.50e12, Arcusite 7.50e12) and "Jurassic Vein Spawn Rate 2x" (1500 gems, Impactium 25.5e12, Tricerastone 25.5e12).
- 2026-12-30 ~10:07: Industrial Zone Veins are unlocked. The Currencies panel's first tab lists "Industrial Veins" as its 20th row (818,506 at 10:41), and the mine's resource panel shows them with an anvil icon below the bars on floors 85-90. Both readers name it since that day (`industrial_veins`, `vein_industrial`); before, the Currencies scan logged `rows not in TAB_ROWS: row19`, so the Warfront unlock's "Industrial veins" cost had no balance to read.
- A new resource in the mine's resource panel needs no frame hunting: the watcher saves each unknown icon to `temp/resource_panel_icons/`, and the dashboard's icons (`web/static/images/game/<slug>_ore.png`, `_bar`, `_veins`, star names) are the same art at the same size, so the nearest one names it. 2026-12-30: all 122 saved icons were named that way, and checked by eye; only Arcusite (bow and arrow), the Duelysium bar and the Industrial vein had no clear nearest icon.
- 2026-12-28 (owner screenshot): Construct Research shows "Unlock Industrial Zone Veins" (Roman veins 92.5e6, Cognite 52.5e12, Telophite 52.5e12) and "Roman Vein Spawn Rate 2x" (1600 gems, Phalanxite 125e12, Guardium 125e12). The page shows one row of each chain, the next one; a rate row reads "Requires <Zone> Vein To Unlock" until its zone is unlocked (frame of 2026-12-21).
- Wiki [Construct](https://shminer.miraheze.org/wiki/Construct) and [Veins](https://shminer.miraheze.org/wiki/Veins) (read 2026-12-28 by a research agent, for the vein research after Roman; both pages say they are 43 patches behind, but their Roman and Industrial costs match the game). Not seen in game: Industrial rate 1700 gems, Steamstone and Equinine 350.5e12; Warfront unlock (floors 91-96) Industrial veins 250e6, Dynamite and Genevium 5.5e15; Warfront rate 1800 gems, Manhattite and Rationium 25.5e15; Neon unlock (floors 97-102) Warfront veins 550.5e6, Vaporium and Palmite 25.12e15; Neon rate 1900 gems, Ransomite and MVPD-1988 325.5e15. World 4 follows with Wonderland (103-108), Pirate, Arabian, Enchanted and Candyland.
- Wiki [Workshop/Costs](https://shminer.miraheze.org/wiki/Workshop/Costs), [Workshop](https://shminer.miraheze.org/wiki/Workshop) and [Veins](https://shminer.miraheze.org/wiki/Veins) (read 2026-12-27, the cost tables via a summary): both new rows cost about x1.2 per level (from levels 1 and 2 only); Jurassic veins are on floors 73-78, Roman on 79-84.
- Workshop list (maxed rows hidden): World 1 "Transmuter Bomb Multi - 9x > 10x" 8/9 (Beepboopium 32733/4.96m, Radion-73 0/3.86m, Cranium 0/2.75m at level 129 mid-run); World 2 "Bomb Damage +105% > +140%" 3/24 (220k/176k/132k), "Megabomb Damage Mark 1x > 2x" 0/7 (2.00m/1.90m/1.80m), "Chance for Transmuter to apply a Bomb of Plenty effect +25%" 0/1 (44.4m/22.2m/11.1m; two-line label); World 3 locked. Owner: the remaining rows are the ones a run's leftovers could not buy; extra levels appeared from a skill.
- 2026-12-04 10:58 (deep run, level 159): World 1 "All World 1 Upgrades Maxed!"; World 2 "Bomb Damage +315% > +350%" 9/24 (icons blue swirl Lapis 883k/1.06m, pink capsule Quartz 8.87m/848k, blue shard Glacialite 17.5m/636k), "Megabomb Damage Mark - 2x > 3x" 1/7 (pink star Twinklestone 663k/2.60m short, grey Sandcasium 12.1m/2.47m, lavender Clamite 23.6m/2.34m), "Chance for Transmuter to apply a Bomb of Plenty effect +25%" 0/1 (yellow-black, red, white icons: by the floor order Thunderstone, Crabrock, Hailstone? unverified). Icon -> bar names follow the ore order of `features/ore_map.py` (Lapis and Quartz confirmed by the Deepsea unlock, Glacialite + Twinklestone by the Spawn Rate purchase); Sandcasium/Clamite still inferred. Frame: `tests/data/targets/workshop_world2_megabomb_1_7.png`.
- Cost text colour: grey (128,128,128) when short, white when met (seen on Construct Research: veins 8750/7550 white; not yet seen on a Workshop row). Buy buttons: dark mean BGR about (26,20,83), lit (50,39,164).
- 2026-12-28 (owner's frame): Construct -> Statues is one list, the World 1 grid
  first and the World 3 grid with "Build Statue" below it. First World 3 statue:
  5.5e6 Jurassic veins, 95e12 Infernite, 65e12 Blood-Onyx, 25e12 Omeletite, 10e12
  Resinite, 4000 gems, equal to row 1 of the wiki
  ([Construct](https://shminer.miraheze.org/wiki/Construct), World 3 "Normal",
  read 2026-12-28; the wiki says the statue built is random).
- Stats export, statues: `statue_<n>_set1` is World 1 (2 gilded, 3 platinized),
  `statue_<n>_set2` World 3 (0 not built, 1 built; 2026-12-29, after the first build).
- 2026-12-07 21:02 (bot page image): in World 3 the Construct -> Statues tab shows only "Build World 3 Monument To Unlock (Ob42)"; the World 2 gild row is not shown. Inference (unverified): the Statues tab shows the current world's statues.
- Gild Statue is a two-tap button: the first tap turns it orange (armed), the second gilds (2026-12-03 21:41, Statue of Appetite: Bomb Cap Multiplier 1.5x, Banked Freebie Cap +2; cost 1300 gems). The next gild shows new costs (another statue).
- Construct -> Research: "Unlock Deepsea Zone Veins": Atomic veins 8750/7550 (met), Lapis 0/85.2m, Quartz 0/85.2m, Buy at (770,550); below it "Requires Deepsea Vein To Unlock". Construct -> Statues: Gild Statue needs veins 12120/6892 (met), a purple bar 3.25m/410m, gems 1073/1300. Tabs Research (233,1405), Statues, Monuments, Info.
- The floor-change banner shows the split: floor 7 Adamant 80% / Runite 20%, floor 8 50% / 50%, floor 9 Runite 80% / Citrine 20% (wiki rule confirmed). Floor Select shows each pair's two ores (ore + bar icon) between the odd and even floor buttons.
- Plenty and Transmuter charge counts stop at a cap: 1029 at 18:56, 1061 per bomb by 20:55 (owner). Owner rule: start a farming target only with a large stockpile, about 1700 in total. **Superseded 2026-12-26 (owner): "Income now exceeds possible expenditure (at auto rates). For all bombs."** Every bomb sits at or near its cap under normal auto-fire, so a charge threshold no longer gates anything: `min_charges` / `bombs_to_start` (features/targets.py:1762, features/target_queue.py:55) is satisfied on arrival and only adds a wait state that can never bind. Treat any new rule that holds charges back as a defect, not a safeguard.
- Mine HUD top right lists the recently collected resources, one row each (ores, bars, veins, zodiac stars): `+gain` and the stock. Read since 2026-12-11 by `features/resource_panel.py`; what `+X` versus `+X/m` means is in [AUTOPLAY.md](AUTOPLAY.md), "Resource panel".
- Owner (2026-12-03): the owner's 4th star (zodiac floor) is in World 2; star following reads only the World 1 tab. Later optimisation, not built: golden-rainbow farming with pause and the Transmuter's damage off so Transmuter + Plenty both apply; the inherited rainbow workflow also stops the main damage on hard floors (fix by tapping the resources).

### Event ores: taps, holds and drags (2026-12-04 17:45, saturn, paused bot, Fight page only; frames in saturn `~/scratch/obs/evtest/`)
- A plain Bauble breaks with one 80 ms tap (`input swipe x y x y 80`).
  A Gingerbread (wiki HP 70) needed three single taps; one 200 ms hold
  took about 63% of its HP bar (about two hits), a second 200 ms hold broke
  it. One 350 ms hold broke a golden Gingerbread.
- Golden ore variants exist: a golden Bauble and golden Gingerbread with
  sparkles (gold hue, like the gold ores the arrival frames show). A golden
  Bauble needed two taps, so golden ores have more HP than plain ones.
- A held finger hits on touch-down and then on a periodic tick at the
  finger's current position, roughly every 200-250 ms (inferred from dwell
  sweeps, small samples): one gesture `input motionevent DOWN`, then `MOVE`
  to the next slot (the pointer jumps, slots in between are not touched)
  and wait, finally `UP`, broke 4/4 plain Baubles at 260 ms dwell (1.20 s
  for the gesture), 3/3 at 200 ms (about 240 ms real per stop, shell
  overhead included), 3/5 at 160 ms and 2/3 at 120 ms.
- A continuous `input swipe` from one slot to another hit the start slot
  (touch-down) and the end slot only, not the slots passed over.
- The field refilled to 21 of 22 slots in about 7 minutes without a visit
  (arrival count of the first live run, 17:38).
- Multi-touch (two fingers via `sendevent`) was not tested.

### Event stats and visit timing (owner screenshot 2026-12-14; saturn bot.log)
- The event's Resources panel (owner screenshot): Spawn Time 3.2 s, Max On Field 20, Tap Damage 213,
  Auto Mine 78.50 %, Golden Chance 20 %, Golden Multi 6.7x. With that much auto mine the
  hand-collected spawns slowed right down (owner): visits found a median of ~6.5 ores per ~71 s on
  2026-12-14, so the interval went to 150 s with an error at 20 on arrival (`field_cap`).
- The ore HP and hit facts above were measured at a much lower tap damage (the corrupted stage reset
  it to ~19 per hit). Whether one hit of 213 breaks every ore is not measured (unverified). The
  `[EVENT] collected` holds per slot after the gRPC frame-timing fix tell whether `hold_ms` 500 can
  drop; `dwell_ms` 260 stays tied to the ~200-250 ms hit tick.
- Over gRPC a visit's frames take ~0.01-0.04 s, so the visit waits for the Fight page by polling frames
  (`event_collect.arrive`) instead of fixed sleeps, and the "end of hold" frame is timed by the
  measured capture time.
- Click mode (owner 2026-12-14): one ordinary 40 ms tap per ore per round. Unverified: whether one
  tap at 213 damage breaks every ore, and how long a broken ore stays visible (the round is judged
  0.1 s after its last click). The `[EVENT] round` lines show both: "still there" slots that clear in
  the next round point to a slow break animation; WARNING lines mean the taps do not register.

### Event "corrupted" stage (2026-12-05 ~05:55, saturn)
- Owner observation (07:20): the event moved to its next stage, named
  "corrupted" (not broken); it changes the background tint and resets the
  resource click damage, so ores need more hits.
- Measured from frames (`temp/catch_debug/eventflake_20261205_071845_*`,
  fixture `tests/data/event/event_fight_corrupted.png`): the field ground is
  pink, median HSV about (140, 107, 222) against snow (107, 63, 221); the
  slot grid, the Fight tab and the field's dark outline (x 129 and 772) are
  unchanged. Wave and Best Wave restarted (wave 3-4, best 10 against 72/95)
  and the currency row shows new counters (18603, 305, ...); the event
  currency icon is a purple flake. Ores now show a small HP bar and floating
  damage numbers ("19" per hit seen once; ore HP not measured).
- The snow rule (value < 150 or saturation > 90) read every pink pixel as an
  ore: from 05:56 every visit logged "66 hold(s) ... 22 still occupied" in
  ~41 s, holding empty ground. `occupied_slots` now measures the ground per
  frame (see CHANGELOG).
- The Fight tab template alone also matches the other event pages (they
  share the tab bar): visits at 05:36 and 05:56 held slots on the Refinery
  and Training pages (probably while the owner had them open). The page
  check now also requires the field outline.

### Bottom-bar pins (2026-12-06, saturn, 900 x 1600)
- Three page shortcuts left of the main menu button, button centres
  (100/200/300, 1511), chosen in Setup Pins. They show on the mine and on
  every menu page (seen on the Contracts page), so a route can jump page to
  page. The owner moved the third pin from Sell to Drones on 2026-12-06.
- `features/pins.py` holds 50 x 50 icon templates (craft, upgrades, drones,
  sell), matched over all three places at 0.9 (1.00 vs <= 0.38 on another
  icon). The upstream `pins/craft_tpl.png` etc. score only ~0.9 here.
- Users: the Chain suit swap (`drone_suits._open_suits`, Drones pin) and
  `craft_and_buy` (`_open_page` if-step: pin, else main menu -> tile).
  The other menu routes (Contracts, Workshop,
  Construct, Store, items) still go through the main menu; a new pin needs
  a template from a live frame.

### Event snowflakes (observed in frames 2026-12-04/05, saturn, 900 x 1600)
All four kinds are ~60 px sprites that fall through the Fight field at
roughly 35-130 px/s and sway sideways (074011: x 397 -> 386 -> 427 while
y 818 -> 949 -> 1019), so a constant-velocity fit over frames 1-2 s apart
misses many. Observed from `temp/catch_debug/eventflake_*` (now fixtures
`tests/data/event/flake_*`); owner (2026-12-05 08:50): "Basic snowflakes
are also a different colour now."
- Basic, snow stage: pale cyan crystal with white, HSV hue 92-103
  (`catcher.FLAKE`); a swaying one in 11 of the 2026-12-04/05 sets.
- Basic, corrupted stage (from ~05:55 on 2026-12-05): a dark purple
  diamond-shaped flake with a white cross in the centre: outline HSV
  ~(143, 176, 84), greyish-lavender body ~(144, 76, 171). Same hue as the
  pink ground (140, 107, 222), so only the dark outline separates it
  (path ~(147, 69, 133)); outline blob 2400-2700 px after a 5 px dilation.
  Seen 07:40 (074011), 08:37 (083714), 08:59 (085956, over the left border).
  It matches the event currency icon. Before this fix every corrupted
  visit logged "0 snowflake tap(s)".
- Golden (snow stage, 20:22 and 01:23 on 2026-12-04/05): orange-gold burst
  with a white centre and a small white cloud tag, HSV ~(19, 218, 251),
  ~3000 px. A tapped one showed "+10 Snowflakes" (033216, inference from
  the floating text). Corrupted-stage look not seen yet.
- Rainbow (snow stage, once, 2026-12-04 21:36, `20261204_213616`): a
  diamond striped red / yellow / green (blue stripes vanish against snow in
  the colour mask) with a white cloud tag; shares of its bright pixels: red
  0.29, yellow 0.43, green 0.26. Fell down-right (175,330) -> (204,452) ->
  (216,513). It was only logged as a "Rainbow snowflake?" then, not tapped.
- False "Rainbow candidates" before this fix: hue 60 = the green miner and
  the "+1 Bauble" pickup text; hue 148 (from 05:55) = the pink ground's own
  saturated texture; red/gold = walking enemies (the Pudding) on the path.
- Flakes also fall beside the field (owner 2026-12-05 09:13; frame
  `eventflake_20261205_091332_1`: purple flake at (840, 693), right of the
  field, having crossed its outline). Page layout on the Fight page
  (corrupted stage, 900 x 1600): top resource bar y < 165; Player / enemy
  boxes x 130-770, y 170-255 and the Wave line y 270-300; field outline
  x 126-774, y 296-1186; "Seasonal (Christmas)" bar x 130-770, y 1190-1255
  (its arrow opens a menu); tab bar from y ~1362. The page background
  beside the field is HSV ~(128, 145, 163) with cliff shadows
  ~(126, 189, 101); the flake there shows its pale body (saturation ~76)
  and white cross, which the background never has.
- False rainbow taps on the player (live 09:10:41 at (334, 569) and
  09:18:48 at (331, 782), `eventrainbow_20261205_091848_*`): its green HP
  bar, red damage numbers and the gold "+N Coins" popup together made three
  hue bands. Enemy HP bars and damage numbers (red) chained across waves as
  "falling" unknown blobs (09:10-09:24 logs). The map layout changes between
  waves, so decor (vines) can also appear to "fall".

### Bombs
- Veinmorpher Bomb (owner 2026-12-06): unlocked, bomb panel row 1, sixth
  slot (591,1131); 1740 charges at the first look (the shared cap, so
  Battery/D20 refills reach it too). Owner: on floors with unlocked veins
  ores die to any hit, so the screen is always full there; use it up to
  `STAR_MAX_FLOOR`, always in excess, otherwise only inside the star
  tracking preference: on auto-fire while that holds, off otherwise
  (`bomb_policy.veinmorph`). Its auto-fire slot template is from the
  first live switch (2026-12-06 23:56). Open: how often a morph shows (no
  detector for a morphed screen yet).
- Owner (2026-12-03 23:10): only one Plenty, Exp or Transmuter applies per
  rock set ("level"); more are wasted.
- The game's auto-fire is not slow. With charges in stock it spent about
  1.3 Transmuter charges/s (599 -> 514 in 60 s, 23:07). Switching it on for
  0.3 s or 1.5 s fires exactly one charge, and the counter updates about
  1 s later. Its Stop/Auto button is at (121,1075).
- Plenty and the Megabomb were both capped at 1234 at 23:05 (yellow counts).
  The Transmuter's recharge timer showed 5:20.
- Floor 44 rock sets last more than 2 min (rocks need super crits for Lapis,
  and Quartz takes -50% damage).
- World 2 account on saturn (2026-12-03): 12 bombs in two rows, positions,
  Fire All and the effect of each chain bomb in [AUTOPLAY.md](AUTOPLAY.md)
  (Bomb panel). The game's auto-fire (green Stop) fires only the bomb in its
  slot (Exp Bomb) on a slow timer (owner); the other bombs pile up to their
  caps (900+) unless fired.
- Bomb caps (owner 2026-12-04): every bomb has the same cap (1329-1335 on
  2026-12-04) except the Founders bomb, whose count is the number of
  founders (about 70k on 2026-12-04, 90,922 on 2026-12-31). It is spent and
  refills like the others (counts from 0 to 90,922 on saved frames); since
  2026-12-31 (owner) the rotation fires it from 30,000, before that never. The rotation's order is built to
  grow the caps (Battery bomb). It may also be near-best for gems; owner was
  told that with every D20 upgrade unlocked, Cherry -> D20 instead of
  Battery gives slightly more gems, but cap growth is the priority until
  the caps are very large.
- "Auto bomber consumes cherry stacks" toggle (owner 2026-12-04) at about
  (525,1332), beside the fire-mode button (mushroom = Fire All): green with
  "II" = not consumed (owner: always), red = consumed. The bot keeps it green.
- Owner 2026-12-04 13:50: the prestiges plus the partial (deep) dive paid off:
  an Obelisk destroyed in a quarter of the time of one attempt; more contract
  points may bring another down.
- Drone toggle at the right of the bomb panel's top bar (about (681,1073)),
  probed 2026-12-04: a plain toggle, red = drones running, green "II" with
  the tooltip "Drones Paused" = all drones paused. The owner never uses it
  (situational pauses use the middle button). A stray event-collect hold
  paused it 09:42-10:37; the auto-fire step now switches it back.
- Selected bomb (measured 2026-12-04, live frame): a gold frame (BGR about
  75,196,236, 5 px, about 80x80 px) around its slot, and its name, icon,
  recharge and multiplier in the box below the slots ("Cherry Bomb",
  1h55m, 110x). Fire All fires whatever is selected, so a select tap that
  does not register fires the previous selection (`verify_selected`).
- Bomb panel toggle at about (816, 1302). Selected bomb shows its recharge timer; counts show at the icon (yellow `5` observed when full; the cap was 5 for all four bombs).
- Holding **Fire** fires rapidly; a tap fires one charge.
- The panel shows each bomb's charge count; the Bomb Bear suit (maxed) fires a Basic bomb by itself when Basic is at max capacity, so Basic charges are not wasted.
- A 5-round rotation took 57 s and held the action lock 63% of the time at a 90 s interval (2026-11-24); one round per run every 30 s takes 10-11 s.
- Charge counts sit at the bottom right of each panel slot: digits about x 165-174, y 1256-1273 for slot 1 (Basic), slots 90 px apart (Basic, Chain, Plenty, Exp, then a fifth purple bomb, 2026-11-25). White when not full, yellow when full. The digit reader cannot read this font (it read a "0" as "1"); `bomb_interface/count_zero_tpl` (the white "0") scores 0.98-1.0 on zeros and at most 0.53 on other digits or slots (94 saved frames).
- 2026-11-25 (user report: the first bomb is not used up): Basic stayed at 4-5 charges. It gains about one charge per 30 s and the rotation fired one per run, so a full Basic never drained and its recharge time was wasted. Live after the drain steps: 5 shots on the first run, then 2 and stop at "0".
- After a Basic bomb the floor turns over (fresh rock set) about **2.6 s** later. Charges fired inside that window hit already broken rocks.

- Bomb panel toggles (measured 2026-12-04 18:30, identical for every bomb
  selection): right of the auto-fire Stop/Auto button (~(187,1077)) is
  "Auto bomber consumes cherry stacks" (green "II" over a Cherry = not
  consuming, red Cherry = consuming); beside the fire mode button
  (~(525,1332)) is the Chain bomb pause (green "II" + Chain icon = paused,
  red Chain icon = running). Owner: Chain paused on low floors so it does not
  interfere with the specialty bombs, running on deep floors (60+).
- Fire mode button (~(658,1328)): the icon shows the current mode (mushroom =
  Fire All, turtle + "zzz" = slow, rabbit = rapid) and a tap cycles it. Live
  2026-12-05 00:51 the panel sat on slow (`slow_mode_tpl` 1.000; Fire All
  0.682 and rapid 0.177 in ROI [590,1290,740,1370]), the Fire button read
  "Fire Slow" (`fire_all_bomb_tpl` 0.508), and every rotation and
  `bomb_spend_cherry` aborted from 23:03 on 2026-12-04. The
  `bomb_fire_mode_all` helper now clicks a visible slow/rapid icon
  (slow, rapid, slow, rapid in four top-level ifs: Fire All from any mode in
  either cycle direction, at most two taps); `bomb_rotation_fire` calls it
  before the first bomb and `bomb_spend_cherry` after opening the panel.
  The real button's cycle direction was not observed switching (the guard
  reads the icon, it does not assume an order).
- Auto-fire slot (60,970)-(160,1050) shows the auto-fired bomb's icon; the
  Exp template scores 0.78 on the Megabomb icon, so identify the slot by the
  best-scoring template (`floors.slot_bomb`). Founders can go on auto-fire
  like any bomb (owner 2026-12-04: deep floors when Mega/Infinity are empty).
- Pressing the contract floor button switches floor Auto off (like picking a
  floor by hand); the bot's floor Auto guard (30 s) switches it back on unless
  a hold is active.

- Deep-floor mining tests 2026-12-04 (floor 64, Ultra crit+ only / Health
  +500%): clears per 45 s, Mega auto-fire 5 (hold 6), Founders ~1.5,
  auto-fire off with drones 0 (hold 1), drones paused 0 (hold 1). Owner:
  Megabomb (HP slabs) + Chain (more crit chances) solved most of the
  slowness. A centre hold shows the pickaxe radius (faint white circle,
  ~330 px). Saturn ~/scratch/mining_ab.
- Hold geometry (measured 2026-12-10 on floors 63, 60 and 30, drones
  ("right" toggle), Chain and auto-fire paused; saturn ~/scratch/mine_holds,
  script mh.py + union.py):
  - A hold works a disc centred **140 px above the finger**, radius
    ~375-385 px (the faint circle; the pickaxe sprite is drawn there too).
  - An 80 ms tap often does nothing: the pickaxe swings on a timer, so a
    touch must last through a swing (a 1.5 s hold always worked).
  - Hit proof: rocks carrying an Exp mark show an HP label when damaged
    (white text ~60 px above the rock, fades in ~1-2 s; record with adb
    screenrecord). On "Ultra crit+ only" floors the crit-gated rocks only
    label on an ultra crit, so use the other rock type. Every marked rock
    inside a disc was labelled; a rock ~420 px out was labelled once
    (crit/chain effects reach a little further).
  - Rock layout on these floors: a 3 x 5 diagonal lattice, rock (i, j) ~
    (215 + 117.5 i, 295 + 61 i + 305 j); row 3 runs under the bomb panel.
    A 2026-12-04 floor 64 frame showed 2 rows ~405 px apart with an 80 px
    step; the mine-hold positions cover that layout too.
  - Floor 30 (insta-clear): one swing replaced the whole field within one
    frame, rocks far outside the disc included, so shallow floors cannot
    show the reach (the floor clears as a whole).
  - A hold that lands on a lootbug opens the Lootbug loot dialog (taps on
    its row text buy nothing; the bottom X closes it).
  - Positions since 2026-12-10: (420, 590) and (440, 1025) (mine holds and
    Grainbow clean-up holds); before: (450, 480) / (450, 820).
  - Floors: since 2026-12-10 12:45 the mine holds run from floor 55
    (`MINE_HOLDS_MIN_FLOOR`) up to the floor-60 hold; before they started at
    61 (past BOMB_GRAINBOW_MAX_FLOOR 60 and from BOMB_DESTRUCT_FLOOR 60).
- Owner strategy 2026-12-04: "get gud" - buy expensive upgrades where they
  are cheap to farm; Grainbow only on cheap floors (deep Grainbow was not
  practical: auto-fire cannot stop in time). Deferred idea (may be needed to
  afford pickaxe upgrades): a timed mark/destroy burn over all floors that
  catches bonus floors by accident - Transmuter on auto-fire, Mega by Fire,
  or Basic/Founders in a timed Fire press (fires ~20 at a time; worked
  manually, also with the gem rotation bombs in bursts to rush levels).

- Left HUD column (verified on saved frames 2026-12-10): the red-bomb row
  "7 / All" is the banked-lootbug counter, matched by the existing
  `Lootbug/lootbug_bank_all.png` (0.93 on `tests/data/targets/mine_bombs_1029.png`,
  0.44-0.45 elsewhere); it is not a recharge indicator. A zodiac floor adds a
  telescope + zodiac glyph box at about (12, 524) and shifts the buff rows
  about 45 px down. Bomb Recharge buff icon: no frame captured yet (see
  BUFF_ZONE_DETECTOR.md).

### How a Galactic Rainbow floor looks (2026-12-28, saved frames)

- Solid crimson, yellow and teal stars plus sparkles over the backdrop, at the
  same place on the screen in every biome seen (three, World 3 floor 113
  included). A plain rainbow floor has stars striped red to blue instead.
- The violet rings around ore nodes are not a sign of it: plain and plain
  rainbow floors show them too.
- `catcher.galactic_burst` counts crimson and teal pixels and needs both; its
  docstring has the measured gap. The striped-star rule of
  `catcher.rainbow_burst` misses these floors (no green stripe, and the overlay
  pulses across its saturation limit of 180), so `rainbow_burst` also asks
  `galactic_burst` (owner 2026-12-28): `rainbow_lasting()` runs on them and
  `mine_holds` does not hold there, as on any rainbow floor.
- The drone pause button has a fifth look, "Drones Paused on Galactic Floors",
  which `drone_pause.classify` does not know (distance 5.2, logged as "looks
  different"). Not added: `floors._manage_drone_mode` switches every known
  pause mode off.
- Not seen yet: a golden or a prismatic galactic floor.

## Local Workflow Setup (not versioned)

`config/user_workflows.json` is git-ignored (all `*.json` are). Since 2026-12-31
it holds only the workflows that differ from the shipped ones (`format` 2,
docs/RELIABILITY.md "Changing a workflow timer"); a file without `format` fully
replaces the default workflows, except that a missing `founders`, `lootbug`,
`freebies` or `notices` definition is added back at load. The reference setup uses:

| Slug | Auto | Purpose |
| --- | --- | --- |
| `bomb_rotation_early_game` | on, 30 s | Optional close of a leftover menu (`menu/close_menu_tpl`, ROI [405,1471,658,1546]: 1.0 with a menu open, <= 0.27 on the main screen over 239 frames); optional panel open; one round of Exp, Plenty (mark), Basic (break), Chain - one tap each, except Basic: four top-level `if template_not_visible(count_zero_tpl, ROI [150,1245,190,1285], 0.85)` steps fire it again 2.7 s apart (wait 2.4 s + Fire) until its count shows 0 (2026-11-25; about 13 s per run, up to 26 s while draining a full Basic), each bomb in an `if template_visible` (0.9) so locked bombs are skipped; optional panel close. About 10 s per run (2026-11-24; was 5 rounds every 90 s, 57 s per run). The Plenty/Basic/Chain checks reuse the previous frame (`use_prev_screenshot`, 2026-11-24), 3 screenshots less per run. Since 2026-11-25 step 2 is `use_items chaos_totem` (reserve 2; only with `ITEMS_ENABLED`). Since 2026-11-25 the Infinity Bomb (slot 5, purple; wiki: damage multiplier per bomb fired) fires after Plenty and before Basic, so the rocks are marked first and Basic/Chain get the multiplier; it is drained like Basic (four `if template_not_visible(count_zero_tpl, ROI [510,1245,550,1285], 0.85)` steps, wait 2.4 s + Fire). |
| `bomb_basic_rotation_all` | off | Original default rotation (2 s holds); `enabled_default` false so it stays off after restarts. |
| `obelisk_fight` | on, 60 s (only a screenshot when not ready) | If `obelisk/main_ready_tpl` is visible -> call `obelisk_fight_attack`. Since 2026-11-25 the ready branch first runs `use_items primal_meat, rock_cake, juicy_plums, apple, pike` (reserve 0, cooldown key `obelisk`). |
| `obelisk_fight_attack` | helper | Tap the obelisk HUD button at (843,440) (fixed position: its icon changes with every obelisk level, so `obelisk_button_tpl` stopped matching after Obelisk 4), Fight tab; Claim Victory visible (`obelisk/claim_victory_tpl`, 0.9) -> claim; damage warning or no ready Attack -> close; else Attack, hold (450,800) 5 x 8 s, optional Exit and Return To Mines. The damage-warning branch ends with `defer` 900 s (2026-11-24): one check per 15 min instead of one per minute while the pickaxe is too weak. The damage-warning branch also runs `item_cooldown obelisk 7200` (2026-11-25): after the buffs did not beat the armor, no item attempt for 2 h. |
| `auto_prestige` | on, 600 s | If `hud/level_capped_tpl` (0.9) is visible -> call `prestige`. |
| `prestige` | helper | Open Prestige page, swipe down twice (scroll to top); only if the Prestige button is visible -> close menu, call `prestige_execute`; else close menu. Drone points are therefore bought only right before a prestige. |
| `prestige_execute` | helper | Sell All (two taps), call `buy_drone_points`, open Prestige page, press Prestige (2 clicks), close. |
| `buy_drone_points` | helper | Drones -> Upgrades nav, tap the "Drone Upgrades" top tab ([150,112,340,148]), swipe down 3x in area [80,420,820,1350] (scroll to top), click `drones/drone_max_tpl` (optional), `if last_step_failed` -> close menu + re-check Max (fails), click `drones/drone_exchange_tpl` (optional), same check. A miss closes the Drones menu and aborts the chain, so no prestige happens with unspent gold and no menu is left open. Since 2026-11-24 it also reads the drone point counter (`read_number`, ROI [765,172,895,202], key `drone_points`) before Max and after Exchange; unreadable or not increased -> close the menu and abort the prestige. Note: with gold below one point's price the prestige is now postponed until enough gold accrues. |
| `level_up_early_game` | off | Aborts at the locked Contracts tile and leaves the menu open; competes with crafting workflows. |
| `craft_upgrades_early_game` | no triggers | Replaced by `craft_and_buy`. |

Templates for these workflows are versioned under `images/workflows/obelisk/`,
`images/workflows/hud/` and `images/workflows/menu/close_menu_tpl.png`. The
default `pins/close_pin_tpl.png` scores only about 0.65 on this setup.

Local settings (`config/user_settings.json`): `freebies_enabled` and `lootbug_enabled` true (2026-11-24); `FREEBIES_DIAMONDS_PER_CLAIM` 5 (was 28; this pack gives 5, gem statistics before 2026-11-24 are overcounted about 5.6x); `LOOTBUG_CHECK_INTERVAL_S` 15 (was 180, changed 2026-11-24);
Lootbug Free/close templates with `LOOTBUG_CLOSE_POPUP`;
`FREEBIES_CLOSE_TEMPLATE = workflows/menu/close_menu_tpl.png`. Defaults in
`config/settings.py` keep floor trips and selling off.

Pitfalls:
- Two bot processes (seen 2026-11-23: `tray_runner.py` and `main.py` started
  5 s apart) both drove the emulator with separate action locks: menus were
  closed by a feature worker and API commands such as workflow reloads reached
  only the instance owning port 6001. `run_server` now refuses to start a bot
  when the port is taken. Check with the process list if behaviour looks doubled.
- A WebUI tab opened before a workflow change still holds the old definitions;
  refresh before "Save Workflows" or it overwrites the change.
- Workflows reload at execution boundaries (WebUI Reload or command
  `reload_cfg`); general settings and new templates loaded by features need a
  process restart.
- Workflow `if` steps nest up to `WORKFLOWS_MAX_IF_DEPTH` levels (default 3, experiment branch `exp/workflow-engine`; deployed `saturn-autoplay` still allows one level). Deeper logic: a helper workflow via `call_workflow` (max depth 5).
- General settings and code changes need a process restart; on 2026-11-23 a
  correct Freebies setting had no effect for an hour because the bot ran since
  before the change. Compare the last `[STARTUP]` log line with the change time.
- Menu pages keep their scroll position (Prestige, Drones). Scroll to a known
  end before matching or tapping, and prefer templates over fixed coordinates.
- Features that poll the action lock non-blockingly lose to frequent lock users (lootbug, 2026-11-24). A feature with a time-critical target should detect without the lock and then wait for it (`lock.acquire(timeout=...)`), listing itself in `state.workflows_waiting` so a yielding feature pauses.
- A long lock holder starves time-critical workflows; look for
  `postponed - another feature busy` when timing looks off.
- An aborted workflow leaves its menu open; every later HUD-based workflow then silently matches nothing (2026-11-24: the Drones menu stayed open after each failed prestige until a menu-closing workflow closed it). Close the menu before a deliberate abort, and let a frequent workflow close leftover menus first.
- A deliberate abort without nested `if`: an optional click, then `if last_step_failed` -> close menu + a non-optional click on the same missing template.
- Before `reload_cfg`, validate an edited `user_workflows.json` with `config.config_workflows.load_workflow_definitions()` (it rejects `if` blocks nested deeper than `WORKFLOWS_MAX_IF_DEPTH`, combinators with an empty list and conditions nested deeper than 6, which the JSON itself allows) and dry-run it through the engine with mocked screens (see Verification Methods).
- Settings changed in the WebUI apply only after the next restart: on 2026-11-25 `ITEMS_ENABLED` was saved a minute after a restart and stayed off (`[ITEMS] armed (... enabled=False)`, `use_items: ITEMS_ENABLED is off`).
- Workflow matching is grayscale; a step cannot tell a green toggle from a red one (a 1x/5x button matched both states at 0.95+).

## Dashboard work (verification method)

- Preview without the bot: `python tools/dashboard_preview.py --from http://127.0.0.1:6001`
  copies `/api/state` and `/api/logs` once (read-only) and serves this
  checkout's dashboard on port 6099 with that state. Commands only edit the
  snapshot (pause takes 4 s of "Pausing..."), settings are saved to a temporary
  copy, live settings change only the preview process. Templates reload on
  each request.
- Preview's built-in `MINIMAL` state (2026-12-22, PR 6) builds the full shipped
  workflow list (`_preview_workflows`) and watcher diagnostics
  (`_preview_watchers`) with replayed runtime for several rows, including
  Stars daily counts and frame age; its mock consumes `wf_run:` by
  marking the row running for 3 s. `wf_auto:` and feature switches toggle their
  snapshot fields. Workflow editor Save preserves every shipped definition
  unchanged through validation, including all condition kinds, `star_floor`
  modes and `bomb_count_gt.value` as a number or `"excess"`.
- On demand fold state lives in the shared `cardStates['wf-demand']`; the
  `<details>` uses a closed or open boolean while the button text is `+` or
  `−` (the same persisted toggle as the other cards). `loadCardStates`
  restores it on load and the `toggle` listener saves it.
- Queue/scheduler start logs take an explicit `origin` (`watcher`, `timer`,
  `feature` or `manual`) without changing run semantics; timer runs call
  `_run_workflow(..., origin="timer")` directly and queue runs pass the entry's
  `origin`.
- Phone screenshots: `node tools/dashboard_shots.mjs <dir> '<steps>'` (Chrome
  DevTools protocol, no packages). Pitfall (2026-12-10): headless Chrome's
  `--window-size` has a 500 px minimum on macOS, so `--screenshot` at 390 px
  crops a 500 px layout and shows overflow that does not exist. A step can
  print `document.documentElement.scrollWidth` per view; it must equal the
  viewport width. A URL that differs only in its hash does not reload the page.
- Phone warning layout (2026-12-22): the top-bar chips wrap inside the row and
  the connection badge keeps order 1 beside the run state; `chip-warn` wraps
  with `overflow-wrap:anywhere`. Verified at 360, 390 and 1440 px with the
  fallback chip and on the Home runtime warning; all had
  `scrollWidth == innerWidth`.
- Pitfall: Flask's `jsonify` sorts keys, so `/api/config/settings` is in
  alphabetical order; the form restores the registry order itself.
- Pitfall: test objects created inside `vm.runInContext` fail
  `assert.deepEqual` against outer objects (different prototypes); compare a
  JSON round trip.
- Never test controls on the live dashboard (port 6001): the pause button, the
  switches and the Run and Bombs pages act on the running bot at once.

## Strategy store (phase 2)

- The store is the `strategy` section of `config/user_settings.json`; presets
  and fields are in `config/strategies.py`, the read/write actions in
  `features/policy/strategy.py`. The Run page is
  `web/static/js/dashboard-run-store.js` and `-view.js`; the API routes are in
  `web/config_api.py` (`/api/strategy`, `/active`, `/field`, `/reset`).
- Migration runs once, from `web.app.run_server` before the bot thread. To
  re-run it on a development copy: back up the file, delete only the
  `"strategy"` key, restart. It is derived from the settings module and
  `temp/workflow_auto.json`, so a copy with different old keys needs its own
  copy of both.
- Tests: point `strategy.BASE_DIR` at a temporary root (see
  `tests/test_strategy_store.py`). The phase 1 adapter answers only while no
  store exists; a developer's live `config/user_settings.json` would
  otherwise decide the answer. `tests/test_strategy_adapter.py` and
  `tests/test_prestige_safety.py` do this at module level.
- The preview sets `strategy.BASE_DIR` and `settings.TEMP_DIR` to its scratch
  directory. Without that, editing a strategy field in the preview would
  write the checkout's `config/user_settings.json` and
  `temp/workflow_auto.json`.
- Phase 6 removed the retired settings from the registry, validation and
  `LIVE_KEYS`: `FLOOR_PRIORITY`, the three prestige levels,
  `CRAFT_BUY_UPGRADES`, `BUY_ALL_PASSES`, `SELL_SURPLUS`, `CONTRACT_PLAN`,
  `PRESTIGE_TRANSMUTER`, `CHAIN_RUN_FLOOR`, `GRAINBOW_CHAIN_SUIT`,
  `GRAINBOW_CHAIN_SUIT_RESTORE`, `DRONE_PAUSE_BELOW_FLOOR` and
  `SUIT_SWAP_MIN_INTERVAL_S`. `config/settings_migration.py` moves the
  remaining keys and removes these from the registry and the in-memory load;
  `strategy.ensure_store` calls it after the store read, so the raw document
  still seeds the store. The file rewrite removes the old keys once the store
  is saved at the current version (2026-12-30, S4; before that it kept them
  for one release) and leaves a `phase6-<time>.bak` backup, which an older
  build needs. The old reverse-shadow helpers that
  read these attrs (`floors.drones_wanted()`, `floors.chain_wanted()`,
  `floors.chain_floor()`) were deleted 2026-12-13 (audit B6); the strategy's
  `chain.run_floor` (0 keeps the destruct-floor rule) is the only reader now.
- A settings PATCH translates an old key through `settings_migration.MOVED`
  before merging it into the saved document. A stale tab posting
  `floors.STAR_MAX_FLOOR` therefore overwrites a saved
  `account.veins_unlocked_to` and applies live, exactly like a new-name PATCH;
  translating after the merge would leave the saved new value in place.
- Phase 6 tests: `tests/test_settings_migration.py` (fixture, empty/odd
  documents, idempotence, backup, cold-start equality, retired keys
  seeding from the raw document), `tests/test_stocks_settings.py` and
  `tests/test_game.py`. To migrate a development copy without the bot,
  call `settings_migration.migrate_file(root)` after the store has read the
  file; it writes `config/user_settings.json.phase6-<stamp>.bak` once.
- Phase 6 live-copy dry run (2026-12-13, triton, private copy of the live
  settings): original 9 sections / 56 keys, migrated 16 / 80 (new sections
  added, old keys retained). 52 common registered values unchanged; the two
  new stocks settings are additions. Strategy section, current strategy and
  payload equal. A second start leaves the file byte-identical and makes no
  second backup. The previous commit (`eedf3a9`) starts on the migrated file
  with dropped-section warnings, no crash, and 67 of 67 registered values
  and the strategy equal to its pre-migration run. No values were recorded.
- The 2026-12-12 live base added `DEEP_RESOURCE_BOMBS`, `EXP_MIN_FLOOR`,
  `SUIT_SWITCH`, `DRONE_PAUSE_BELOW_FLOOR` and the suit pairs. In phase 2 only
  the floor mode and the old strategy-owned keys move into the store: per the
  plan's "Where new things go" `DEEP_RESOURCE_BOMBS` becomes `bombs.order` in
  phase 3 and `SUIT_SWITCH` with the suit pairs a row in the suit table in
  phase 4; the rest stay plain settings. Until then the migration keeps all of
  them exactly as written
  (`test_the_live_2026_12_12_settings_survive_the_migration`, fixture
  `tests/data/strategy/live_2026-12-12.json`): do not retire them or add a
  half-used store field for them before their phase.
- Retiring the last key of a section leaves the section unknown, and a saved
  `config/user_settings.json` that still carries it no longer validates:
  `normalize_user_settings` raises (`settings.arbiter: unknown section` for
  `ARBITER_AUTOFIRE`, phase 3c `d642bab`). Both readers salvage now:
  `load_user_settings` at startup (a warning) and
  `web/config_api._saved_overrides` for the dashboard (a `[CONFIG]` log line,
  fixed 2026-12-13). Keep a new read path on `salvage_user_settings` rather
  than `normalize_user_settings`, and expect the first save to write the file
  without the dropped key. On rollback the file has to be restored: with the
  key gone, the older build reads the setting's default (`off`).
- Do not add a second writer of the store. The settings endpoint
  (`/api/config/settings/patch`; the full replace was removed 2026-12-30)
  drops any `strategy` section in the request and keeps the stored one (review
  follow-up 3): they existed as a way to arm prestige without `_commit`'s
  confirmation. New code that needs to write the store goes through
  `_commit`. `config/validation.py` mirrors the store's own schema, including
  `prestige.armed_by_owner` as a boolean; when a field is added to
  `config/strategies.FIELDS`, the store validator and the marker handling are
  the only places that need it.
- The scheduler judges a policy workflow with `_wf_auto_enabled(slug, rt)`
  (the strategy), not `rt["enabled"]` (the mirror). If you add a guard on the
  Auto flag, use the same predicate, or a mirror that is a moment behind can
  skip a workflow the strategy enables.
- The six policy workflows keep their Auto button in the Workflows card;
  `toggle_wf` routes it to the strategy store, and every change mirrors the
  derived on/off into `temp/workflow_auto.json` (rollback mirror). Do not
  write those six entries directly: edit the strategy field instead.
- Never write the store section directly (in code, a script or by hand) for
  a live change: call `strategy._commit(mutate, ...)` or one of the public
  actions. `_commit` is the one choke point: module `RLock`, re-read, apply,
  validate, atomic save, cache invalidation and the switch mirror, so a
  path that writes without it can lose a concurrent save and skip the
  checks. A dashboard mutation also passes the preset the card showed; a
  mismatch raises `strategy.StalePreset` (409 `stale: true` from the API,
  the card reloads) instead of landing on the new preset.
- Hand-editing `config/user_settings.json`: a raw `prestige.rule: level|xp`
  is dropped on load with `needs the Auto-Prestige switch (dropped)` and the
  preset keeps `never`. That is the only thing the file may not do. It *can*
  arm, and the docs must say so: `prestige.armed_by_owner: true` in the
  active preset's overrides resolves exactly like the switch, and setting
  `"active"` to `prestige`, `pets` or `happybot` prestiges at that preset's
  level. The dashboard asks before it arms; a hand edit does not ask anybody.
  The owner normally arms with the Auto-Prestige switch (or the API with
  `confirm: true`), which stores the marker on that preset. To see why a
  preset prestiges, read `strategy.payload()` (`rule`, `at_level`) rather
  than the raw file.
- A broken store fails closed and the card shows the failure. A non-object
  `overrides` map or a non-object entry for the active preset reads as
  `never`; an unknown `active` falls back to `deep` with deep's marker
  dropped; a file that cannot be read makes `ensure_store()` run on
  `_fallback_store_section()` (the conservative `Strategy()` record: no
  prestige, no activities, contracts off) and the strategy card renders it
  with the `store_unavailable` note. The fallback mirrors the switches in
  memory only (`persist=False`), so `temp/workflow_auto.json` keeps the saved
  values. Do not "fix" the fallback to the deep preset's defaults: Deep
  Delve would come back on.
- A confirmation is bound to what the owner saw: the card repeats the request
  with `expect: {preset, rule, at_level}` from the 409, and `_commit`
  recomputes the candidate under its lock. A different candidate means a
  second 409 and nothing written. The Auto-Prestige switch is the one caller
  that passes `confirm=True` without `expect` (the click is the arming); keep
  it that way or the switch needs its own candidate.
- Adding a floor mode: `features/floors.FLOOR_PRIORITY_MODES` decides the star
  behaviour, but the strategy store validates against
  `config/strategies.FLOOR_MODE_CHOICES`, the one list
  (`features/policy/strategy` derives its own from it). A mode missing there
  reads as `contracts`, i.e. a silent behaviour change on deploy (2026-12-12:
  the owner's `delve_stars`).
  `tests/test_strategy_store.FloorModeChoicesTest` compares the stored list,
  the record's list, the floors map and the registry's retired
  `FLOOR_PRIORITY` choices, so CI catches the drift.
- One decision reads one record. Call `strategy.current()` once and pass it
  on (`floors.exp_gate_open(floor, record)`, `econ.summary(record)`); a
  function that reads `current()` twice can combine two presets across a
  switch. `econ.buy_all_spent()` and `floors.econ_override()` do this.
- The store cache is keyed by the file's identity, inode change time, mtime
  and size, so an in-place edit or a replacing write with a restored mtime is
  read again. If you change what the store reads, keep a change time in the
  key.
- A present but invalid `prestige.at_level` / `prestige.after_minutes` /
  `prestige.at_floor` in the file means `never` for that preset (an absent one still inherits); the same
  applies to a negative legacy level in the migration, which is dropped with a
  `[STRATEGY] migration:` warning rather than blocking the candidate.
- While the store is unavailable (`store_unavailable()`) the six Auto
  switches refuse with `RuntimeError`; `toggle_wf` logs it and returns the
  state the card still shows. Do not "fix" this by writing from the fallback:
  a save would start from the deep defaults and move all six switches.
- Over HTTP `confirm` alone is not a confirmation: `_strategy_confirmation()`
  requires `confirm: true` plus an `expect` object, so a direct API client
  cannot arm without naming the candidate it saw. The Auto-Prestige switch
  keeps its unbound `confirm=True` because it calls `_commit` itself.
- Any commit that takes a preset's rule out of `never` needs
  `confirm=True`; without it the call returns
  `{"needs_confirm": true, "preset", "rule", "at_level"}` and changes
  nothing. `tests/test_prestige_safety.py` cases 13-16 and
  `tests/test_strategy_store.py` pin that, and
  `tests/test_dashboard_strategy.cjs` pins that the card only adds
  `confirm` after the owner clicked OK (its `stratSend` helper needs the
  `fetch` promises returned; the card's helpers return their promise so a
  test can await the whole flow).

## Adding a setting

Experiment branch `exp/dev-ergonomics` (not deployed). Sections declared in
`config/registry.py` need one row per setting; everything else is generated.
Migrated sections: `bombs` (`BOMB_*`), `arbiter` (`ARBITER_AUTOFIRE`) and
`tuning`. (To remove one again, see "Retiring a setting" under "Bombs, pulse
and suits after PR 5 of the combo rows".)

1. Add `Setting(key, section, default, kind, min=, max=, choices=, hint=, unit=, restart_required=)`
   to `SETTINGS` in `config/registry.py` (kind: `int`, `float`, `bool`,
   `choice`, `text`, or `tags`: an ordered list of distinct tags from
   `groups=((label, (tag, ...)), ...)` with a tuple default, shown as the chip
   list of `web/static/js/dashboard-tags.js`; `STAR_PRIORITY` is the one such
   setting). A new section also needs a `Section(name, label, note)` in
   `SECTIONS`. Order in the tuple is the dashboard and API key order.
   Give the key a plain name in `NAMES` of `config/setting_names.py`; the hint is a
   sentence for the owner, without file names or plan phases. `tests/test_settings_layout.py`
   fails on a setting without a name.
2. Nothing else. Generated from that row:
   - the default in `config.settings` (`registry.install_defaults`),
   - the rule in `config.validation.SETTINGS[section]` (`registry_rules`),
   - override application in `config.user_overrides` (`registry.apply_overrides`),
   - `/api/config/settings` defaults (`web.config_api.settings_defaults`),
   - `GET /api/config/schema` and the dashboard form
     (`dashboard-settings.js`: label, note, hint, unit, select for choices).
3. Do not add the key to `FIELD_HINTS`, `FIELD_UNITS` or the hand-written
   validation and API dicts for a migrated section.
3b. Where it shows (2026-12-30, docs/SIMPLIFY_PLAN.md S4): a section of tier
   Account or Strategy is in the Settings page's default view; any other tier,
   and every hand-written section, is under the closed Advanced fold. To put a
   single setting in the default view, add `(section, key)` to
   `registry.TUNING` (keep it short: it is the list the owner changes in
   practice). `tests/test_settings_layout.py` checks that each entry names a
   setting the form has; the form draws each setting once.
3c. Retiring a setting (2026-12-30): remove its default, rule, API row and
   hint, and add `(section, key)` to `RETIRED` in
   `config/settings_migration.py` (and to the literal table in
   `tests/test_settings_migration.py`). Without that entry a saved value is an
   unknown key and is reported as dropped at every start; with it the value is
   removed silently at load and from the file at the next start, with a
   backup. A key that moved has both its old and its new section listed.
   A workflow condition that read the setting stays registered (a saved
   workflow must keep loading) and gets a fixed answer.
3d. Log levels (2026-12-30): one `<COMPONENT>_LOG_LEVEL` per component, a
   destination (`FULL` file and WebUI, `TXT` file, `UI` WebUI), not a
   severity. Lootbug, Founders and Freebies run as workflows, and a run logs
   through the workflow's logger (`WORKFLOWS_LOG_LEVEL`, or the workflow's own
   `log_level*` fields); their component level only applies to a line written
   outside a run. Do not add a per-event level.
3a. Live or restart (2026-12-10): a row needs a restart unless its key is in
   `LIVE_KEYS`. Add it there only when every use is `getattr(s, KEY)` inside a
   function (the dashboard then applies it at once through
   `/api/config/settings/patch`); a value read at import time or once when a
   worker starts must stay out.
   `tests/test_settings_patch_api.py` fails on a module-level read of a live
   key. For the Run page add `(key, name, plain text)` to `QUICK` (live keys
   only) and, to put it under an activity, its place to `QUICK_PLACE`.
4. Check with `tests/test_registry.py`. Its golden file
   `tests/golden/bombs_section.json` was captured from the hand-written code
   before the migration and proves identical validation messages, API defaults
   and override application for all BOMB keys. Regenerate it only for a
   deliberate behavior change: `python -B tests/test_registry.py --write-golden`.

Row options for the next sections: numeric kinds need an explicit `min`
(0 for non-negative, a negative number to allow negatives; there is no silent
default); the `config.settings` attribute is the key itself (the `attr=`
alias was removed on 2026-12-30), and a key with a dot such as
`stocks.excess` is read with `registry.read(s, "stocks.excess")` inside a
function; `registry.CROSS_CHECKS[section] = fn(values, path)`
is the per-section cross-field hook, run by `validate_settings` after the
per-key rules and raising `ValueError`. Keep the owner rationale for each
setting as a comment next to its registry row, not only in the hint.

Migrating another section (for example `floor_manager`):
1. Capture a golden file from the current code first (copy the capture
   functions in `tests/test_registry.py` for the new keys).
2. Move the rows into `registry.SETTINGS` with the same order, bounds and
   hints (hints currently in `FIELD_HINTS`), add the `Section`.
3. In `config/settings.py` replace the assignments with
   `_registry.install_defaults(globals(), "<section>")`; in
   `config/validation.py` replace the dict with `registry_rules("<section>")`;
   in `web/config_api.py` leave a `"<section>": {}` placeholder at the old
   position (keeps key order) because `api_defaults` fills it.
4. Remove the section's hints, unit, note and label branch from
   `dashboard-settings.js`; the schema supplies them. Compare against the golden.
Not yet migrated: every section except `bombs` (tapping, adb, timing, floor
manager, lootbug, founders, screenshot viewer and the rest in
`config/validation.py`). Rules the registry cannot express (cross-field checks,
lists, nested dicts, free-form strings) stay hand-written next to the registry
rules; a `kind` can be added to `registry.KINDS` and `validation.rule_for`.

## Adding a workflow (two traps, both found on PR #193, 2026-12-26)

Facts about this repo, not about that PR. Both cost nothing to avoid and are
invisible in testing, because a fresh checkout has no saved collection.

- **A new shipped workflow must be added to `RESTORED_WORKFLOWS` in
  `config/config_workflows.py` AND to `WFE_RESTORED_WORKFLOWS` in
  `web/static/js/dashboard-workflow-editor-core.js`.** Without the first, an
  install whose `config/user_workflows.json` predates the workflow never sees
  it: `load_workflow_definitions` returns the saved collection, and a slug
  that is not in it simply does not exist. New code with tests passing and no
  error anywhere, and on an install that has saved one, missing. (The live
  saturn bot has **no** `user_workflows.json`, checked 2026-12-26, so the trap
  is latent there and every workflow comes from the shipped defaults - until
  the first dashboard save. It was asserted twice that evening that the bot
  did have one; it does not.)
  `tests/test_dashboard_editors.cjs` and `tests/test_arch_crosshairs.py`
  compare the two lists as sets, which catches a slug added to one list only.
  **No test catches a slug missing from both** - that is how `agent_jobs` and
  `star_levels` went unnoticed while the equality assertion passed - and none
  is available: 35 workflows ship, 5 are restored and the other 30
  deliberately are not, so "assert every workflow is restored" is wrong and a
  list of 30 exceptions would be a ledger rather than a fix. **The criterion
  in the comment on the tuple is the guard. Read it when you add a
  workflow.**
- **A prestige queued by Run now sits in `workflows_waiting`, not
  `workflows_waiting_urgent`.** Any long-running step that yields to a pending
  prestige must check both queues; an urgent-only check silently lets a
  Run-now prestige wait for the step to finish. The guarantee you think you
  are making is only made for the automatic path.

## Inspector

Experiment branch `exp/dev-ergonomics` (not deployed). Dashboard card
"Recognition Inspector" explains why a template does or does not match.
- Core: `core.vision.find_template_detail(img_gray, template, roi, threshold)`
  returns score, best box, the second-best candidate (best match footprint
  masked out, then the next peak), the ROI actually searched (clamped), image
  and template size and a failure `reason`. `annotate_detail` draws ROI (blue),
  best (green found, red below threshold) and second (yellow).
- API (`web/inspector_api.py`, all under `/api/` so the origin/LAN policy applies):
  `GET /api/inspector/templates` lists images under `images/`;
  `POST /api/inspector/run` (multipart: `template`, `roi` as `x1,y1,x2,y2`,
  `threshold`, `source=cache|upload`, `file`) returns `detail` plus the
  annotated PNG as a data URL.
- No device access: the image is the newest cached slot
  (`core.screen_cache.latest_cached_png`, same as `/api/screenshot`) or an
  uploaded PNG (PNG signature, at most 8 MB and 16 MP, decoded server side).
  The request is rejected with 413 on `Content-Length` (missing or above
  9 MB) before the form is parsed, so Werkzeug never spools an oversized body.
  `source=cache` returns 403 while the dashboard's `screenshot_visible` is off;
  uploads stay available.
  It never calls adb or captures. Template paths must be relative, inside
  `images/` after symlink resolution, and end in .png/.jpg/.bmp.
- Matching is grayscale TM_CCOEFF_NORMED like `find_template`, so the score
  equals what a workflow step would see for the same frame and ROI. Use a
  large gap between best and second score as a sign of a robust threshold.
- Tests: `tests/test_inspector.py`, inspector summary test in
  `tests/test_dashboard_escaping.cjs`.

## Verification Methods

- Unit tests: `OBELISK_NO_DEVICE=1 .venv/Scripts/python.exe -B -m unittest discover -s tests -v`
  and the `node --test` command from `AGENTS.md`. `tools/run_tests.sh` exports
  `OBELISK_NO_DEVICE=1`; `core/adb_helper.adb()` then raises
  `RuntimeError("OBELISK_NO_DEVICE is set")` before a subprocess starts
  (phase 0, plan 2.2 item 1), so a test that reaches a real ADB call fails
  instead of tapping. Resolved 2026-12-11 (fork base `6154fc9`): the five
  `tests/test_screen_cache.py` `PinnedAdbTests` cases that mock
  `subprocess.run` lift the guard for their class, so the full suite is
  green under `tools/run_tests.sh`. One intermittent error was
  seen in unrelated tests (2026-11-24: `test_gem_statistics` and `test_secret_key`; cause: `os.replace` raised `PermissionError` [WinError 5] while the target was briefly open; now retried, see RELIABILITY.md) and did not reproduce on rerun.
- Offline checks: save frames from a read-only pass (open page, scroll, close)
  and run the feature's readers on them (`read_upgrade_rows`, `read_craft_row`,
  `read_floor_panel`, `read_sell_rows`). This caught the missing Demonite icon.
- Live checks: never send own ADB taps or swipes while the bot runs, even
  when `/api/state` shows the lock free; a check is not a lock (a stray tap hit
  "Setup Pins" twice on 2026-11-23). Screenshots are fine. **To look at a page,
  submit an agent job** (`python3 tools/agent_job.py look PAGE --why "..."`,
  docs/AGENT_JOBS.md): it navigates, captures and comes back to the mine inside
  the bot's own queue and action lock, so nothing is paused and the bot keeps
  playing; `pages` first, because a reader may already save what you want.
  `--seen` taps something that has no name yet, if the rectangle you framed in
  an earlier capture is still there. For a tap a job cannot make, use a
  workflow run (`wf_run:<slug>`). Asking the owner to pause is the last
  resort, not the first move: a pause stops automation until someone resumes
  it, while a job holds the lock for a few seconds.
- Workflow dry run: load the edited definitions and run `_run_workflow` from `features/workflows.py` with the test fixture of `tests/test_screenshot_consumers.py` and a `find_template` mock that decides per template name; this checks branches and aborts without ADB.
- Watching a run: poll `/api/screenshot` (read-only) once a second after the run's `starting` log line.
- Logs: `bot.log` in the project root, rotated to `bot.log.1..3` at 5 MB (2 MB until 2026-11-24 held only about 1.5 h, 63% of it screenshot lines).
  Prefer read-only navigation; anything that spends resources must be agreed
  with the user first.
- Template building: crop from a 900 x 1600 screenshot, then score the
  template against all saved frames (true matches about 1.0, others well below
  the threshold) before using it.
- Gray is not one fixed formula (measured 2026-12-13, OpenCV 5.1.0). A
  screencap PNG is RGBA with an `sRGB` chunk, and `IMREAD_GRAYSCALE` on such a
  file converts in linear light: it differs from `cvtColor(BGR2GRAY)` of the
  same pixels on 80 % of a mine frame by up to 32 levels. A PNG without the
  chunk (anything OpenCV wrote) decodes within 1 level of `cvtColor`. Of the
  625 files under `images/`, 99 carry the chunk, 199 are color without it and
  327 are stored gray. Compare gray values only between images that took the
  same route; numbers and consequences in
  [GRPC_MODE.md](GRPC_MODE.md), "Frame parity". Inserting an `sRGB` chunk
  into an OpenCV PNG restores the linear-light route exactly (127 recorded
  frames, 100 % of pixels, 2026-12-13); the gRPC capture method relies on it.

- Construct > Research (23:51, level 140): only two rows, no scrolling.
  Row 1 is "Unlock Deepsea Zone Veins" (Atomic veins 7550, Lapis 85.2m,
  Quartz 85.2m; at 23:51 veins 9835 ok, Lapis 30.4m, Quartz 22.3m). Row 2
  reads "Requires Deepsea Vein To Unlock", so its name and costs appear only
  after the purchase. Set up its target then (row template plus costs).
  After the purchase (00:42): row 1 "Unlock Beach Zone Veins" (Deepsea veins
  11275, two 125m bars, grey and lavender icons), row 2 "Deepsea Vein Spawn
  Rate 2x" (500 gems, Glacialite + Twinklestone 85.2m each).

### Reading run statistics: correlate before grouping (2026-12-27)

Four false findings in one night shared a single shape -- a mechanism fitted to
a comparison of two groups of runs, dead as soon as a middle band or a third
variable arrived. The cause is measurable before any grouping is done. Gold
spent per run on Buy All spans **5.7e12 to 1.4e14 at fixed settings**; with
within-group variance that large and two to four runs per group, the group means
are mostly sampling noise, so almost any partition yields a convincing monotone
"effect" whose direction depends on which runs happened to land where.

Worked example. Four level-200 runs against the two 6.1-minute runs gave "gold/h
fell 2.3e14 -> 7.7e13 as the deepest floor fell 63 -> 48", with a plausible
mechanism (gold income scales with depth). Across all 12 clean runs from
`tools/run_review.py --last 14` (the 23:20 run excluded, the owner paused it):

| relationship | r |
| --- | --- |
| minutes vs gold/h | -0.24 |
| deepest floor vs gold/h | -0.16 |
| deepest floor vs gold per run | +0.06 |
| deepest floor vs gold per Buy All pass | -0.09 |
| minutes vs contracts surplus/min | **-0.89** |
| minutes vs deepest floor | **+0.90** |

The two 6.1-minute runs were simply the two worst gold runs in the set, and the
deepest run of the night (floor 73, 31.5 min) spent 9.0e12 -- second from the
bottom. Adding one middle band (8.5-8.9 min, which turned out to have the
highest gold/h of all) flipped the apparent direction.

**The rule: correlate the quantity against the candidate driver across every
run before grouping at all, and report the correlation rather than the group
means.**

**The companion rule: a near-zero linear correlation is a failed detection, not
a finding.** It fails to establish a straight-line relationship, and that is
all. It does not show there is no effect: not a curved one, and not even a
monotone one, because 12 or 13 noisy runs have little power to detect a weak
trend. To argue absence you need the effect size bounded, not `r` near zero --
state the slope with its units and show that the hypothesised effect would have
moved the data further than the observed range allows. Applied to the same gold column one run later, this one caught
the first real structure in it. Sorted by deepest floor, all 13 runs trace an
inverted U -- 9.8e13/h at floor 48, rising to 6.1e14-1.1e15/h at floor 54,
falling to 1.2e14-4.2e14/h by floors 62-65, and collapsing to 1.7e13/h at floor
73. A quadratic in floor gives R^2 0.32 against the linear fit's 0.06, peaking
near floor 58. A symmetric peak produces near-zero linear correlation by
construction, so "r = -0.16, therefore depth does not predict gold" was a
statement about straight lines mistaken for a statement about the data.

The two rules are the method together and each is misleading alone: the first
says do not partition the data to find a relationship, the second says do not
conclude absence from a straight-line test. Plot or sort by the candidate driver
before concluding either way.

Treat the peak itself as suggestive and nothing more: n=13 against 3 parameters,
R^2 still only 0.32, and depth is confounded with run length (r = +0.90). The
honest statement is that the gold column has a shape, not a driver. In
particular, a quadratic fitted after the owner had already set the prestige
target to 185 is not evidence that 185 was right. If r is near zero there is no effect to explain, and no mechanism
should be proposed for it. Banded tables are for presenting a relationship once
it is established, never for discovering one. Note which of the two robust
relationships above survived without any favourable grouping: a real effect does
not need one.

### Stars on the mine (2026-12-03 frames in `tests/data/catcher/`)

- Star buffs in the HUD buff column (2026-12-08, frame `tests/data/hud/star_gen_buff_active.png`):
  the **star generation buff** is a brown telescope with a "2x" badge (template
  `images/workflows/hud/star_gen_buff_tpl.png`, top part only so a 3x badge still matches); the
  **Auto-catch buff** is a gold star. Owner: Founder packs give both, and Auto-catch lasts longer
  (frame: generation 0:21 left, Auto-catch 4:21). The zodiac-floor telescope box sits above the buff
  column (y 480-620), so the buff search starts at y 600.
- Super star look (owner photo 2026-12-06 06:08, saved sets 2026-12-04 12:04
  and 2026-12-05 21:37): a large pale blue star (HSV ~(102, 80, 240)), violet
  rim (hue 118-128, sat 120+), small sparkle trail, ~140 px, 100-250 px/s.
  Detector: `catcher.super_targets` (SUPER_STAR + SUPER_RIM).
  Palette colours measured on 17 real sets (2026-12-11): body (100, 77, 246),
  shade (107, 113, 236), rim (113, 139, 235) and (120, 155, 216).
- Snow floors (57-59 seen, 2026-12-11): the ground is HSV (108, 66-88,
  220-235), white flakes fall over it, the background has large pale gold
  snowflakes and static yellow lightning bolts; ice flowers (Icebloom rocks)
  are pale blue (97-101, 63-120, 233-255) with violet tips (122, 125, 235)
  and (123, 125, 194) and a magenta centre, and respawn on a lattice. The
  ground sits inside the super-star body mask, so SUPER_RIM needs sat 140 to
  reject the flowers (it hit 56 snow sets at sat 120). Gold stars look the
  same as on other floors (body sat 118).
- A zodiac star is gold (hue 22-34) with a grey zodiac glyph. The glyph cuts
  the body into 2-3 colour blobs, and a small gold sparkle trails about 45 px
  behind. Seen as one cluster (50 px), it moves steadily at about 75-110 px/s.
- On Space floors (25-30) the background scrolls up and down. Orange rings
  and blue comets drift with it, and stars move faster on screen.
- The bot's three frames are about 0.45 s apart (a PNG screencap takes about
  0.2 s), not the nominal 0.25 s.
- A diagonal shower of rainbow stars sometimes crosses the mine (top-left to
  bottom-right, visible in one frame and gone 5 s later; floors 16, 17 and
  27 of the 22:39 sweep, with the bot paused). Unidentified: a star caught by
  auto-catch, or a super star? `[CATCH] rainbow burst` lines record when it
  happens. It is NOT a rainbow floor, but the Rainbow-Floor Bombs
  `rainbow_check` fires on it. It is not the Transmuter's effect either: it
  kept appearing every 1-2 min on floor 44 after auto-fire was switched off
  (23:12-23:14).
- The round button right of the bomb Auto button (about (190,1075)) has two
  states. Normally it shows a green "II" with a small drone behind it; one tap
  turns it red with a berry-like drone icon, and a second tap restores it
  (cycled and restored 2026-12-04 ~00:10, bot paused). The tap that switched it
  produced the diagonal rainbow-star shower at once. So the shower is most
  likely this drone flying across, and "II" means "running, tap to pause".
- **WARNING (2026-12-04 05:05):** with a drone pause mode on, an active pause
  freezes ALL rock damage on this account. The mine field is completely static,
  the floor never clears, and runs stall (02:54-05:05: prestiges at level 55-71).
  The pause button's icon does not change while a pause is active. Keep the mode
  **off** until the bot can release a pause. Static rainbow stars over a frozen
  floor were seen with the pause active.
- **Drone pause mode** (bomb panel top bar, flat button at about (493,1073);
  owner 2026-12-04, tooltips need the game's text setting). Each tap cycles
  off (red, play + gold block) -> "Drones Paused on Golden Floors" ->
  "... Rainbow Floors" -> "... G.Rainbow Floors" (all green "II" + floor icon).
  The icons are pixel-exact (0.0 mean colour difference between frames, at least
  3.0 between modes); templates in `images/workflows/bomb_interface/drone_pause/`.
  Owner: the pause stops drones firing damaging bombs, and a floor clear or a
  manual tap ends it. It is the first half of Grainbow: the rocks wait while
  Transmuter + Plenty mark them. The look of an ACTIVE pause is unknown:
  `drone_pause.watch` (star worker) logs `[GRAINBOW] drone pause button looks
  different` and saves `temp/catch_debug/dronepause_*.png`.
- **Floor 40 flower ores and Founders crates are not rainbow (2026-12-05).**
  Floor 40 (Atomic zone) shows flower-like ores (green/yellow petals, red
  centre; owner: "those ores could be flower like") plus grey robot-head
  ores with red faces. Alone it already sits near the `rainbow_burst`
  thresholds (40-56k saturated px, 6 buckets, entropy 1.2-1.4). A Founders
  crate's parachute (blue and orange stripes, hue bucket 105-120 about 4100
  px) pushed it over (7 buckets, entropy 1.7-1.9), as did two crates on a
  dark floor (06:01). Every saved rainbow frame (400+ in `temp/grainbow`
  and `temp/catch_debug`) has 5600+ px in the pure-green bucket (hue 45-60,
  the rainbow star's green stripe); floor 40 and the crate frames have 700
  px or less (flower green is hue 30-45). `rainbow_burst` now also needs
  3000 px there (`RAINBOW_GREEN_MIN`). Fixtures:
  `tests/data/grainbow/floor40_*.png`, `crates_dark_floor.png`.
- Rocks being mined and replaced change gold clusters between frames: frame
  0 and frame 2 often show the same rock. The matcher rejects any blob whose
  spot is occupied in another frame.
- **Labelled star set (2026-12-05, branch `exp/star-eval`, not deployed).**
  `tests/data/stars/`: 60 saved check bursts from saturn's
  `temp/catch_debug/` (2026-12-04 02:05 - 23:49) plus the 4 catcher
  fixtures, labelled by eye: 43 stars in 40 sets, 24 sets without one.
  Stored as field crops with every pixel below sat 80 / val 160 blacked out
  (3 MB; the gold specs see the same pixels). Score a spec with
  `python tools/eval_catcher.py [--spec JSON] [--sweep] [--raw DIR]`.
  The builder and review montages are in saturn `~/scratch/star_eval/`
  (`build.py` holds the labels and notes; `raw/` the full frames).
  Measured on it (dt from the near-miss log lines, 0.41-0.48 s):
  - Star sprites are palette colours: body hue 28, rim and glyph-adjacent
    edge hue 20; red-glyph stars likewise. Space rings, ore-grid lines and
    Cloud-floor sand are hue 14-20 without any hue 24+ pixel. Stars move
    54-146 px/s in every direction (up as often as down); cluster area
    2800-6600 px.
  - Misses of the old spec (13/43 found): only hue 22+ and val 230 (pale
    and red-glyph stars fall apart), rainbow-floor decor, lava and ore glow
    merging with the star (fixed by dropping pixels set in all three
    frames), stars entering at a field edge (in two frames only), a strict
    0.5-2 area ratio and 12 px fit.
  - False hits seen: Founders crate emblem and canopy (the old spec tapped
    it in 2 sets: opening the crate from the lock-free worker would change
    the UI), ore lattices whose ores respawn one lattice step apart (looks
    like 330-370 px/s motion), the loot list scrolling up (gold Auto-catch
    icon), Cloud-floor sand drifting with the clouds, a floor-change
    sequence with a rainbow shower.
  - Two holdout batches captured after tuning (2026-12-04 23:33 - 2026-12-05
    00:12, 53 sets, all reviewed): first batch 3 hits (2 stars, 1 sand false
    hit, 1 star missed) -> added to the set, `core_min` added; second batch
    6/6 star sets found, 0 false hits (old spec 3/6).
  - Cloud zone sand hides stars (2026-12-15, floor 36, star stream frames
    16:04:44-16:07:12 on saturn): the sand, HSV hue 12-20 / sat 120-160 /
    val 230+, fills ~40 % of the star field inside STAR's colour band and
    drifts, so `static_drop` keeps it. A star touching it grows past the
    9000 px area cap or loses its constant-velocity fit, and two stars
    ~110 px apart chain through their sparkle into one blob. Of 13 stars
    (ground truth: core-hue 24-34 blobs, which the sand never reaches) the
    live bot never tapped 4 and tapped 4 more 1.3-4 s late; it also tapped
    twice at (332, 585) on rainbow-shower sprites (no star). Fix: `catcher.STAR_CORE`, the
    body hue alone, in `catcher.star_targets` beside STAR (replay: all 13
    found within one or two frames; labelled set unchanged at 43/43, 0
    false hits; `tests/test_star_sand.py`, fixtures `tests/data/stars_sand`).
    The other Cloud floors (31-35) share the zone art but were not
    measured. Open: the (332, 585) taps come from STAR, not STAR_CORE.
- Star taps skipped for "other input" (passive_tap settle): 31 of 166 tap
  rounds in bot.log 2026-12-04 (19%). The star stays for seconds, so the
  worker now looks again once with fresh frames after one settle period
  (branch `exp/star-eval`).

### Watchers and screen navigation (experiment `exp/watchers`, 2026-12-05; watch list since PR 3 and frame-loop facts since PR 4, 2026-12-22)
- **Watch list** (`features/watch_list.py`, `features/watchers.py`). The frame
  loop calls `watch_list.run(frame)` once per captured Frame. `watchers.run`
  calls each due watcher's `check(frame)` in list order; a `Watcher` has
  `check`, `every_s`, `needs_mine`, `says` and optional `on_gap`. A hit records
  status and calls `workflows.on_watcher_hit(name, hit)` (switch, pause,
  cooldown, `queue_run`). `register`, `unregister`, `registered`, `get`, `tick`,
  `act`, `fast`, `observe_only` and the old trigger fields are gone.
  `watch_list.names()` is the caller API for trigger validation; the old
  `watchers.NAMES` shim is gone. PR 4 order: `game_running`, `stars`,
  `floor_banner`, `sign_rotation`, `floor_look`, `level`, `prestige_level`,
  `star_buff_start`,
  `star_buff_end`, `exp_buff`, `buff_bomb_recharge`, `starburst_buff`,
  `resource_panel`, `buff_zone_capture`, `drone_pause`, `super_star_log`,
  `rainbow`, `stats_panel_closed`, `challenge_ready`, `freebie_gauge`.
  `game_running`, `stars` and `floor_banner` have `needs_mine=False`.
  `game_running` (every 1.5 s) is the only row checked while the game is
  recorded as not running; the others get their `on_gap` hook. It tolerates
  a template miss for 45 s; `is_game_running()` reads the recorded fact
  (False when no Frame is within 15 s) and only `force=True` captures.
  `level` runs every 5 s and is the only HUD digit reader; it feeds
  `run_tracker.note_level` once and keeps the 60 s XP sample and 120 s stale
  limit. `floor_look` checks every second and keeps the 10 s picture
  comparison internally. `detect_level` and `detect_floor` have no worker
  threads now; `start()` loads templates/profiles only.
- A `Frame` of `None` or a pass while the game is not running calls each
  watcher's optional `on_gap` hook instead of its check. `stars.on_gap()`
  resets the stream and releases a rainbow hold (the old `stars.on_frame(None)`
  call). A raising check is counted while the other watchers run; its error
  line logs at most once a minute per watcher, whatever the text, naming the
  latest error and how many were not logged since the last line. A check over
  150 ms logs with the watcher name at most once a minute. `stars.check` logs,
  resets and re-raises an error so the watch-list error counter sees it.
- Frame-loop snapshot consumers:
  - Floor Auto reads `frames.latest(max_age=FLOOR_AUTO_CHECK_INTERVAL_S)` every
    5 s; after `wake()` it waits with `frames.wait_after(wake_ts, timeout=WAKE_RETRY_S,
    max_age=5.0)` so a pre-wake frame cannot confirm the old floor. No frame is
    `unknown (no frame)`; the confirm/tap still captures `floor_auto_scr`.
  - The stuck guard monitor reads `frames.latest(max_age=CHECK_S * 2)` and logs
    one `[STUCK] no new frame for 60 s` warning when `frames.age() >= 60`;
    emulator restart or a fresh frame re-arms it.
  - Items `_level_capped()` reads `frames.latest(max_age=120.0)` and treats no
    frame as capped (no Strawberries).
  - The notices Test detection endpoint reads
    `frames.latest(max_age=NOTICES_SCREEN_REUSE_AGE_S)`; no frame returns
    503 and there is no capture fallback.
- PR 4 removed `core.screen_cache.get_latest_cached_screen` and its slot
  ranking; `latest_cached_png` finds the newest published slot file itself.
  Retired settings: `RUNNING_CHECK_CACHE_AGE_S`, `RUNNING_ACCEPT_SLOTS`,
  `DETECT_LEVEL_INTERVAL_S`, `DETECT_LEVEL_CACHE_MAX_AGE_S`,
  `DETECT_LEVEL_OWN_SCREEN_SLOT`, `DETECT_LEVEL_ACCEPT_SLOTS`,
  `DETECT_FLOOR_CACHE_MAX_AGE_S`, `DETECT_FLOOR_ACCEPT_SLOTS`.
  `NOTICES_SCREEN_REUSE_AGE_S` remains for the notices test frame limit.
- PR 4 tests: `test_detect_level`, `test_detect_floor`, `test_game_state`,
  `test_watch_list`, `test_floor_auto`, `test_stuck_guard`, `test_items`,
  `test_notices`, `test_screen_cache`, `test_screenshot_consumers`,
  `test_settings_migration`, `test_autoplay`, `test_stars`, `test_replay`, and
  new `test_bot_app_startup` (feature start hooks arm without removed worker
  threads). All simulated; not run live.
- **Add a watcher and its workflow:**
  1. Add `check(frame)` to the feature module (or a new module). It reads only
     the `Frame` or state recorded from earlier watchers, never takes the
     action lock or captures, and returns `None` for a recorded fact or a
     short hit string. A truthy result calls
     `workflows.on_watcher_hit(name, hit)`.
  2. Add one `Watcher` row to `features/watch_list.py` in run order with
     `every_s`, `needs_mine`, `says` and any `on_gap`. `watch_list.names()`
     follows the table and `tests/test_watch_list.py` has one `TABLE` row
     per watcher in run order (module, check, cadence, mine flag), so add
     the row there too.
  3. Name the watcher in the workflow's `triggers` in
     `config/config_workflows.py` (optional `cooldown_s`, `priority` and
     `expires_s`). Auto is off unless the definition sets
     `enabled_default: true` or a saved Auto choice turns it on. A saved
     `config/user_workflows.json` replaces the shipped definitions wholesale
     and hides a new shipped workflow; only the four converted worker slugs
     in `WORKER_AUTO_SEEDS` are restored when missing.
  4. A new step type also needs `config/validation.py` (shape),
     `features/workflows.py` (handler) and `STEP_TYPES` in
     `web/static/js/dashboard-workflow-editor-core.js` (editor label).
  5. Verify with `Frame` objects offline in the watch-list and workflow tests,
     then reload and dry-run the workflow with mocked screens before live use.
  The `rainbow` watcher judges `core.frames.recent(3)`:
  fewer than three frames, an off-mine frame or a span over 3 s leaves the
  rainbow time alone; all three rainbow starts or keeps it, otherwise it ends.
  `stars` clears only the catcher's last star set, never the rainbow time.
  `grainbow` was removed with its watcher: rainbow hold
  confirms `grainbow_fire` directly.
- **Pitfall in tests**: watch-list watchers are singletons and keep
  `last_run_ts` and counters between tests; reset `last_run_ts = 0.0` in setUp
  when driving temporary timestamps. `tests/test_stars.py` drives
  `stars._on_frame`/`stars.check` with `core.frames.Frame` objects;
  `tests/test_watch_loop.py` covers the loop, `tests/test_watch_list.py` the
  table and gating, and `tests/test_frames.py` the store. There is no
  `star_catcher` host left, so build a `Frame` and patch the feature modules
  directly.
- **Screen identification** (`features/ui_nav.py`), template scores on every
  full-size fixture in `tests/data` (2026-12-05):
  - `close_menu_tpl` in (405,1471,658,1546): 1.00 on every menu page
    (Contracts, Workshop, Construct, Store, Chests, Relics, Skill Tree,
    Upgrades, the Event Fight page and the main menu), 0.27 on the mine,
    0.27 on the floor panel and 0.56 on the bank popup overlay.
  - The floor-up arrow (`HUD_UP`): 0.88-1.00 on the mine, 0.54 at most
    elsewhere.
  - The main-menu button (`main_menu_tpl`) shows 0.94 on almost every
    screen, so it does not identify any page.
  - The Construct tile identifies the main menu (1.00; 0.45 at most
    elsewhere).
  - The floor panel has no X; `PANEL_TITLE` identifies it and
    `PANEL_CLOSE` closes it.
  - The bank popup overlay matches nothing and is "unknown", so it is never
    tapped.
- Replay method for refactors of the frame loop and stars: feed saved frames
  through `features.stars._on_frame` as `core.frames.Frame` objects, with
  `passive_tap`, `workflows.queue_run` and `bot_log` stubbed to record calls;
  or replay the loop's capture and consumer with
  `tools/replay.py features.watch_loop.tick` (the old `star_catcher.check_once`
  method is gone). Diff the resulting taps and logs as in CHANGELOG
  2026-12-05.
## Flight recorder & replay

Experiment on branch `exp/flight-recorder` (2026-12-04, not deployed). Ideas
taken from ALAS (error screenshots), MaaFramework (recorded task runs) and
ok-script (frame-source testing); written from scratch.

- Recorder (`core/flight_recorder.py`): with `FLIGHT_RECORDER_ENABLED` (WebUI
  settings section "Flight Recorder", off by default) it keeps in memory the
  raw PNG bytes of every validated capture from `core/screen_cache.capture_screen`
  (no decode or re-encode), every input from `core/tapper` (`send_input`,
  `path`, `passive_tap` with its result) and every `bot_log` line, each with
  thread, running workflow and the first calling function outside `core/`
  (log wrappers such as `_log_step` and lambdas are skipped). Limits:
  `FLIGHT_RECORDER_SECONDS` (90), `FLIGHT_RECORDER_MAX_FRAMES` (120),
  `FLIGHT_RECORDER_MAX_MB` (24); inputs and log lines are rings of 4000/6000.
  Off: each hook is one attribute read (~0.1 us).
- Measured on neptune (2026-12-04, 113 KB live frame): on, `note_frame`
  ~3.5 us per capture, `note_input` ~1.3 us, `note_log` ~1.0 us; 120 live
  frames = ~13 MB. A capture itself takes ~220 ms, so the overhead is noise.
- Incident bundle: `dump_incident(reason)` writes
  `temp/incidents/<YYYYmmdd_HHMMSSmmm>_<reason>/` with `frames/NNNN_<time>_<slot>.png`,
  `inputs.jsonl`, `log.jsonl`, `state.json` (public `config.app_state`
  fields) and `manifest.json` (reason, context, frame list with slot/thread/time).
  The rings are copied under a short lock and written by a thread (~0.5 s
  for a full 120-frame bundle), then the oldest bundles beyond
  `FLIGHT_RECORDER_INCIDENTS_KEEP` (20) are deleted, counted separately for
  automatic and manual bundles (a recurring abort never evicts a manual one).
  Startup logs the limits (`[RECORDER] on: ...`); the first time the ring drops
  a frame it logs which limit applied and how many seconds the frames cover. Triggers: a workflow step
  that reports failure or raises (`features/workflows._incident`, needs
  `FLIGHT_RECORDER_AUTO_DUMP`, at most one per 30 s and one per workflow+step
  per 10 min, named `<ts>_auto_<reason>`), and the dashboard header
  button **Save incident** (`POST /api/incident`, same origin/LAN checks as
  every `/api/` route). With the recorder off a manual bundle holds the state
  and the last 400 lines of `bot.log` only.
- The bundle itself is written by a daemon thread (`_write_bundle`: a `.part`
  directory, then `os.replace`), so `dump_incident` returns the path before the
  directory exists and the endpoint answers at once. Code that must see the
  files joins that thread with `wait_for_bundle(timeout)` instead of sleeping
  for a guessed time: `test_incident_endpoint` polled for 5 s and failed once
  on Windows 3.14 when a loaded runner starved the writer (PR #76).
- Replay (`core/replay.py`, `tools/replay.py`): `FrameSource` hands out saved
  frames in order (bundle manifest order with an optional `--slot` filter, a
  PNG directory in name order, or a file list). `Replay` installs it in
  `core/screen_cache` (`get_screen`/`capture_screen` advance,
  `get_cached_screen` returns the current frame) and
  an input sink in `core/tapper`, so neither ADB nor `temp/` is touched;
  `settings.TEMP_DIR` points at a scratch directory meanwhile (Targets'
  `targets.json` and crops follow it). `time.time` is replaced by a virtual
  clock that only `sleep` and frame times move: bundle frames carry their
  capture time, a `screen()` gets the newest frame captured by "now" (frames
  captured while the feature slept are skipped) or the next one with the clock
  moved to it. A bundle with several slots needs `--slot`. Replay refuses to
  start in a process that runs the bot (`state.cfg` set or the web bot thread
  started), because the seams are process-wide. Functions taking
  `(screen, tap, sleep, log)` get the replay's callables; worker checks that capture through `core` directly
  `(features.watch_loop.tick)` run with `--no-io` and `--state name=json`.
  When the frames run out the run stops with `exhausted: true` and the taps so
  far. Example (G=tests/data/grainbow, C=tests/data/floors/autofire_on_mega.png):
  `python tools/replay.py features.floors.grainbow_mark $G/paused_0.png $G/paused_1.png $G/paused_2.png $G/paused_0.png $G/paused_0.png $G/paused_0.png $C $C $C $C --hold`
  prints "marked, cleared by Plenty" and the seven taps; with only the three
  paused frames it stops "frames exhausted" before the first tap.
  Regression test: `tests/test_replay.py` replays the `tests/data/grainbow`
  paused frames through the real `floors.grainbow_mark` and asserts the
  Transmuter/Plenty tap sequence.
- Limits: frames are only the captures features took (no video); only
  `time.time` is virtual (`time.monotonic` and `from time import time` are
  not); a replayed
  feature still reads live module state (`detect_floor`, `state.workflows`),
  so set or mock what it depends on; jittered `core.tapper` taps are not
  deterministic (use the replay's own `tap`).

## Incident -> test (experiment, branch `exp/incident-tests`, 2026-12-05)

`tools/incident_to_test.py <bundle_dir> <target> [--slot wf_scr] [--name NAME] [--frames N] [--loop-last]`
turns a flight-recorder bundle into a regression test (see "Flight recorder &
replay"). `target` is `module:function` (called with the replay's `screen,
tap, sleep, log`) or `workflow:<slug>` (the workflow from
`config/config_workflows.py` through `features.workflows._run_workflow`;
`_interruptible_sleep` and the clock are virtual, `is_game_running` is true,
tap jitter is 0, `bot_log` is captured).

- Writes `tests/data/incidents/<name>/`: `case.json` (target, frames with
  capture times, scalar `config.app_state` fields from the bundle's
  `state.json`, applied only to attributes that exist and are plain values),
  `frames/fNN.png` (copied unmodified: template matching is pixel-exact, so no
  crop or rescale; over 3 MB in total prints a warning) and `golden.json`
  (result, taps, frames used, virtual seconds, and for a workflow its `[WF`
  log lines with match scores masked), plus `tests/test_incident_<name>.py`.
- Frame choice: a workflow target keeps the slot's frames captured since the
  last `[WF:<slug>] starting` log line (the failed run), at most the last N;
  a function target the last N (10). `--loop-last` repeats the last frame
  when the frames run out, so a code path that goes beyond the bundle (a
  retry) sees the screen as it ended.
- The test replays the case and compares with the golden. A difference means
  behaviour changed: if intended, `python tools/incident_to_test.py --bless
  <name>` and review the `golden.json` diff.
- git ignores `*.json` and `*_scr.*`: add with `git add -f tests/data/incidents/<name>`.
- First case: `deep_delve_menu_retry` from bundle
  `20261205_010408563_auto_wf_contracts_delve_step3_click_template` (the main
  menu tap after a Grainbow run was dropped; Contracts tile not found) against
  the code with the retry branch: the golden shows `main_menu_tpl` tapped
  twice (450, 1508), then the second Contracts tile miss aborting the run
  (`error`), because the bundle holds no frame where the menu opened. 3
  frames, 440 KB.
- Limits: only the case's slot is served; state the code reads that is not a
  scalar in `state.json` stays live; `time.monotonic` is not virtual.

## Bombs, pulse and suits after PR 5 of the combo rows (2026-12-30)

The sections below this one ("Arbiter experiment" and the phase notes inside
it) and many dated notes above describe the old bomb table, the legacy chain,
the suit protocols and the hold modes. All of that code was deleted on
2026-12-30 ([COMBO_ROWS_PLAN.md](COMBO_ROWS_PLAN.md) section 13). Those notes
stay as the record of why the rules were what they were; none of them
describes the running bot. What does:

- One decision: `arbiter.decide` -> the activity claim -> `combos.decide` on
  that claim's row -> bomb, Transmuter pulse, suits. To change what fires
  where, edit a row on the Bombs page (or `PUT
  /api/combos/<row>`), not the code. A new rule that applies to every row is
  a fixed rule in `features/policy/combos.py` (there are six) with its test
  in `tests/test_combos.py`.
- No fallback. No rows, an invalid row or a table error means no bomb
  decision: the slot keeps what is firing and the pulse stops until the next
  good check. The log says why (`[COMBO] decision unavailable: ...`), once per
  distinct error. Do not add a second rule set "for safety": the owner removed
  it on purpose.
- The pulse worker (`features/transmute_hold.py`) reads only the row on the
  fresh decision (`Decision.combo["row_value"]`). A test or a tool that wants
  a pulse must give it a decision with a row; setting a `TRANSMUTE_HOLD_*`
  mode key does nothing (those keys are gone, only timing keys are left).
- Excess is not a reason to pick a bomb or to move the miner any more.
  `stocks.excess` and `stocks.band` are read by the bomb rotation and by Deep
  Delve's liveness only; `stocks.start` only by the pulse.
- Retiring a setting (what PR 5 did 28 times): delete its row in
  `config/registry.py` (and from `LIVE_KEYS` / `QUICK`), add `(section, key)`
  to `RETIRED` in `config/settings_migration.py`, and if `MOVED` carries an
  older name to it, add that older name to `RETIRED` too (the module filters
  `MOVED` entries whose target is retired). The loader then drops the key
  before validation, so an old file never fails to load, and the key leaves
  the file (with a backup) once the strategy store is saved. A value
  another setting depended on needs its own carry rule
  (`_mine_holds_floor` is the example).
- Retiring a strategy field: delete it from `strategies.FIELDS` and the
  presets, add the key to `RETIRED_FIELD_KEYS`, bump `STORE_VERSION`. The
  lenient loader drops the override without a warning and the next start
  rewrites the store.

## Arbiter experiment (shadow mode, branch `exp/arbiter`, 2026-12-04)

Not deployed. Goal: one explainable decision for the contested resources
(floor, auto-fire slot, drone pause mode, Chain, star moves) instead of
if-chains over `floors._applied` / `_parked_floor` / `_max_floor` and loose
`state` flags.

- `features/bomb_policy.py`: the auto-fire rules as pure functions (wanted,
  resource_rest, farm_bomb, hunt_bomb, pick_destruct, delve_next, hunting,
  exp_min_floor). The legacy wrappers in `features/floors.py` and the
  arbiter call the same functions, so the two cannot drift.
- `features/beliefs.py`: `snapshot()` reads every input into
  `Belief(value, source, ts, exact)`. `floor` is exact only when
  `detect_floor` has it fresh; `floor_guess` (parked star floor, else the
  deepest floor reached) is never exact. Bomb counts carry the time of the
  last bomb-panel read (`floors._panel_read_ts`) and are a guess after 10
  min. The applied bomb is exact only when `manage_autofire` saw the slot on
  screen in this check (`floors.last_trace["slot"]`, before it acted);
  otherwise it is `floors._applied`, a guess. Module memory has no
  timestamps: its `ts` is "unchanged since". `snapshot(remember=False)`
  (the dashboard) changes no memory.
- `features/arbiter.py`: `decide()` runs the decision tables on one belief
  snapshot and journals the answer: the bomb and its background hand, the
  Chain, drone pause mode, suit pair, right toggle and mine-hold answers,
  and the activity claim (`claim`/`claims`/`claim_error`, the floor
  decision `features/actuators/floor.py` applies). Owner rule by
  construction: the floor-dependent rules see only an exact floor, old
  counts count as unknown, and on a guess auto-fire may only stay or go off
  (target farming excepted). The old legacy floor-owner model
  (`intents_from`, `floor_owner`, `desired_floor`, `floor_guard`,
  `star_move`, `compare_star`) was deleted 2026-12-13 (audit D6); nothing
  read it outside the journal, and its guard label had compared the claim
  with itself since 4b.
- Shadow hooks: `_step_exp_autofire` (the actuated bomb and slot, the game's
  drone mode afterwards, the reverse-shadow `legacy_bomb`/`legacy_because`)
  and `_step_star_floor` (the claim the step decided on). Every check goes
  to `temp/decisions.jsonl` (5 MB, 2 kept) with `differs`, `repeat`
  (consecutive checks with the same differences) and `evaluated`;
  `[ARBITER] shadow differs (<step>): ...` is logged only when the set of
  differences changes, `shadow agrees again` when it clears.
- Dashboard: the "Why?" card polls `GET /api/arbiter` while open.
- Findings of the port: legacy acted on a guessed floor below 60 and the
  star step could leave a drone-paused rainbow floor; both fixed on
  saturn-autoplay in 0c39cd6 and the arbiter now agrees
  (`LegacyAgreementTest`). Remaining expected differences: the applied bomb
  (arbiter: the slot on screen; legacy: its memory until it notices), bomb
  counts older than 10 min (arbiter: unknown), and a star move during a
  contract hold (legacy star step does not read `floor_hold_until`; the
  contract jump is skipped while parked, so only a fresh buff during a hold
  can trigger it: unconfirmed).
- First live journal (2026-12-05, `exp/arbiter-2`): a Grainbow hold now
  suspends the floor guard (every owner but floor Auto does); after a
  restart the slot on screen seeds the hysteresis (legacy, without memory,
  picks by charges and switches needlessly); drone-state mismatches within
  `DRONE_SETTLE_S` (5 s) of a switch are ignored; contract vs star is
  `CONTRACT_HOLD_BEATS_STAR` (owner decision pending). Summarise a journal
  with `python tools/arbiter_journal.py temp/decisions.jsonl`.
- Evaluation: run the branch for a night, then count `differs` per field in
  `temp/decisions.jsonl` and read the `because`/`beliefs` of each kind. Only
  after the differences are understood should the arbiter take over one
  resource at a time (auto-fire first).
- Phase 3a: the bomb table in shadow (2026-12-12, branch
  `arch/p3a-bomb-table-shadow`, stacked on phase 2). `features/policy/
  facts.py` (named facts and stock levels), `autofire.py` (rows) and
  `guards.py` (guards 1-4, 6) are pure; `arbiter.decide` computes the table
  on the same beliefs and journals top-level `table` and `table_because`
  next to `actuated`. Nothing actuates from it. `_journal_state` now also
  records `settings.TRANSMUTE_HOLD` and `settings.TRANSMUTE_HOLD_FORCE`, so
  a replay can tell the adopted `long` rule from the old trials. Preset bomb
  data (`bombs.order`, `bombs.park`, `bombs.exp`) lives in
  `config/strategies.py` as internal preset data, not stored fields: do not
  add it to `FIELDS`/`field_names()` outside a dedicated order editor, or the
  strategy store's field-shape tests and the dashboard form will expose it.
  `beliefs.config_belief` now carries `exp_gain_ready` (econ) with `None`
  when unreadable; the table treats unknown as open, not closed.
  `tools/strategy_replay.py` rebuilds the beliefs/strategy of every
  `exp_autofire` record, recomputes the table and groups table/actuated
  differences (with `table != arbiter` counts too). It skips trial records
  (FORCE on, or `TRANSMUTE_HOLD` neither `long` nor `off`) in a separate
  count; `long` is replayed. `tools/arbiter_journal.py --ready` now explains
  `deep run:`, `3x Experience buff on:` and `contract floor hold` reasons;
  the last only for the expected legacy/arbiter pair (`arbiter=plenty` or
  `transmuter`) with `delve_live` or an unexpired `floor_hold_until` in the
  record's beliefs, so an unrelated mismatch stays unexplained.
  Review follow-up 1: `config_belief` must also supply `deep_hold_floor`
  (`floors.deep_hold_floor()`, 0 = off) and `climb_floor` (no log side
  effect: the "reached" line is in `note_floor`, not `climb_floor`), or a
  live hold is never claimed. Guard 3 must skip `facts.UNTRACKED`
  (`founders`, no template count). The replay tool inserts the repo root in
  `sys.path` (so the documented direct command works) and exits 2 only when
  no input could be opened. The new `delve_stars` floor mode reaches the
  table only through the `delve` activity; never branch on the mode name.
  Base merge `8aff5ec` brings `delve_stars` into
  `config/strategies.FLOOR_MODE_CHOICES`; `features/policy/strategy.py`
  derives its accepted list from that one tuple, so add a new mode there and
  to the floors map/registry together (`test_strategy_store` pins the three).
  Pitfall: `tests/test_veinmorph.py` imports `test_arbiter` by module name
  and fails only when run as `tools/run_tests.sh tests.test_veinmorph`;
  `discover -s tests` (the full suite) is fine.
  `saturn-autoplay` `305fa2a` (merged next) adds `floors.vein_yield()`: in
  `delve_stars` a target releases its farm floor while the Veinmorpher is in
  excess. `config_belief` carries `vein_yield` and `_claims` skips
  `target_farm` then, so `vein_spend` claims the tick; this is the one place
  the floor mode reaches the claims, through a fact, not a mode-name branch.
  Review follow-up 2: `config_belief` must call the pure
  `floors.vein_yield(peek=True)`; `vein_yield()`/`_vein_excess()` move the
  live `_vein_stars` latch and write the `[FLOORS]` transition line, and the
  shadow path may not do either. `econ.exp_gain_ready()` in the same
  function only does its idempotent `_loaded` file load, which is fine.
  Tests: `tests/test_policy_facts.py`, `tests/test_policy_autofire.py`,
  `tests/test_policy_journal.py`, `tests/test_strategy_replay.py`. Phase 3b
  (coordinator) runs the replay on a copy of saturn's journal; the
  `--ready` coverage requirement still applies (never induce a prestige).
- Phase 4c: the Chain and drone tables live (2026-12-12, branch
  `arch/p4c-chain-drones`, stacked on phase 3a). `features/policy/chain.py`,
  `drones.py` and `mine_holds.py` are pure. `floors.manage_autofire` builds
  `facts.live(...)` from the values it already read (floor, exactness, slot,
  hunting, `policy.current()`, a small cfg dict) and actuates the answers:
  `chain` through `drone_pause.fix_toggles`, the pause mode through
  `_manage_drone_mode(want=...)`, the suits through
  `drone_suits.settle`, and the mine holds by publishing
  `state.mine_holds_allowed`. The legacy answers stay in `last_trace`
  (`legacy_chain`, `legacy_drone`, `legacy_suit`, `legacy_right`) and in the
  journal (`chain_table`, `drone_table`, `suit_table`, `right_table` next to
  `legacy_*`). The right "Drones Paused" toggle is a table row
  (`drones.pause_below_floor`, owner 2026-12-12), not a fixed look: guard 5
  keeps only the Cherry toggle. `floors.drones_wanted` remains only for the
  reverse shadow.
  Pitfalls:
  - The suit actuator is a menu visit (phase 4d): `drone_suits.settle(want,
    urgent, blocked)` owns the hold (a new pair must hold 75 s), the interval
    (120 s per attempt), the back-off (doubling after repeated failures to a
    30 min cap) and the recheck (30 min for a pair in place). The golden
    clear passes `urgent=True` (no hold); do not add other urgent callers
    without the owner. A failed attempt starts the interval too: the game
    rejects a tap with "Capped!" and without this the Drones menu reopened on
    every floor check (2026-12-12).
  - `SUIT_PROTOCOL_ACTUATE` (Tuning, default off, live) gates actuation: with
    it off `settle` returns `status="shadow"` and opens no menu, the golden
    clear included, and the decision stays in the journal. The live interim
    pair switcher (`SUIT_SWITCH`, restored from `79ae57f`: `manage_pair`,
    `queue_when_due`, the floor-manager queue) is then the only actuator, and
    `_step_exp_autofire` runs both in one pass: the protocol's decision as a
    shadow line beside the interim's actual action, so the comparison is in the
    workflow log. With `SUIT_PROTOCOL_ACTUATE` on, `settle` acts and the interim
    is skipped. Never both: a review finding (PR #13) removed the interim once
    and that would have left nothing switching after a deploy. The two clocks
    are separate (`_pair`, `_state`) so a shadowed decision never resets the
    live hold.
  - `blocked` beats `urgent`: a golden clear during a prestige run leaves the
    suits alone (the clear passes `blocked="prestige"`), and an exception
    inside a visit is stamped as a failed attempt so the back-off always runs
    (`settle` never raises).
  - `tuning.SUIT_ACTUATE` (4c's key) is dropped by
    `config.user_overrides.normalize_user_settings` with a warning; it is not
    migrated, because `SUIT_PROTOCOL_ACTUATE` gates a different actuator and
    `floors.SUIT_SWITCH` is the live one. Without the drop, one old key made
    validation reject the whole `user_settings.json` and the bot silently fell
    back to defaults (CodeRabbit F2, PR #13).
  - Store version 4 seeds nothing on a version-3 store: v3 already had every
    4c row, so re-seeding `drones.pause_below_floor` would override the
    preset for an owner who removed that override (CodeRabbit F1).
  - An urgent `settle` skips a pair already on record (`done == want` within
    `RECHECK_S`), and `drone_suits.resume_protocol()` runs on pause -> running
    from `bot_app` (the auto-resume goes through the same command) to forget
    that record and restart the hold. A failed visit that reports "not back on
    the mine" stops the caller's pass before any panel read or auto-fire tap.
  - Live bug carried in from `fork/saturn-autoplay` (identical code, NOT
    changed here): `features/bomb_policy.py:299 exp_floor_block` fell back to
    the resource bomb below `EXP_MIN_FLOOR` without honouring `resource_min`
    or a target's `saving`. Fixed on live in `0d58b78` (`features/floors.py
    exp_floor_early_ok`, the resource rule's own `_resource_rest == "early"`,
    passed as `early_ok` at the call site); merged here, so the branch now has
    the fix and no separate one.
  - The reader is the whole grid anchored on the panel's top border
    (`read_grid`, 2026-12-12), not the first row: Elixir sits in row 2, so
    the old first-row reader saw a free slot, tapped a suit the game rejects
    ("Capped!") and reopened the menu on every check. A grid that does not
    read consistently (`grid_problem`) gets no tap.
  - One slot changes at a time and never leaves two empty slots; a failed
    equip puts the freed suit back once; an owned-but-locked target is
    skipped with a notice. The pair is order-independent: `_apply_pair` keeps
    whichever of the pair is already worn.
  - `drones.protocol` "off" has no rows at all, the golden clear included;
    `drones.chain_clear` is the golden-clear urgency switch, not a put-back
    switch. There is no put-back row in 4d: after a clear the Plenty pair
    stays and the next floor check settles the next bomb's pair.
  - `f.hunting` comes from the caller's fresh floor read; `f.rainbow` (the
    right-toggle row) reads the strategy's `rainbow` activity. A test that
    builds beliefs by hand must add a `strategy` belief or it sees the
    fallback (no activity).
  - A guessed floor returns `None` from both tables (guard 2); the legacy
    `chain_kept_running` row cannot override that.
  - The mine-hold policy is published on every floor check, also while
    `ARBITER_AUTOFIRE` is off; without that publication the worker would
    never hold (it reads `state.mine_holds_allowed`, missing = never).
  - The old keys are gone from the settings model since phase 6, and from
    the file once the store is saved (2026-12-30). `floors.chain_floor()` reads
    `strategy.current().chain.run_floor` (destruct-floor fallback for 0), not
    `CHAIN_RUN_FLOOR`. A saved store row wins over the old key on an upgrade.
  - Store version 4: a missing store uses the preset defaults (the drones
    row 55); a migration or an older store seeds only explicit old keys.
    `CHAIN_RUN_FLOOR` 0 keeps the old "from the destruct floor, paused
    above" rule; an absent key adopts the new running default.
    `GRAINBOW_CHAIN_SUIT` off becomes protocol "off"; a named suit becomes
    `stars_gold` (the preset, so it seeds nothing). `DRONE_PAUSE_BELOW_FLOOR`
    0 becomes the always-running row. Version 4 maps a 4c store's
    `drones.suit` / `drones.plenty_suit` / `drones.chain_restore` to
    `drones.protocol` on the read (`config.strategies.map_retired_suit_rows`
    with a warning), and `ensure_store` rewrites the file at version 4.
    `GRAINBOW_CHAIN_SUIT_RESTORE` is retired and only feeds a note.
  - Review follow-up 1 (PR #6, commit in the changelog):
    - A store already at version 2 seeds only `drones.pause_below_floor`;
      the Chain and suit rows it already has must not be reseeded from the
      old keys (that would overwrite the owner's edits).
    - A migration seed outside its row's range (`chain.run_floor`,
      `drones.pause_below_floor`, and the derived old-setting rows in the
      first migration) is dropped with a note; otherwise `_commit` rejects
      the whole section and the migration fails closed.
    - `facts.plenty_firing` excludes a vein target: `BOMB_FARM_PULSE` there
      pulses the Veinmorpher, and the Midas suit row would otherwise fire.
    - Only `floors.manage_autofire` publishes `state.mine_holds_allowed`
      (with `state.mine_holds_floor`); `arbiter._finish` journals the field
      but never publishes it, and the worker denies a hold when
      `state.current_floor` differs from the judged floor. Tests that patch
      the permission must also patch both floor fields.
    - The Cherry toggle is the constant `drones.FIXED_TOGGLES`, never a
      strategy field or control (owner 2026-12-12); guard 6 skips every tap
      while paused and the next active tick re-enforces it.
    - `drone_suits.swap` frees the remembered `_current` suit when the
      configured replacement moved out; `ensure`/`unequip` clear `_current`
      after a failed attempt.
    - `test_autoplay.CatcherTest.tap_window` pins `event_collect.time` to the
      fresh frame's stamp: `_tap_flakes` projects a flake by the frame age, so
      a slow host made the tap land ~88 px lower than the aim.
    - Both `facts.live` call sites in `floors.manage_autofire` (the main
      table and the suit row) must pass `away` and `hold_mode`; a new input
      added to one call site silently reads its default in the other.
    - `floors._UNSET` must stay copy-safe (`_Unset.__copy__` returns self):
      `test_transmute_hold.ManageAutofireCallSiteTest` restores `floors`'s
      globals with `copy.copy`, which would otherwise create a second
      sentinel, make `want is _UNSET` false and tap the pause-mode button.
  - Owner 2026-12-12: the drones run whenever a workflow is about to leave
    the mine screen; `drones.right_toggle` has that as its top row and
    `facts.live(away=...)` is the input. The mechanism is the automator's
    (merged from `fork/saturn-autoplay`): `core.tapper.LEAVE_MINE_BOXES` and
    its leave hook call `floors.resume_drones_for_leaving`, which now asks the
    table with `away=True` and acts only on "running"; `floors._drones_paused`
    still gates it (only drones the bot paused) and it never acts during the
    owner's pause. `floors.manage_autofire` passes `away=False`; its
    `_note_drones(fresh)` updates `_drones_paused` after every check.
  - Owner 2026-12-12: the Transmuter does no damage, so the right toggle runs
    whenever `f.applied == "transmuter"`, even below the pause floor and on a
    guessed floor. The table row sits below the away row and directly below
    the inverted-hold row; `f.hold_mode` is the input
    (`floors.transmute_hold_mode(floor)`, today "off" or the configured hold
    kind), so the inverted row is inert until the hold is built
    (`docs/archive/INVERTED_HOLD.md` section 6); do not build it without the owner.
    `floors.drones_wanted` takes `applied` for the reverse shadow, and
    `manage_autofire` passes `_applied` to it.
  Tests: `tests/test_policy_chain_drones.py` (one per row and guard, the
  actuator interval), updated `test_mine_holds`, `test_drone_suits`,
  `test_drone_pause`, `test_arbiter`, `test_arbiter_cutover`,
  `test_strategy_store`, and the existing floor-auto/star suites. Still
  unverified: suit income effect; prestige-run-only rows (none induced);
  live Chain/suit diffs need the coordinator's journal comparison.
  Base merge `d0c4e5c` (the phase 2 merge, 52 commits) brings the two new
  live bombs settings, and the shadow mirrors both without actuating:
  `DEEP_RESOURCE_BOMBS` -> `features.policy.facts.value_order` (-> new
  `bomb_policy.deep_order`, the same rank live's `deep_value` builds from the
  preset order; a prestige order passes through, owner decision b) and the
  `EXP_MIN_FLOOR` block -> guard 7 in `features/policy/guards.py`
  (Veinmorpher row, else `bp.resource_fallback` when live's
  `floors.exp_floor_early_ok` would say `early` - gate it through
  `bp.resource_rest(None, ...)`, not `resource_bombs` alone: a target saving
  and `resource_min` must also turn it off; parking is deliberately not
  passed) plus `facts._deep_exp` dropping the Exp entries from the deep order
  below the limit. Facts carries `delve_live` for that `delve` argument.
  `tests/test_policy_autofire.ExpFloorGuardTest` keeps a parity check against
  live's `bp.exp_floor_block`, so a later change to either side fails the
  test. Live's `floors.exp_floor_blocked()` gate belongs to the buff row too:
  below the limit live skips the 3x buff entirely (`2026-12-12 23:36`, star
  floor 46), so `autofire._buff_row` returns the earlier pick rather than
  letting guard 7 substitute the buff's Exp. Replay after the merge still 954 of 955 on the 2026-12-12 journal
  copy (`~/obelisk-journal/2026-12-12/`), same three groups.
- Phase 4a: activity claims in shadow (2026-12-12, branch
  `arch/p4a-activities-shadow`, stacked on phase 3a). New pure
  `features/policy/activities.py`: nine activities in one fixed order
  (`prestige`, `rainbow`, `star_park`, `target_farm`, `vein_spend`,
  `star_follow`, `delve`, `hold`, `climb`), each `(beliefs, params) ->
  Claim | None`. `arbiter.decide` journals `claim`, `claims` and
  `claim_error`; `_finish` records `legacy_owner` and
  `target_prestige_hold` (the legacy owner label was deleted 2026-12-13,
  audit D6; old journals still carry it). Nothing actuates (phase 4b is the
  cutover).
  Design points learned while building it:
  - A star buff outranks target farming in every floor mode (owner
    2026-12-12). `targets.yield_floor()` clears the farm floor but keeps
    `_armed`, so the target has no `target_farm` claim and still blocks a
    prestige through `target_prestige_hold`. Do not model the prestige hold
    as the target claim.
  - Star/vein floor choice must use the live pickers, not a copy:
    `floors.pick_sign` over `floors.star_prefer(...)[0]` for `star_park`
    and `star_follow`, and `floors.vein_prefer()` for `vein_spend` (all
    floors in happybot). `beliefs.config_belief` carries `star_zone` and
    `star_prefer`; a several-range zone (`virtual+cloud`, `valley+stone`)
    is a tuple of tuples, which `bp.in_prefer`/`pick_sign` handle. The
    activities only choose among `floors._sign_floors` remembered from the
    last panel look (`star_floors` belief, `exact=False`), so a claim can
    rest on a stale list; a fresh panel read stays in the live step.
  - `delve_stars` star following is active while Deep Delve is live only
    when the Veinmorpher is in excess (live `active_priority`, saturn
    `305fa2a`); `vein_spend` then claims before `delve` and moves only when
    neither the current floor nor the hold floor lets the Veinmorpher fire.
  - Owner 2026-12-12: the Veinmorpher pre-emption is **not** a
    `delve_stars` rule. In every preset that has both activities,
    `vein_spend` comes before `delve` whenever the excess latch is on (until
    below the hysteresis floor). `delve()` refuses on `vein_excess` even
    when no spend floor is known, so a contract hold cannot start.
    `facts._claims` prefers the live latch (`cfg["vein_excess"]`) over
    `levels["veinmorph"]`, so the shadow activity list agrees below the count.
  - Claim memory (`config.app_state.policy_claims`) is shadow state, updated
    by `activities.remember()` once per shadow tick; it keeps only claims
    with an expiry (the 45 s contract hold). No live path reads it, and
    `remember(None)` prunes without storing.
  - Presets carry `activities`; the transitional `floor_mode` derives them.
    A saved `floor_mode` override is persisted as matching activity
    overrides (`_floor_mode_activity_upgrade`), so the store keeps what the
    owner chose.
  Tests: `tests/test_policy_activities.py` (one per activity, the owner
  priorities, the order, live-picker parity, purity, memory),
  `test_policy_facts` (including the latch), the journal and replay tests.
- Phase 4b: the floor cutover (2026-12-12, branch
  `arch/p4b-floor-cutover`, stacked on 4a). `features/actuators/floor.py`
  turns the winning claim into one action (`auto`, `hold`, `move`, `delve`);
  the `star_floor` step calls `arbiter.decide()` and then the actuator.
  Things learned while wiring it:
  - `arbiter.Decision.claim` is the claim **dict** (`Claim.to_json()`), not a
    `Claim` object. The actuator's `_read(claim, key)` accepts both; any new
    claim reader must too. The replay tool recomputes claims in process, so
    it sees `Claim` objects and works with the same helper.
  - `targets.tick` and `targets.challenge_tick` must not call `move_to()`:
    they set `state.target_floor` (the wanted floor, read by the claim) and a
    provisional claim. `targets.note_farmed()` is the only writer of the
    saved `_farm_floor` reached mark, so the "reach the floors again after a
    prestige" rule cannot be bypassed by a failed move. `_farm_floor` is not
    the wanted floor; do not set it before the move succeeds.
  - The contract hold is the `delve` claim's expiry, not a template side
    effect. `click_template` no longer writes `floor_hold_until`; the
    actuator queues `contracts_delve` once per hold. `delve_active` allows
    the queued run only while the claim says `delve` and the hold has
    elapsed. The gate token is bound to the trigger entry (`claim_token`) and
    exposed as `state.delve_claim_run` for that run only; never reintroduce a
    time-based one-shot token, because a scheduler run or the run's own inner
    check would consume it. When a live hold has no landing
    (`delve_claim_landed`) and no claim-owned trigger, `_queue_delve` requeues.
  - `contracts_buy` must not tap the contract floor button (owner decision
    d). The jump stays in `contracts_delve`; removing the branch from
    `_DEFAULT_WORKFLOWS` does not remove the `contract_follow_on` leaf kind,
    because a saved user workflow may still use it.
  - (Replaced 2026-12-30, SIMPLIFY_PLAN S5c: one applied-claim record in
    `features/floor_view.py`; the flags and `_sync_legacy()` are gone.)
    The old flags stay as views: the actuator's `_sync_legacy()` sets
    `star_floor_active`, `floors._parked_final`, `floors._buff_parked`,
    `floor_hold_until` and clears `target_floor` while another activity owns
    the floor. The auto-fire chain and `detect_level` still read them, so
    dropping the writes would change bombs without touching the bomb code.
  - Phase 4b removed the only writer of `floors._sign_floors`
    (`manage_star_floor`), so the claim path now refreshes it itself:
    `_step_star_floor` calls `floors.refresh_sign_floors()` when a
    `star_park`/`star_follow` claim is active, or no list has been read, and
    `_sign_floors_ts` is older than `SIGN_RECHECK_S` (600 s), then takes a new
    snapshot and decides again. The refresh is one `_open_panel` visit
    (World 1, then World 2 when reached), reads only verified frames, closes
    the panel and never moves; a failed frame leaves the remembered list
    untouched. Keep `_open_panel` as the seam: `targets.restore_after_restart`
    and the panel tests patch it.
  - The refresh has the live star step's guards (review follow-up 3): only a
    `star_park`/`star_follow` claim, or a free floor (`climb` or no claim)
    with an empty list, may refresh. `climb` is the free-floor fallback, not
    a floor owner: a cold start must read on the first pass or no star claim
    is ever made (the #8 rollback, follow-up 4). A free floor is read only
    when `floors.active_priority()` says stars now (stars/platinize, or
    progression/pets/happybot after `climb_done()`), the legacy `following`
    test; leveling and plain contracts never open the panel.
    `refresh_sign_floors()` skips before any tap when the drone pause
    mode is not `None`/`"off"` and `catcher.rainbow_lasting() > 0` (the
    Grainbow floor), or when a fresh frame is missing/off-mine. Do not move
    these checks into `_open_panel`: other callers must still open the panel
    on the mine, and a skipped refresh must leave `_sign_looked` alone so the
    next due step retries after a real read.
  - `star_park` is both a priority label and, in some modes, a real buff
    park. `Claim.buff_park` distinguishes them: `_buff_only` modes
    (progression/pets/happybot/contracts and the no-excess Veinmorpher modes)
    keep an existing park even with a deeper known sign and release when the
    buff ends; `stars`/`platinize` follow the deepest usable floor on the
    re-check. `_sync_legacy()` reads the flag so a `stars` `star_park` is a
    final-follow view, not `_buff_parked`; old journal claims without the
    field keep the old park reading. The reverse-shadow owner map still maps
    both star activities to `star`.
  - Do not use `star_park`/`star_follow` as "which live call ran" labels in
    the journal: in `stars` both can be a hold on the same floor, and
    `star_park` is the priority label when the buff is visible. Use the
    claim's `why` (`following` vs `keeping the park`) and `buff_park` for the
    behaviour, and the owner (`star`) for the legacy comparison.
  - `floor_auto._blocked()` calls `targets.restore_after_restart()` before
    reading `floor_claim_hold`; that keeps the floor-17 restart protection
    (2026-12-03 21:25) now that the guard no longer reads `target_floor`.
  - A resume (`detect_floor.recheck_after_pause()`, live `1a8b564`) sets
    `state.floor_recheck_now` and marks the floor stale because a hand move
    can happen while paused. `reconcile()` must return without publishing or
    tapping while that flag is set and the floor belief is not exact: the
    old claim can otherwise hold the remembered park (`_on_park()` accepts an
    unknown floor) or move from the old read. `floor_confirm` clears the flag
    after the panel read; the next step decides on the read floor.
  - The activity switches are effective only because the claims read
    `Strategy.activities`; live still derived the star step from
    `floors.active_priority()` and ignored `activities.star_follow` /
    `activities.vein_spend`. `test_star_parity.StrategySwitchClaimTest` pins
    the switch-off cases and the plain `contracts` case through the real
    `_step_star_floor`. Keep new floor behaviour in the activity list, not in
    a `floor_mode` branch.
  - A yielded challenge (star buff or excess Veinmorpher) keeps its arm but
    has no floor claim; read the prestige hold from
    `targets.holding_prestige()` (armed and unfinished), not from
    `target_hold` or a claim. Only `targets.note_farmed()` saves the reached
    `_farm_floor` and `_challenge_started`, so a challenge test that expects
    the yellow dot must call it (the actuator does this live).
  - Rebased on live `39fd7b2` through PR #5's `a740e7f`: keep the cutover
    `Decision.bomb`/`hand` and the 4b claim owner map together, keep live's
    `_off_park`/`floor_waiter`, and restore the platinize
    `StarPrefer`/`stone_lowest` picker and preset `exp_min_floor` when a
    merge takes the live `floors.py` side.
  Tests: `tests/test_floor_actuator.py`, plus updated `test_targets`,
  `test_autoplay`, `test_workflow_engine`, `test_veinmorph`, `test_econ`,
  `test_challenges` and `test_watch_display`. Missing data: no prestige run,
  so the prestige claim, climb-floor hold and forced Transmuter are
  INCOMPLETE; Deep Delve and the `contracts_buy` change are simulated only,
  and the owner's live workflow file needs a post-deploy check. Never induce
  a prestige to test them.
- Cutover step 2, auto-fire (branch `exp/arbiter-cutover`, 2026-12-05, not
  deployed, setting off). The setting `ARBITER_AUTOFIRE` (`off` by default, or `on`;
  registry section `arbiter`, dashboard card "Arbiter", restart to apply).
  With `on`, `floors.manage_autofire` still reads the screen (floor panel,
  bomb panel, slot, counts), computes legacy's `want` and does the taps.
  Between the two it asks `floors._arbiter_want()`: a `beliefs.snapshot()`
  with this check's own reads put in (the floor `detect_floor.known_floor()`
  gave, else the `current_floor()` guess, never exact; the Exp count read
  now; the `saving` legacy computed), then `arbiter.decide()`. Its
  `autofire` is actuated; legacy's is kept in `last_trace["legacy_autofire"]`.
  `shadow_check` then journals legacy against the actuated decision
  (`"mode": "arbiter"`, same `differs` texts) and logs `[ARBITER] legacy
  would differ (exp_autofire): ...` when the set changes. Chain, drone pause
  mode and the floor stay legacy (their `differs` are still arbiter-shadow).
  Guard rails: an exception in the arbiter, no Decision, `autofire` None
  or a value the actuation cannot tap (`pulse`) -> legacy's `want` for
  that check, `[ARBITER] auto-fire falls back to legacy` at most every
  10 minutes (`ARBITER_FALLBACK_LOG_S`). The farm pulse (`BOMB_FARM_PULSE`)
  returns before the decision and stays legacy. Rollback: setting `off` + restart.
- Equivalence (`tests/test_arbiter_cutover.py`): the manage_autofire
  scenarios of `test_autoplay.py`, `LegacyAgreementTest` and the plain
  farming case tap the same with `off` and `on`. The two `test_autoplay`
  tests as written do not pass with `on`, because they mock the
  legacy wrappers (`wanted_bomb`, `pick_destruct`) the arbiter does not call;
  the equivalence test gives the charge counts those mocks stood for.
  `test_guessed_deep_floor_changes_nothing` as written also hides a real
  difference: the slot shows Founders, memory says Exp, floor guessed:
  legacy re-applies Exp from memory (taps the Exp slot), the arbiter keeps
  Founders (owner rule). Confirmed as a legacy bug and fixed on
  `fix/legacy-guess-slot` (2026-12-05): `manage_autofire` now reads the
  slot before deciding, seeds `_applied` from it (also after a restart:
  Mega shown is kept, no switch to Infinity) and, on a guessed floor, only
  keeps what is applied or switches off (target farming excepted), the
  arbiter's exit rule. Both cases agree now (`SlotFirstAgreementTest`,
  `test_guessed_floor_keeps_the_slot_not_the_memory`). The remaining
  divergence case is stale counts (panel closed, Exp count 15 min old:
  legacy switches Plenty -> Exp, the arbiter keeps Plenty).
- Phase 3c on the phase 2 base (merge of `arch/p3a-bomb-table-shadow` head
  `4c9ee98`, 2026-12-13): the live chain moved twice after `5bd9c50`, and both
  moves had to reach the reverse shadow as well as the table. Below
  `EXP_MIN_FLOOR` live skips the 3x buff row (`floors.exp_floor_blocked`; the
  2026-12-12 23:36 fix after the buff's blocked Exp fell back to "off" on star
  floor 46), so `legacy_obs` sets `Obs.exp_buff` to "the row fires" and
  `autofire._buff_row` returns the earlier pick; and the Exp floor block's
  fallback is gated by `floors.exp_floor_early_ok` (not a saving target, not
  below `resource_min`, `parked=None`), which the cutover branch deleted with
  the live chain, so `legacy_autofire._exp_floor_early_ok` and
  `guards._fallback_ok` both answer it with `bp.resource_rest(None, ...)`.
  Consequence for tests: below the limit the buff can no longer be the way
  into guard 7, so the `ExpFloorTest` fallback cases call
  `guards.apply(f, "exp", ...)` directly, and a deep run never picks Exp
  below the limit (the value order leaves it out) - only a prestige order
  does, which is where the shadow's block fires. The `_Check` harness now
  takes `star=` for the star-floor case, and `tests/test_arbiter_cutover.py`
  keeps one copy of the ported live tests (the merge had duplicated them
  around the module trailer).
- Phase 3c on the live branch (merge of `fork/saturn-autoplay` at `20da259`
  into `f2c81ea`, 2026-12-13): `20da259` is the PR #4 merge, i.e. this branch's
  own phase 3a content plus live `1364c36` (drone suit grid re-read up to 1.5 s
  after a tap, failure frames in `temp/suits_fail`). The merge was clean
  because the suit code is phase 4 code the cutover never touched, and no
  bomb-path rule moved, so the table and the reverse shadow are unchanged.
  PR #7's base is `saturn-autoplay` now; deploy still waits for the
  automator's shadow window on #4.
- Phase 3c cutover (branch `arch/p3c-bomb-cutover`, commits `46f93fe`,
  `1206980` and the reverse-shadow commit, PR #7, 2026-12-12): the bomb table
  actuates. `floors.manage_autofire` keeps its screen reads and its
  taps, asks `arbiter.decide` (the table's `judge` plus the shadow floor
  owner) and switches to `decision.bomb`. `floors.last_decision` holds
  `(Decision, beliefs)` and `_log_decide` writes one `[DECIDE]` line per
  changed decision. `ARBITER_AUTOFIRE` is deleted as a switch (registry row,
  validation rule, dashboard labels) and so are the module-level legacy
  helpers (`wanted_bomb`, `star_park_bomb`, `early_swap`, `econ_override`,
  `transmute_force_here`, `_arbiter_want`).
- Phase 3c reverse shadow (coordinator 2026-12-12, after rejecting the first
  cutover): the legacy chain is **not** deleted. `features/policy/legacy_autofire.py`
  is a pure function of a frozen `Obs` (`decide(obs) -> (bomb, reasons)`) with
  no taps, logging or state, and `floors.legacy_bomb(...)` journals its answer
  every check as `last_trace["legacy_bomb"]/["legacy_because"]`
  (top-level `legacy_bomb`/`legacy_because` in the arbiter record). The
  journaled value is `legacy_autofire.actuated(obs, bomb)`: the chain answers
  categories where the live code read the frame, so "early" (a resource bomb)
  becomes the stock the panel chooser would have taken and "destruct" is
  already resolved; "off"/"pulse" pass through. Deleting the shadow waits
  for one prestige run's journal, where the tables have to agree (missing
  data: no prestige is induced). `tools/strategy_replay.py` reports
  `table == legacy` (`agree_legacy`/`legacy_records`) and
  `tools/arbiter_journal.py --ready` adds a "reverse shadow" item.
- Phase 3c row 6, the Veinmorpher's own answer (coordinator follow-up
  2026-12-12, journal `2026-12-12c`): the value order alone loses the
  owner's below-excess Veinmorpher on preferred star floors - its
  `veinmorph available` entry sits after the resource excess entries, so at
  1618 charges on floor 60 with Plenty in excess the table took Plenty while
  live took the Veinmorpher. `autofire._star_vein_row` now asks the live
  picker (`_vein_eligible(f, None)` = `floors.vein_prefer` -> `bp.veinmorph`,
  reading `cfg["star_prefer"]`, `star_max_floor`, `veinmorph_min_floor`)
  after the contract row and before the park order and the value rows, and
  stands aside on a prestige run whose Exp can fire (owner 2026-12-10). Do
  not re-implement the preference in the table: `floors.vein_prefer` owns
  the zone (`STAR_PREFER_ZONE`) and the happybot override, and the row only
  consumes its answer. Pinned by
  `test_policy_autofire.test_row_6_the_veinmorpher_below_excess_on_a_preferred_star_floor`.
  Precedence against a bomb in excess is **3c-C2, decided by the owner
  2026-12-12: the resource bomb in excess wins** (today's actuated
  behaviour), so row 6 stands aside when the value order has an excess entry
  (`_excess_pick`), and Exp below `EXP_MIN_FLOOR` is guard 7's. Pinned by
  `test_row_6_c2_a_resource_bomb_in_excess_wins`. The row is live on 3 of the
  1099 checks in journal `2026-12-12c` (unread floor, applied Veinmorpher
  kept).
- Phase 3c 3b group C1 decided (owner 2026-12-12): during a contract hold the
  table switches to the most valuable resource bomb in excess - the legacy
  deep pick - not the applied one. It is the table's rule
  (`features/policy/autofire._contract_row`: the first resource entry in the
  strategy order that is in excess, else the available pick), not a
  post-decision override, so `floors` has no contract-hold special case and
  `arbiter_journal` needs no explanation class for it. Pin:
  `test_policy_autofire.test_row_5_contract_floor_takes_the_resource_bomb_in_excess`
  (both in excess -> Transmuter, only Plenty -> Plenty, none -> available)
  and `test_arbiter_cutover` (the cutover actuates it and the reverse shadow
  agrees). A preset whose order lists Plenty first keeps that order: the rule
  reads the strategy, not a fixed list.
- Owner note for phase 4a (C1 follow-up, not 3c): a Veinmorpher in excess is
  supposed to pre-empt contracts from taking the hold at all - the activity
  order must let `vein_spend` claim before `delve`. Today owner decision c
  only changes the bomb inside the hold. Rollback of the whole phase is a
  revert of its commits.
- `DEEP_RESOURCE_BOMBS` (owner 2026-12-12 ~20:00, live `5bd9c50`, `LIVE_KEY`,
  live value `plenty`): which resource bombs the deep order carries and in
  which rank, and below `EXP_MIN_FLOOR` no Exp Bomb in it at all. The owner's
  reason: "confirm that Veinmorpher or BoP will be used. Currently we want to
  collect super stars and gold." Mirrored in the redesign as the plan's 11
  "where new things go" says (an owner preference between bombs belongs in
  the strategy's bomb order): `bomb_policy.deep_order(order, choice, exp)`
  rewrites the preset order per stock level and `facts.value_order` applies
  it to a run that does not prestige - the gate live's own deep pick has - so
  a prestige order keeps Exp first. Two deliberate look-alike differences
  from live, both harmless today: a preset's generic `resource` entry is kept
  as it is (live rebuilds its own flat deep order and ignores the preset),
  and live's parked pick passes the *parked* floor while the table
  `order` uses the current one (the deep preset has no park order, so it
  cannot show). Pinned by
  `test_policy_autofire.DeepResourceBombsTest`,
  `test_legacy_autofire.DeepResourceBombsShadowTest` and the whole-check
  `test_arbiter_cutover.DeepResourceBombsCutoverTest` (table == shadow for
  each of the three values below and above the floor, the fallback, and an
  excess Veinmorpher against Plenty). The reverse shadow must carry the same
  `deep_choice` in `Obs` (`floors.legacy_obs` fills it) or the journal starts
  reporting false differences.
- Phase 3c merged `fork/saturn-autoplay` (`cacf207`) and took `da87107`'s
  hold-floor fix: the Plenty swap belongs to the floors where the worker
  holds (`floors.transmute_hold_here`: TRANSMUTE_HOLD_MIN_FLOOR, live 60).
  The table mirrors it in `_hold_applies` (cfg `transmute_hold_min_floor`,
  from `config_belief`) and therefore `Decision.hand` is None below the
  floor; the reverse shadow mirrors the live call by passing
  `transmute_hold_here(exact)` as `hold_on`. Trap: any new table rule that
  reads a *setting* needs the key in `config_belief()` too, or the table
  silently runs with the fallback (`f.cfg.get(...)` returning None); the
  hold's floor gate and the earlier hold would both have been wrong that way.
- Phase 3c `Decision.hand`: the decision names the background input it
  adds beside the slot, `{"bomb": ..., "style": "hold" | "press"}` or None
  (`autofire.hand()`, journaled as `canonical decision.hand`; also in
  `floors.last_trace["hand"]`). `features/transmute_hold.py` fires what the
  decision names and stops with "no background input in the decision" when
  there is none (review follow-up 1, B1: no fallback to a held Transmuter, and
  the frame must show the decision's slot bomb on auto-fire before any Fire
  input), so the bomb is decided in exactly one place; the worker
  keeps its own frame checks (panel, selection, slow mode, charges) and its
  timing settings. `read()` no longer carries `slots["plenty_auto"]` (the
  slot belongs to `floors.manage_autofire`); its tests read the slot through
  `floors.slot_bomb` directly. The inverted hold (designed on
  `saturn-autoplay`, deliberately not built here) is
  `{"bomb": <mining bomb>, "style": "press"}`, which the worker does not
  actuate yet: it answers "hand press ... not supported".
  `decision.hand` values are a closed set per phase; a new value needs the
  worker to learn it in the same PR.
- Phase 3c forced-hold fix and a test-hygiene trap (both found 2026-12-12
  through one order-dependent failure of
  `test_transmute_hold.ManageAutofireCallSiteTest.test_forces_plenty_on_the_hold_floor`):
  the hold's force gate required `f.activity == "hold"`, but the activity is
  the *top* claim and `delve` (#7 in the design table) outranks `hold` (#8),
  which is the live state whenever `contracts_delve` is on and a resource bomb
  is in excess. `_forced_hold(f)` now mirrors the legacy
  `transmute_force_here`: `"hold" in f.claims` and every other claim is
  `delve`, so owner decision c (a vein spend pre-empts a hold) and target /
  star / rainbow / prestige claims still win. The trap: any test that calls
  `strategy.set_field` (or toggles a policy switch) fills `state.workflows`
  through `features/workflows.apply_policy_switch`, and
  `features/policy/strategy._build` derives the activities from that map, so
  every later module sees `delve` + `target_farm`. Save and restore
  `state.workflows` in such a test (see `tests/test_floor_priority_api.py`).
  A test that pins an activity must also state the workflow map it assumes.
- Phase 3c pitfall, found by `tests/test_transmute_hold.py`: the table's
  hold reads `cfg["transmute_hold"]`/`cfg["transmute_hold_force"]`, so
  `features/beliefs.config_belief()` must carry both settings. Without them
  the adopted `TRANSMUTE_HOLD=long` silently made no pick Plenty.
  `test_config_belief_carries_the_transmute_hold` pins it.
- Phase 3c table fix, found by `tests/test_veinmorph.py`: the farm row had
  used `_vein_eligible` (the star-park eligibility, gated on
  STAR_MAX_FLOOR and the star preference) where the owner rule 2026-12-07 is
  "a target that farms its veins gets the Veinmorpher from the standard
  buffer, on any floor": `_farm_row` now calls `bp.vein_farm` and keeps the
  applied Veinmorpher while the count is unknown. Pinned by
  `test_policy_autofire.test_row_2_a_vein_farm_fires_from_the_buffer_outside_the_preference`.
- Phase 3c test-fixture rule: `tests/test_arbiter.make()` now carries an
  explicit `strategy` belief built from the fixture's workflow toggles
  (prestige rule from `auto_prestige`, activities from `contracts_delve` /
  `grainbow_fire` / `target_upgrade`, the prestige bomb order when the rule
  is not never, else the deep order), because `arbiter.decide` reads the
  strategy. `tests/test_veinmorph.py`'s expectations were moved to the live
  Exp tiers (the workflow step's `0:44,excess:38`, not the module's
  `0:38,300:19,excess:1`): on floor 33 an excess Exp does not fire.
- Phase 3c test moves. Deleted because they only tested deleted code (their
  owner rules live in `tests/test_policy_autofire.py` and
  `test_policy_facts.py`): `test_autoplay.test_wanted_bomb_by_floor_and_stock`,
  the `wanted_bomb` halves of `test_delve_keeps_resource_bombs`,
  `test_destructive_bombs_from_floor_60` and
  `test_happybot_exp_gate_follows_floor_tiers`, the two `star_park_bomb`
  lines of `test_deep_hold_floor_holds_and_star_parks_leave_it`,
  `test_transmute_hold.test_force_floor_gate`, and
  `test_econ.AutofireOverrideTest`. Ported: `test_autofire_state_is_read_from_the_screen`
  and `test_guessed_deep_floor_changes_nothing` now give the table the
  charge counts their legacy mocks stood for, and
  `test_forces_plenty_on_the_hold_floor` split into
  `test_an_excess_veinmorpher_preempts_the_forced_hold` and the no-excess
  case (owner decision c: an excess Veinmorpher gets a floor to spend on, so
  the table's `vein_spend` claim beats the forced Plenty).
- `tests/test_arbiter_cutover.py` is repurposed: `CutoverTest` pins the
  actuation, the journal record, the one line, a table error and the
  absence of the setting and the legacy helpers. `ReadyTest` still pins
  `tools/arbiter_journal.py --ready` on the old journal shape.
- Exit criteria: `python tools/arbiter_journal.py --ready` prints a checklist
  (exit 0 only when all are met): at least 300 `exp_autofire` checks
  (`--min-checks`); a prestige, a contract jump, a Grainbow run and target
  farming seen in the journal (intents `contract` / `grainbow` / `target`,
  `target_floor`; prestige = the read floor falls from above 5 to 1-2, or
  the deepest floor drops from 10+ to 5 or less) or in the `bot.log*` lines
  inside the journal's window (`[WF] mark_prestige`, `[RUN] new run`,
  `[WF] floor Auto held off`, `[GRAINBOW] floor N:`, `[WF] target_upgrade:
  farming`); unexplained auto-fire differences at most 1% of the checks
  (`--max-unexplained`). Explained: the reasons name the slot seeding the
  choice, counts too old, the applied bomb from memory or the guessed-floor
  owner rule; for older journals the same facts are read from the
  beliefs. Since the slot-first fix, records whose legacy trace carries
  `slot_first` are excused only for counts too old: a slot vs memory or
  guessed-floor difference there is a bug again. Other kinds (star move, floor guard, drone state) are listed
  but do not gate: they belong to later steps. On the live journal
  2026-12-05 04:15: 218 checks (not enough), prestige not seen, the rest met
  (the one auto-fire difference is the restart case): NOT READY.

## Workflow engine (branch `exp/workflow-engine`, 2026-12-05, not deployed)

Experiment on top of `saturn-autoplay`; the live bot does not run it.

- **Condition registry.** Each condition kind is a function registered with
  `@condition("kind", ...)` in `features/workflows.py`; it gets
  `(cond, kind, ctx)` (`ctx.wf`, `ctx.last_ok`, `ctx.on_missing`,
  `ctx.depth`) and returns `(result, abort)`. The former if-chain moved into
  these functions unchanged. `config/validation.py` keeps the list of leaf
  kinds (`CONDITION_LEAF_KINDS`; validation must not import the engine) and
  `tests/test_workflow_engine.py` checks both lists are equal. Adding a kind:
  register it, add it to `CONDITION_LEAF_KINDS`, add it to the editor's
  `CONDITION_KINDS` (field editors only where it takes parameters).
- **Combinators.** `{"kind":"all","conditions":[...]}`,
  `{"kind":"any","conditions":[...]}`, `{"kind":"not","condition":{...}}`,
  nested up to 6 levels (`MAX_CONDITION_DEPTH` in both files). Children run in
  order and stop early (all at the first false, any at the first true). An
  abort request (template miss with `on_missing_template: "fail_wf"`) from any
  child aborts at once, also under `not`. Validation rejects empty lists, a
  `not` without one object, unknown keys on a combinator, and runs the leaf
  checks (template path, level value) on every enabled leaf.
- **Merged kinds as combinators.** New leaf `delve_on` (Deep Delve live,
  without the floor-hold part). `delve_active` equals
  `all[delve_on, floor_free]` and `floor_free` equals
  `not(any[star_floor_active, target_farming])`; the tests check every input
  combination and that `delve_on` (which keeps a hysteresis) is called as
  often as before. The old kinds stay for saved workflows.
- **Stateful kinds go first in `all`/`any`.** Children stop early, so a
  kind listed after the deciding child is not evaluated at all. `delve_on`
  updates its hysteresis on every evaluation (features/floors.py
  `_delve_live`); listed second, behind a false child of `all` (or a true
  child of `any`), it would skip updates and switch late. List `delve_on`
  (and any future kind that keeps state) first. The editor's JSON hint says
  the same.
- **Nested `if`.** Up to `WORKFLOWS_MAX_IF_DEPTH` levels (settings section
  `workflows`, 1-6, default 3, WebUI Settings; restart). A deeper `if` is
  rejected on save/load and skipped with a log line at runtime. Nesting adds
  nothing new for safety: the run holds the action lock for its whole
  duration, every step list checks cancellation before each step, and a
  failure deep inside returns `error` through every level.
- **`wait_stable` step** (MaaFramework's pre/post_wait_freezes): fresh frames
  in the workflow's own slot (`_wf_screen(force=True)`, never an older frame)
  every `interval_s` (0.2); stable when the mean absolute grey difference in
  `roi` (blank = full screen) stays below `threshold` (2.0) for `stable_s`
  (0.5); gives up after `timeout_s` (5). A timeout fails the step only with
  `required: true`. A failed capture restarts the stable window. Untested in
  game: thresholds for animated screens (sparkles, moving ores on the mine)
  are not measured, so use an ROI over the menu being waited for.
- **`max_times` and `on_error` on every step** (including `if` blocks).
  Before using `on_error: "continue"` on a step that opens a page (tap
  a HUD button, click_template), guard the later fixed-coordinate taps with a
  template condition (an `if template_visible` on the expected page, or
  `if last_step_ok`): after a failed open the screen is not the expected one
  and blind taps land on whatever is shown. The editor's On Error hint says
  the same.
  `max_times` caps executions per top-level run, keyed on the step object;
  the engine has no loops, so this only matters when the same helper is
  called repeatedly with `call_workflow`. A capped step is skipped, not
  failed. `on_error: "continue"` logs a failure (false result or exception;
  for an `if` block, an error inside its branch) and goes on with
  `last_step_failed` true; no incident bundle is written. Cancellation, a
  stuck guard abort and an `on_missing_template: "fail_wf"` miss still end
  the whole top-level run, also from inside a `continue` block or a helper
  called by a `continue` step (`_run_abort`, reset per top-level run).
- **Rollback trap.** Validation runs on every load of
  `config/user_workflows.json`. Lowering `WORKFLOWS_MAX_IF_DEPTH` below the
  depth a saved workflow uses, or going back to code without this engine
  (e.g. `saturn-autoplay` before the merge) after saving `all`/`any`/`not`,
  `delve_on`, `wait_stable`, `max_times`, `on_error` or a nested `if`, makes
  the file fail validation: the bot then warns and falls back to the built-in
  workflows, and the WebUI refuses to save. Back up `user_workflows.json`
  before such a change (and before a rollback, restore the backup made
  before the new features were used).
- **Editor.** Condition kinds All/Any/Not edit their children as JSON (the
  combinator's `conditions` list or `condition` object); invalid JSON keeps
  the saved value and blocks Save with a toast. Switching the kind wraps the
  current condition (leaf -> All gives `all[leaf]`). The editor offers `if`
  up to the configured depth (read from `/api/config/settings`), drag and drop
  checks the depth of the dragged block, and every step shows Max Times / Run
  and On Error (blank values are not saved). Tests:
  `tests/test_dashboard_workflow_conditions.cjs`.

## Verified taps (branch `exp/verified-taps`, 2026-12-05, not deployed)

Experiment on top of `saturn-autoplay` 337562a; the live bot does not run it.
Behaviour and fields: [RELIABILITY.md](RELIABILITY.md) "Verified Taps".

- **Why.** Incident bundle
  `temp/incidents/20261205_010408563_auto_wf_contracts_delve_step3_click_template`
  (saturn): the main-menu tap was sent, the game dropped it (screen unchanged
  1.1 s later) and the Contracts tile step aborted on the mine. Commit 337562a
  fixed it with a hand-written branch (Contracts tile optional, then
  `if last_step_failed` -> main menu again -> tile).
- **Built-in workflows using `expect`** (helper `_menu_open` in
  `config/config_workflows.py`): the main-menu step expects
  `template_visible` of the tile the very next step taps (same template and
  ROI, threshold 0.9), timeout 2 s, one retry, `sleep_after` 0.4 (was 0.9;
  the poll waits at least 0.3 s plus one capture first):
  `craft_and_buy` (open the main menu -> Craft tile; back to the main menu ->
  Upgrades tile), `contracts_buy` (-> Contracts tile), `contracts_delve`
  (-> Contracts tile; replaces the hand-written branch, same behaviour: one
  more main-menu tap, then the tile step is required) and `prestige` (called
  by `auto_prestige`, -> Prestige tile). Safe because the next step is a
  required tap of that same tile: when the tile shows, nothing changes; when
  it does not, the run failed there before anyway.
- **Not given `expect`:** the inactive drone/rotation workflows and
  `level_up_early_game` (old editor-made steps, threshold 0.8, some with
  `use_prev_screenshot`), the "close a menu left open" steps (optional by
  design, nothing to expect), bomb panel selects (`verify_selected` already
  re-taps), and `tap_xy`/`tap_roi` repeats such as craft_and_buy's count=20
  Buy (no visible confirmation).
- **Pitfalls.** `"changed"` on the full screen is weak on the mine, which
  animates (ores, sparkles): give an `expect_roi` over what the tap opens.
  An expectation must look at fresh frames: `use_prev_screenshot` inside it
  is rejected by validation. A retry tap of a toggle button after a slow but
  taken tap would undo it (whether the main-menu button closes an open menu
  is not checked; inference). The 2 s timeout is more than twice the old
  fixed 0.9 s wait, so this needs a menu slower than ever seen; the run then
  fails at the tile step as it did before.
- **Tests:** `tests/test_verified_taps.py` (dropped tap then taken,
  retry count, failure -> incident, optional, on_error, template gone,
  `"changed"` with ROI and without frames, cancel, tap_xy count, validation,
  built-in steps and the Deep Delve behaviour), the incident replay
  `tests/test_incident_deep_delve_menu_retry.py` (re-blessed: same taps,
  main menu twice at (450,1508), same result `error` because the saved
  frames never show the Contracts tile; the run now fails at the main-menu
  step with "tap not taken" instead of at the tile step inside the old
  branch, and takes 6.2 s virtual instead of 4.5 s, two 2 s polls; the
  poll count is capped at timeout/0.3 s so replays with virtual time end on
  schedule) and the editor case in
  `tests/test_dashboard_workflow_conditions.cjs`. Editor: Expect is a text
  field taking `changed` or one JSON condition; invalid input blocks Save.
- **Unverified:** nothing ran in game; the poll interval and timeout are
  not measured against real menu animation times.

## Read-only waits: `core/poll.py` and the `settle` step field (2026-12-14)

Measurements, the table of replaced waits and the rule: see
[WORKFLOW_TIMING_AUDIT.md](WORKFLOW_TIMING_AUDIT.md). Behaviour: README
"Available step types", [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md) workflow steps.

- **The rule.** A replaced wait keeps its old fixed sleep as the timeout, never
taps and never fails the step. `poll_frames` caps the poll count at
`timeout_s / step_s` (floor) and stops before a sleep that would overrun the
timeout, so a slow capture costs the old sleep plus at most one capture. A
virtual clock (replay, tests) ends on schedule.
- **`settle` vs `expect`.** `expect` proves the tap was taken: it re-taps and
fails with an incident bundle. `settle` only waits: no re-tap, no failure, so
it is safe on optional taps and on steps whose effect cannot be verified.
Choose `expect` where a dropped tap must be recovered, `settle` where the next
step is required anyway (the workflow fails there as before).
- **Pitfalls.**
  - A settle condition is checked on fresh frames only, so `use_prev_screenshot`
    is rejected inside it. The step's own `use_prev_screenshot` (for the match)
    is fine.
  - Prefer a positive signal over "template absent": a transition frame can
    miss the old template too. Examples: the shared X appears (`_menu_page_open`)
    or disappears (`not`), the Auto face appears (`AF_AUTO`) when auto-fire is
    off.
  - But a positive signal that can be *absent* on a good frame is worse than the
    old condition: `close_floor_select` polled "the mine HUD is back" and sent a
    second close tap to an already closed panel whenever the HUD was not
    matched; it keeps "the Floor Select title is gone", the condition it had
    before the poll (review P3-b on PR #72). Same rule for reads: an unreadable
    frame must keep a poll waiting, not end it (`targets.check_page`, P3-c).
  - `poll_frames` runs to a deadline and shortens its last sleep, so the wait is
    never shorter than the old sleep as well as never longer (P3-a).
  - `_wait_template(..., want=True)` only proves the template appeared; where
    the old code accepted "the other template is gone" as success (`_auto_fire_off`,
    the auto-fire off confirm) the caller keeps that fallback for a slow draw.
  - `panel_current_floor` is not a "panel is drawn" signal when the current
    floor sits on the other world tab; use `panel_max_floor` for that.
  - In tests, a `screen()` built from a finite iterator now needs the last
    frame repeated (a poll reads more often); `tests/test_ui_nav.py` has a
    `frames(*imgs)` helper for it.
  - Poll only waits that a single template or colour decides. The `buy_rows` /
    `exp_gain` / `sell_surplus` / `_upgrades_to_top` settles were converted and
    reverted before merge: a scrolling row list has no "settled" template, the
    poll consumed frames their fixture tests pin one by one, and a wrong guess
    re-taps a purchase. Those stay fixed sleeps.
- **Tests:** `tests/test_poll.py`, `SettleTests` / `SettleValidationTests` /
  `BuiltInSettleTests` in `tests/test_workflow_engine.py`, the polling harnesses
  in `tests/test_ui_nav.py` and `tests/test_floor_auto.py`, and the Settle case
  in `tests/test_dashboard_workflow_conditions.cjs`.
- **Unverified:** nothing ran in game. Watch `[WF] settle: <condition> after Xs`
  and `not seen within Ts` in `bot.log`: a condition that is always wrong
  shows up as a timeout on every run, not as a silent pass.

## Morning report (branch `exp/morning-report`, 2026-12-05, not deployed)

Read-only summary of the last N hours from files the bot already writes:
`features/report.py` (`build_report(hours)` returns JSON, `render_markdown`
the text), `tools/report.py [--hours 12] [--json] [--base-dir PATH]`,
`GET /api/report?hours=N` and the dashboard card "Morning report" (loads when
opened). Sources: `bot.log` plus rotations (streamed; rotations that ended
before the window are skipped), `temp/metrics.csv` (floor, star_floor, level),
`metrics_latest.json` (bomb stock), `run_tracker.json`, `targets.json`,
`decisions.jsonl` (arbiter), `temp/incidents/`, `temp/grainbow/`.

Facts and limits worth knowing:
- The bot logs no prestige line. Runs are split where the `level` metric
  drops by more than 5 (the run_tracker rule), so a run that began before the
  window is clipped to the window. A prestige held by a target shows as one
  very long run.
- Time on star floors is the share of `star_floor` metric samples that are 1
  (each sample counts until the next one, at most 120 s).
- Grainbow outcomes are the text after `[GRAINBOW] floor N:` (for example
  `cleared by Plenty`); new outcome texts appear without a code change.
- Bombs fired by type are only derivable as auto-fire slot switches
  (`[FLOORS] auto-fire:`), Fire All taps and queued Grainbow fires; the log
  has no per-bomb counter.
- Arbiter kinds are the first words of each `differs` text (autofire, chain,
  drone, floor guard, star move, drone state).
- Unknown lines are ignored; missing files give empty sections. A whole 8 h
  read of the live 70k-line log takes about 0.5 s.
- Tests: `tests/test_report.py` with fixture excerpts in `tests/data/report/`
  (the log excerpt is `.txt` because git ignores `*.log` and `*.json`).

## Incident viewer (branch `exp/incident-viewer`, 2026-12-05, not deployed)

Dashboard card "Incident viewer" for the bundles `core/flight_recorder.py`
writes to `temp/incidents/`.

- API (`web/incidents_api.py`, blueprint under `/api/`, so the dashboard
  origin/LAN policy applies): `GET /api/incidents` (newest first: name, time,
  reason, auto flag, frame count, bytes), `/api/incidents/<name>` (manifest
  with sanitised frame list, state, inputs, log; each file capped at 8 MB and
  8000 rows), `/api/incidents/<name>/frames/<frame>` (PNG) and
  `/api/incidents/<name>/zip` (streamed, stored, capped at 256 MB -> 413).
- Confinement: bundle names must match `YYYYMMDD_HHMMSSmmm_<reason>`, frame
  names `NNNN_HHMMSSmmm_<slot>.png`; no symlink is followed (incidents root,
  bundle, `frames/`, frame, listing and zip members are lstat-checked) and the
  real path must stay inside the real incidents directory. `.part`
  (in-progress) bundles never match. The frame endpoint returns 403 and the
  zip omits `frames/` while `state.screenshot_visible` is off. Note the
  existing `/api/screenshot` does not check that flag server-side; the viewer
  does.
- UI (`dashboard-incidents.js`, pure logic in `incident-timeline.js`): bundle
  picker, slot filter, slider over the filtered frames, Play at real speed
  (a clock advanced by `requestAnimationFrame`, showing the newest frame at or
  before it). Inputs from `inputs.jsonl` are drawn on a canvas over the frame
  (swipe start, end point and line; each `path` point), red, fading over 1 s;
  the log pane highlights lines within +-1 s of the clock and scrolls to them.
  Coordinates are scaled from the manifest frame size (`w`,`h`) to the image.
- Tests: `tests/test_incidents_api.py` (listing, detail, traversal, symlinks,
  screenshot_visible, zip cap), `tests/test_dashboard_incidents.cjs` (timeline
  logic). Fixture `tests/data/incidents/`: 6 frames of a live bundle
  downscaled to 90x160 (manifest still says 900x1600), trimmed inputs/log;
  force-added because git ignores `*.json`/`*.jsonl`.
- Unverified: browser rendering and playback feel (no browser run on this
  branch); the log pane assumes lines carry `ts` (bundles written with the
  recorder off have none and are not highlighted).

## Stars and the frame loop (PR 1, 2026-12-22; trial branch `exp/star-stream`,
2026-12-05)

Rolling star/rainbow tracker, now `features/stars.py` on the single frame loop
`features/watch_loop.py` and frame store `core/frames.py`. PR 1 removed the old
`STAR_STREAM_MODE` (off/shadow/on), the shadow journal, `tools/shadow_compare.py`
and `features/star_catcher.py`; `STAR_CATCHER_SETTLE_S` is gone and the settle
constant is `stars.TAP_SETTLE_S`. One frame every `PERIOD_S` = 0.43 s (slot
`star_stream_scr`). Each frame's STAR colour mask and `rainbow_burst` run once;
every new frame checks the last three with the unchanged
`catcher.moving_targets` (static mask from the three frames). Detections are
grouped into tracks: tap on the first detection, retap a track still seen
`RETAP_S` = 0.9 s after its last tap, at most `MAX_TAPS` = 3.

- Frame loop (PR 1; watch list since PR 3): a daemon thread captures every
  0.43 s, computes gray and
  `floors.on_mine`, publishes an immutable `core.frames.Frame` (`img`, `gray`,
  `on_mine`, capture start `before`, arrival `ts`) and calls
  `watch_list.run(frame)`. The store keeps the latest frame, the newest three
  frames (`frames.recent(3)`) and the newest off-mine timestamp for
  `features/transmute_hold.py` (`wait_after`, `off_mine_since`). Off the mine
  the loop still captures and feeds the watch
  list; the `stars` check skips star taps, colour masks and audits. The
  loop runs always, also while paused, with Stars off and while the game is
  not running; only an emulator restart suppresses captures, retrying after
  `watch_loop.RETRY_S` (2 s). `stars.toggle()` gates only the `stars` check
  without stopping the frame loop or the other watchers. On a failed frame or
  while the game is not running, `stars.on_gap()` resets the stream and
  releases a rainbow hold. Rainbow hold asks the loop to capture
  faster through `watch_loop.hurry()`.

- Design evidence (saturn, `tests/data/stars`, 43 stars): frames 0.43 s apart
  are the tuned spacing. Two frames paired with a three-frame static mask
  found 43/43 with 0 false hits, but with one guard dropped they had more false
  hits than three frames (no speed limit: 6 vs 0; `target_area` 1500: 3 vs 0),
  so the third frame stays as redundancy. Pairs 0.86 s apart: 35/43 with 4
  false hits. Capture takes 0.163-0.188 s; `Stream.push` takes 41 ms median
  (53 ms max) on real frames.
- shadow trial (removed by PR 1, kept for reading the historical journal):
  ran beside the Stars worker and never tapped, writing `temp/shadow/stars.jsonl`
  and screenshot sets for `tools/shadow_compare.py`. The comparisons below
  came from that trial and cannot be reproduced from the current code.
- behaviour (live): taps through `stars._tap`; the settle rule is
  `TAP_SETTLE_S` 0.1 s against the triggering frame's capture start, so workflow
  input before that frame does not suppress a tap; taps interleave with workflow
  touches on the input gate and the triggering frame must show the mine;
  the watch list runs each due watcher on every frame according to its
  `every_s` (the old `STAR_CATCHER_INTERVAL_S` cadence is gone);
  `grainbow_fire` is confirmed by rainbow hold, not a watcher.
- Tests: `tests/test_stars.py` (the stream reproduces the burst detector on
  all 64 labelled sets; tracking, retaps, static decor, leaving the mine,
  rainbow transitions; tap audit, hold and rainbow hold steps),
  `tests/test_frames.py` and `tests/test_watch_loop.py`.
- First comparison (shadow, 2026-12-05 12:06-12:37, labelled from the
  screenshots): stars 10 stream tracks vs 9 burst detections, 8 matched, the
  stream a median 0.99 s earlier (0-1.44 s). Stream only 2, both valid stars the
  bursts never saw: 12:22:49 at the bottom edge above the bomb panel (one set,
  then out of the field), 12:25:47 on the left (1.3 s). Burst only 1, a valid
  star, only quicker: 12:28:47 at (447, 994), right after the floor turned
  rainbow (whole-field motion 67933 px). The burst's three frames fell after the
  floor change, and its tap took the star before the stream had three frames
  of the new floor. Rainbow: 35 stream periods, 33 with burst Grainbow hits
  (first hit a median 0.47 s after the stream's start), 2 of 0.4 s with none
  (real rainbow floors, gone before the burst's next check), no burst hit
  outside a stream period. False hits: none on either side so far.
- Second comparison (12:06-14:15, ~2 h, labelled from crops of every
  differing screenshot): stars 30 stream tracks vs 25 burst detections, 22
  matched, the stream a median 0.83 s earlier (-0.38 to 1.85 s). Stream only 8:
  all valid zodiac stars (most seen 0.4 s at the bottom edge above the bomb
  panel, where a 2 s burst rarely looks). Burst only 3: 12:28:47 and 12:45:53 are
  valid stars seen in a short mine window right after a screen change (rainbow
  floor change; a menu closed at 12:45:51 just before the bomb rotation). The
  stream needs three fresh on-mine frames (~0.9 s) after its buffer resets;
  the burst's three frames happened to land first. 14:07:04 is a burst FALSE
  HIT: the parachute of a Founders crate on a space floor (area 8648, moving
  down 118 px/s), not removed by skip_crate; its tap was skipped only because
  of other input. Rainbow: 172 stream periods, 163 with burst Grainbow hits,
  9 stream only (0.4-1.7 s; 4 checked, all real rainbow floors), 1 burst only:
  13:54:59, a ~2 s mine window between the event visit and contracts_delve,
  where the stream's rainbow start came 10 s later (13:55:09).
- Open from the trial: refill after a screen change, which costs the stream
  short mine windows between workflows. (The crate parachute false hit was
  fixed 2026-12-05: two crates were falling at once, and skip_crate only knew
  the best-scoring one. `founders.find_crates_by_color` now returns every
  crate; labelled negative set `crate2_140704`.)
- Rainbow hold (owner 2026-12-05, `features/action_hold.py`): the rainbow
  test runs only while a drone pause mode is set (`drone_pause._last_mode`).
  On the first rainbow frame of a run, with the green pause visible on that
  same frame (`drone_pause.classify`), the frame loop takes the action lock
  without waiting (only if it is free and "Pause after current" is off).
  Frames then follow back to back (~0.2 s; `watch_loop.hurry()`; they skip the
  star buffer, which keeps its 0.43 s spacing). Three rainbow frames in a row
  queue Grainbow (urgent, past the 5 s limit) and reserve the lock for
  `grainbow_fire`: the workflow runner takes it over instead of acquiring it,
  so nothing starts in between. Release at once on the first frame without
  rainbow, on leaving the mine, on pause, on errors and after
  `HOLD_CONFIRM_MAX_S` 1.5 s; a reserved lock expires after `HOLD_RESERVE_S`
  3 s. Rainbow hold no longer logs shadow journal events and the old burst
  Grainbow watcher is removed. Why: Grainbow runs that waited 1-3 s for the
  lock found the rainbow gone in 52 %, 4-9 s waits in 77 % (0 % when they
  started at once; ~830 runs on 2026-12-05).
- Side effect while running: ~2.3 captures per second (always on, also off the
  mine, while paused or with the Stars switch off). The flight recorder keeps at most
  `FLIGHT_RECORDER_MAX_FRAMES` = 120 frames / 24 MB, so its window shrinks to
  roughly half; each capture also logs one `[SCREENSHOT]` line.
- Unverified after PR 1: live behaviour; simulated tests only. The 0.43 s
  cadence under load, tap latency and the frame loop next to workflows have
  not been run live on this branch.

## Open Items

- Archaeology fragment gain: the game is **x1.066 above the engine** since
  2026-12-28, and it is **not** the Axolotl rank (measured 2026-12-29, **the
  cause is open; ask the owner**). `check` says `fragment gain fits AXOLOTL =
  10.8 (set 8)`, which reads like three skin ranks. Three reads say otherwise:

  | Read | Perception | game | engine | game / engine |
  | --- | --- | --- | --- | --- |
  | 2026-12-28 14:08 | 0 | 2.67 | 2.67 | 1.000 |
  | 2026-12-28 20:56 | 25 | 4.53 | 4.25 | 1.063-1.068 |
  | 2026-12-29 10:34 | 15 | 3.85 | 3.62 | 1.061-1.066 |

  (ranges from the two-decimal display). The engine's formula is
  `(1 + F5 + H21 + 0.04 x Per) x M`; the two later reads give the same factor
  at different Perception, so it is a multiplier, appeared between 14:08 and
  20:56, and lies in 1.063-1.066. An Axolotl rank is a 3% step on a base of
  1.27: rank 10 is x1.047 and rank 11 x1.071, both outside. So `AXOLOTL`
  stays 8. The candidates are the other factors of `frag_loot_gain_mult`
  (`public/core/player.py:514`): the externals W4, W5, W8 (Geoduck) and W15,
  and the idol influences of `dirt3` and `leg1`. It is flat, so it does not
  change which split wins; every fragment rate the optimizer prints is about
  6% low until it is found.
- Archaeology `ability_instacharge`: the game is a constant **3.0 points above
  the engine** (4.8 / 1.8 on 2026-12-28 14:08, 5.4 / 2.4 at 20:56, 6.6 / 3.6
  on 2026-12-29 10:34, while row 39 went 6 -> 8 -> 12). The row is read
  right: it also gives +4 max stamina a level and max stamina matches at every
  read. So 3.0% comes from a source the engine does not model, and has since
  before these reads. Not looked for. (`atk_speed` 2 vs 1 in the same list is
  the known hard-coded one.)
- Every run ends about one `auto_prestige` interval after its target level is
  already reached (measured 2026-12-27, **owner decision, not deployed**). The
  `[RUN]` line's `hindsight best` shortfall is systematic, not noise: 14 of 14
  runs that night realised 84-93% of it, mean ~88%, so each run continues
  ~1.2 min past the point where its target level was reached. Cause measured
  rather than guessed: `prestige_check` is a step inside the `auto_prestige`
  workflow (`config/config_workflows.py`, order 70), which has `every_s: 60`;
  realised gaps were median 70 s, mean 83 s, because `_next_due` is computed at
  completion so `every_s` is a gap between passes, not a cadence. The ~72 s
  shortfall is one interval. **Corrected 02:55, and the correction matters
  before anyone acts on this:** that attributed the whole shortfall to the
  check interval. It is not. Measured over 10 runs, the `prestige` workflow
  itself (37 steps: selling, transmuting, pets) takes a near-constant **45 s**
  (42-48 s, median 45) between `[WF:prestige] starting` and the next `[RUN]`,
  and no timer change touches it. On the 02:42 run the best level was reached
  at 02:49:43, the check fired DUE at 02:49:51 -- a lag of **8 s** -- and the
  remaining 46 s was prestige execution. So the ~72 s mean tail is roughly 45 s
  fixed execution plus ~27 s of check lag, and halving `every_s` to 30 would
  recover perhaps 15 s per run, about **3%**, not the 7% first claimed.
  The two stories both fit the aggregate -- a 70 s median check gap and a 72 s
  mean shortfall look like the same quantity -- and only the per-run
  decomposition separates them. The larger target is the 45 s itself, about
  8-9% of all elapsed time at 7 runs/hour, but it is doing real work and is not
  an overnight change.
  Not changed, deliberately: the owner moved three prestige knobs in two days
  (`at_level` 200 -> 190 -> 185, `min_run_s` 600 -> 300), so this is the
  weighting they are actively steering; the tail minutes are not pure waste
  because they still complete contracts, although r(minutes, contracts
  surplus/min) = -0.89 says they are the least contract-productive minutes;
  and prestige is the safety-critical path, where 7% does not justify
  pre-empting the owner. Checked and clear while measuring this: `min_run_s`
  is 300 and runs are 8.4-10.3 min, so the floor the owner asked to be told
  about is not binding.

- Exp bomb stock is in equilibrium, and adjacent runs will suggest otherwise
  (2026-12-27). `[RUN]`'s `gained` is derived (`end - start + fired`), not
  measured, so a run can report `fired ~316, gained ~0`. Two adjacent runs
  implied a 13/min drain and exhaustion in ~31 h; across all 14 runs of the
  night the slope is +0.24/min (r = +0.08) around a mean of 24,684 with range
  24,489-24,916 and stdev 116. That conclusion rests on the effect size, not on
  `r`: the hypothesised 13/min drain would have removed ~1,520 charges over the
  117 minutes measured, against an observed net of -131 and a total range of
  427, so the data excludes it by more than an order of magnitude. A near-zero
  `r` alone would not have been enough -- see the companion rule under
  "correlate before grouping". Read the series, never two runs: this is the
  two-point form of the grouping error recorded under "Reading run statistics:
  correlate before grouping".
- Two readers return confident wrong digits, and neither logs a failure
  (live saturn, 2026-12-27, for the owner). The level HUD read 197 against a
  tracked 186 at 02:32:32 and 187 against 186 at 01:36; the bomb panel read
  25,0xx as 23,0xx five times from 03:12 (exactly 2000 low: a 5 taken for a 3
  in the thousands digit). The bomb case has a clean trigger -- it began the
  same minute the stock first crossed 25,000, so that digit had never been a 5
  before -- which predicts it will recur while the stock sits in the 25,xxx
  range and stop if it falls back. Neither is contained by a retry or a
  confidence check, because both readers believe the value. Only the level one
  reaches a decision: `prestige_check` reads the same level. The bomb count is
  telemetry, since the Exp rules are keyed on floor and not on the count. Both
  are reported downstream now (`tools/run_review.py` prefers run_tracker's
  tracked peak and flags an Exp rise over 1000), but the readers themselves are
  unchanged. A guard belongs in the reader as a precondition, not as a tuned
  threshold, and the two-instance rule is already satisfied for each: the level
  twice in ten runs, and the bomb count five times in one window where the
  readings alternate between the true and the misread family.

  The Exp count's asset is identified, and three plausible explanations for it
  are false -- check these before re-deriving them. The count is read with font
  `cnt` (`read_int(img, (cx-38, cy+22, cx+42, cy+46), "cnt")`,
  `features/workflows.py:2398` and `:3534`, `features/floors.py:862`), so the
  set is `images/digits/cnt/`, which holds exactly ONE template per digit for
  white/green counts plus a second variant for 3, 4, 5 and 7 in the yellow
  (capped) set. (1) It is not `images/digits/panel/`: `panel` is not in
  `_FONTS`, and `_templates` keys a class by `p.stem.split("_")[0]`, so every
  `g_5_*.png` there collapses into one class `"g"` -- counting those files
  measures nothing. (2) `_classify`'s `abs(tw - w) > 2` size gate does not
  exclude the right class: in `panel/` every class is exactly 14x24, and in
  `cnt/` the 3 and 5 differ by 1 px. The correct class is evaluated and loses
  on score. (3) "That digit had never been a 5" is false: 1,023 readings with a
  leading 5 (5,xxx, from 2026-12-17) and 686 readings of 15,xxx on 2026-12-23
  all read correctly. What is new is a 5 preceded by a 2. Unfalsified, not
  established: segmentation is by ink columns and the classes differ in width
  (8 px for 0,1,5,8,9 and 9 px for 2,3,4,6,7), so a 5 after a 9 px `2` may be
  clipped where a 5 after an 8 px `1` is not. `read_text` returns None if any
  glyph scores below 0.8, so the wrong 3 scored >= 0.8 and a new 5 template
  must beat that score, not merely exist.

  The misread is its own capture trigger (the Archaeology analyser,
  2026-12-27): a frame whose count ROI reads 23,0xx is a frame whose pixels are
  25,0xx, so saving on that condition is deterministic. Two caveats found while
  checking it: the ROI returns a plausible number on non-panel screens too
  (12996 on `floor_scr.png`, 13248 on `game_scr.png`), so a capture must gate
  on the panel being open (`floors.BOMB_OPENED` in `floors.BOMB_TOGGLE_ROI` at
  0.85) exactly as the bot does; and the `temp/autofire_unconfirmed_*.png`
  debug frames are written only on an unconfirmed toggle, far too rarely to
  serve as a source. There is no hurry: the stock oscillates 24.5k-25.0k every
  run and trends up over days, so the window now reopens once per run rather
  than closing.

- Archaeology rows at stages 28 and 30 have no entry (live saturn,
  2026-12-25): the account reached highest stage 32, and two upgrade rows
  appeared that `features/archaeology.ROWS` does not know — "Super Crit
  Chance +0.35%, Ultra Crit Chance +1%" and "Exp Mod Gain +0.10x, Exp Mod
  Chance +0.10%", both cap 20, both at level 0. Every read since 21:21 is
  therefore `complete: False`, and because the reader will not assume a row
  is maxed while unidentified rows share the screen, 13 known rows come back
  "not seen" as well. A plan also cannot name the new rows, so the bot
  cannot buy them. Their engine row numbers come from the wiki table that
  `tools/arch_optimizer.LATE_ROWS` was built from (the gaps at 32 and 34
  show the numbering is not contiguous), so they were **not guessed**. Next
  step: read the stage 28/30/32 rows off `shminer.miraheze.org`
  (`Archaeology`, `Archaeology/Costs`) and add them with their caps and
  currency tiers.

- Archaeology depth: stamina or damage? (live saturn, 2026-12-25) Highest
  stage went 27 -> 31 after max stamina rose 271 -> 409 from gem row 3, and
  31 -> 32 after 14 upgrade levels took damage 274 -> 292 and armor pen 41
  -> 53. Both moved, so neither is ruled out, and the marginal value of
  Agility (+5 stamina, +1% crit) and Strength (+1 flat, +1% damage, +3% crit
  damage) works out within ~15% of each other at the current numbers — too
  close to justify a respec. The wiki's "Agility setup" (Strength only to
  the Dirt one-shot threshold, the rest in Agility) claims +2 to +4 stages,
  but the threshold at stage 32 is unknown and dropping below it is a cliff,
  not a gradient. Measuring it needs the stage a dig *reaches*, which the
  reader does not capture — it reads `Highest Stage`, a record that
  ratchets and so cannot fall when a build gets worse.

- Sign rotation false hits after Founders crate claims (live saturn, 2026-12-23):
  six `[FLOORS] the sign on floor F changed` hits occurred within 4 s of
  `[FOUNDERS] tap sent` or `claimed` in the rotated live logs: 01:56:42 floor
  59, 02:49:42 floor 42, 04:38:23 floor 58, 06:25:02 floor 41, 06:25:24 floor
  47 and 07:19:09 floor 41. In every case the star-panel reads before and after
  show the same sign (e.g. floor 41 virgo at 06:21:20, 06:25:04 and 06:25:56;
  floor 47 cancer maxed at 06:21:20 and 06:25:56). The saved 04:38:20 and
  04:38:25 screenshots both show floor 58 Virgo in the HUD glyph crop (x48-82,
  y526-552), while the 04:38:23 hit fell during the 3x Experience buff/crate
  reward animation. The detector is unchanged; a future fix should ignore HUD
  sign frames during Founders claim/reward effects or require the sign to stay
  different after the animation.
- Sell page row templates (2026-12-18): `images/workflows/menu/this_prestige/sell/`
  has `row_<ore>_tpl.png` only for Lapis through Frostbite. Icebloom, Pinguinus
  and Macawrock..Pinnaclite need templates cut from a live Sell page frame
  before the surplus sale (either `SELL_MODE`) can unlock them; until then the
  step logs them as "not found".
- Audit fixes B1-B5, B7, B8 (branch `fix/audit-bugs`, 2026-12-13, PR pending):
  unit + named regression tests only, nothing observed live. On a fresh
  process, B7 means the saved target hold is published by
  `floor_auto.restore_target_once`, which the star step calls before its
  `beliefs.snapshot()`, not by the `_blocked()` predicate the arbiter journal
  calls. `floor_auto.check_once` keeps the same call as a fallback, but during
  `BOOT_CLAIM_WAIT_S` it answers "blocked" before reaching it (unless
  `state.star_floor_active` is set), and a restore that another activity's
  claim blocks stays pending rather than being consumed. A journal entry taken
  between start and that restore can read the floor as free: after the next
  restart, check the `[DECIDE]`/journal rows from the first star step's
  restore on, not the first `check_once` rows. B1 changes one live behaviour:
  on an unknown floor the Exp bomb below the limit is no longer forced
  switched (guard 1 keeps whatever the slot shows).

- Gem policy (phase 5, owner decisions). Written once here instead of in the
  buy table (proposal 7.7):
  - **Automated:** the Lootbug worker's "Buy Checked" gem speed-up (with
    the owner's popup ticks) and the bank "All" tap; a statue gild target's
    Buy is tapped only after every non-bar cost is met, and its gem cost is
    read for the cost check (the gems are spent by the game's Buy, not by a
    bot purchase of gems); gem balances are only read for metrics and cost
    checks.
  - **Never automated:** Relic Reroll (200 gems), Gem Bars (Refinery),
    Store/value packs, paid Lootbug offers beyond Buy Checked, and anything
    in a Play billing sheet. A billing window is a foreign window: the bot
    treats it as "game not running" and does not tap it.
  - **Lootbug bank:** not blocked by an armed gem-cost target (owner
    decision e, 2026-12-12, overriding the 2026-12-03 rule). The policy is
    decided; `features/lootbug.py` still skips the bank while such a target
    is armed, a known mismatch outside the buy table's scope.

- Drone suit settled grid read (phase 4d branch, 2026-12-13): the grid is
  re-read every 0.3 s for up to 1.5 s while it does not read consistently
  (live `1364c36`, re-applied on `arch/p4d-suit-protocol`), and an unsettled
  frame is kept under `temp/suits_fail/` (last 8). Not seen live on that
  branch: the interim switcher on live is the one that has run it. When 4d is
  deployed, check that a swap's journal line reports the pair after one visit
  and that `[SUITS] no tap on ...: Suits grid not read` no longer appears right
  after a tap; collect `temp/suits_fail/` frames if it does. Merging branches
  of this stack: merge `fork/saturn-autoplay` directly, not
  `arch/p4c-chain-drones` into 4d while 4c carries a merge commit of its own
  (nested "Temporary merge branch" conflict markers), and re-apply live-only
  code by hand after a `-X ours` merge.
- Strategy store deploy (phase 2, coordinator): back up
  `config/user_settings.json` and `temp/workflow_auto.json` on saturn,
  restart, then read `[STRATEGY] migration: ...` and
  `[STRATEGY] deep: prestige never` before anything else; check
  `temp/workflow_auto.json` still carries the six policy switches (the
  rollback mirror) and that the dashboard's Strategy card shows `Deep run`
  with the overrides the migration logged. Not yet seen live: the real
  migration of the owner's file. Open design points: the `challenge` preset
  is not built (design: reconstructed as "extends any" with upgrades off;
  needs a per-field override mechanism for a preset that extends the
  active one); triggered runs with a policy switch off (`floor_manager`
  from the buff watchers, `grainbow_fire` during a manual drone pause) keep
  today's behaviour until the owner answers the question in the phase 2 PR.
- 3x Experience buff and prestige holds (2026-12-11, not yet seen live):
  check `[BUFFZONE] 3x Experience buff started/ended` lines against the
  screen (the template was cut from one frame; a buff column dimmed by a menu
  is untested), `[FLOORS] auto-fire: Exp Bomb (..., 3x Experience buff)`
  within seconds of the start, and `[PRESTIGE] prestige held ...` /
  `hold over` / `cap reached` around prestiges. The XP-bar rule assumes the
  HUD's cumulative XP (level start = need / 1.2, DEVELOPMENT_NOTES XP per
  level); if the held fractions look wrong, compare `xp` / `xp_needed` in
  temp/metrics.csv with the bar on a screenshot.
- Gold economy live since 2026-12-09 evening (AUTOPLAY "Gold economy"):
  check the first runs at PRESTIGE_TARGET_LEVEL 162: `[ECON]` lines (Exp
  Gain read and bought to 24 soon after floor 49), `[SELL]` lines (rows
  unlocked, Sell All done, gold gained), no Exp Bomb before Exp Gain 24,
  the Transmuter on after the prestige, run time to 162 (projection: ~60
  min with Exp saved). Then re-fit the target with the gold/XP logs.
- Gold strategy and a new prestige target (owner 2026-12-09, auto prestige
  off meanwhile): Exp Gain (x(1 + 0.15 L), floors 49-50, gold-limited) makes
  the deep floors several times faster, so the efficient prestige level is
  well above 149. Next: collect `gold` per minute and `gold_from_sell` (live
  since the gold-logging commit), then extend `tools/prestige_target.py`
  with the Exp Gain multiplier (level from gold supply and the cost
  formula) and with saving Exp Bomb charges for after the Exp Gain buys.
  Selling plan agreed in principle (owner: "really minimal"): before each
  Craft All, sell the ores whose upgrade rows are at their target, so
  Craft All only crafts World 1 ore (contracts) and the rows still below
  target; capped rows count as done once a pass has crafted their ore.
  Buy All's spending order (Bomb Damage above Exp Gain) is unknown.
- Deep dive past floor 48 (owner 2026-12-08: later, once the upgrades are
  bought). The "49 is 17-57x slower" figure of 2026-12-07 was wrong (XP/min
  across level-ups was overstated ~15x, see CHANGELOG 2026-12-08). Corrected,
  same level and same bomb: 49 ~6e11 XP/min (Veinmorpher, n=10) vs 47 ~5e11,
  43 ~2e11; the owner saw mostly instant clears on 49 (13:07). 54 ~2e11 and
  55 ~1e11 are slower. For the dive: Chain on from the super-crit floors
  (more crit chances), Exp kept in the slot, measure 49-53 with
  tools/xp_rates.py.
- Floor survey 2026-12-08 13:20-13:35 (bot paused, Exp on auto-fire, floor
  Auto climbing): 49 7.4-8.4e12 XP/min with Exp (vs ~1e12 with the
  Veinmorpher just before: Exp ~8x), 50-53 8.4-10e12, 54 1.0-1.3e13 (x1.5 of
  49 = its XP per ore, so still insta-clear). Owner: no visible slowdown
  until 55 (Valley, "Ultra crit+ only"), which needs a couple of ticks per
  clear. Hold floor 54 for prestige runs.

- Event collection (2026-12-04, `features/event_collect.py`). Tap, hold
  and drag facts are measured (see "Event ores" above). Path mode is built
  as a hybrid (step option `mode: "path"`, off by default): paths over plain
  Baubles only, other ores held. Its first version lost live (18:30: 21.7 s
  on a field of 14/19 heavy ores, see CHANGELOG); the field drifts toward
  golden/heavy ores, so the gain depends on how many plain Baubles are left.
  The hybrid passed its live test (19:20: 0.72 s per slot against ~0.78 in
  hold mode, 6 of 15 plain Baubles) and is the shipped default in
  `config/config_workflows.py` (the live checkout has no
  `config/user_workflows.json`; do not create one). Safety rules are in
  the module docstring and CHANGELOG: keep the HUD-row slots out of paths and
  the segments short. Still open: (1) multi-touch via `sendevent` (shell is in the
  `input` group, 11 MT slots); (2) the field cap and spawn rate: read
  "N slot(s) occupied on arrival" against "Ns since the last visit" in the
  `[EVENT] collected` lines (21 of 22 after ~7 min unvisited; 3 -> 15 in
  82 s on 19:18, ~8/min; live visits arrive at 19-21 of 22 after 150-180 s,
  so gaps above ~170 s probably overflow: proposed interval 120 s);
  (3) snowflakes: the looks are now known (see "Event snowflakes" above);
  still open: the golden and rainbow flakes of the corrupted stage were
  not seen yet, and no tap of any kind has been confirmed by a "+N
  Snowflakes" text in a frame after it; read the `[EVENT] tapped N <kind>
  snowflake(s)` lines and `temp/catch_debug/eventrainbow_*`.
  Count 2026-12-05 20:28 to 2026-12-06 12:55 (bot.log .3 to current, 433
  visits): 803 purple taps, 63 gold, 0 blue, 0 rainbow; at most 3 flakes
  in one window (4 times). The only `eventrainbow_*` set (2026-12-05
  09:18:48) was the player's HP bar, before the near-player filter. No real
  rainbow snowflake has been seen. 32 "no known snowflake colour" lines,
  mostly red/gold or green/blue blobs (frames in `eventflake_*`).
  Owner 2026-12-06: the field cap is 20 (player menu dropdown), so 19 on
  arrival is a near-full field; a 19-ore visit took 20.5 s.
  (4) corrupted stage (2026-12-05): hold counts and durations needed per
  ore at base damage are not measured; read the `[EVENT] pass N` and
  `collected: ... N cleared, M still occupied (K after 6 holds)` lines.
- Target queue status (2026-12-04 03:10). Bought: Transmuter Bomb Multi, Gild 2
  (Obsidian), Unlock Deepsea Zone Veins (00:40), Deepsea Vein Spawn Rate 2x
  (02:31). Waiting on veins:
  - Gild Statue 3: Virtual veins 4586/8960 (~80/h, ~2 days); gems 2015/1400
    met; VR-Demonite 0/595m, farmed on floor 23 once the veins are met.
  - Unlock Beach Zone Veins: Deepsea veins 261/11275; bars Sandcasium +
    Clamite INFERRED (check the crop when it farms; floor 50).
  Waiting targets no longer hold prestige or block each other. Next rows
  after Beach: unknown until bought. Workshop World 2 rows are allowed now
  that the Deepsea veins are unlocked (owner order); none are set up yet.
- Super stars (owner 2026-12-03: the most important star, never detected).
  The look is unknown (see the wiki table). `catcher.SUPER` logs candidates
  as `[CATCH] super-star candidate(s) at ..., hue [...]` and saves
  `temp/catch_debug/super_*` (at most every 2 min). It does not tap. Next:
  inspect the saved sets. Once a real one shows up, narrow SUPER to its hue
  and size and pass it to the star worker's taps.
- Grainbow (owner 2026-12-03, overnight task): a Golden Rainbow floor gives
  ×250 ore. It needs a Rainbow Floor Chance Divine Relic (Obelisk 19+) and a
  maxed Transmuter. Whether this account has the relic is unchecked. Plan:
  detect Golden/Rainbow floors from the floor-change banner or the floor
  look (`features/detect_floor.py` already reads the banner and matches
  looks; a Golden/Rainbow banner or tint needs its own template), then fire Transmuter + Plenty there (the "rainbow floor bombs"
  idea). Open question: on a hard floor (many hits per rock), the floor may
  stay paused for long, or Plenty/Transmuter alone may not clear it.
- Floor tracking (`features/detect_floor.py`, live since 2026-12-03 23:15).
  First live climb (2026-12-04 00:54-01:12, floors 1 -> 42, 41 changes):
  34 from banners (all Space floors included), 3 from panel reads (12, 37,
  41), 2 by exact one-floor looks (11, 33), 2 skipped between frames (14,
  24; the next change corrected it), no worker errors; the floor was
  restored across four bot restarts. Still open: whether
  `floors.current_floor()` / the Exp Bomb rule / targets should read it
  (owner's call). Floors 45-72 were shipped on 2026-12-15 (see below).
- Floor tracking accuracy (2026-12-04 evening): every Floor Select read is
  logged as `floor_check` in `temp/metrics.csv`; run
  `python tools/audit_floor_tracking.py --since "2026-12-05"` for the rate
  and the misses (frames of wrong exact floors in `temp/floor_audit/`).
  Decide on making the Exp Bomb rule / star parking / targets read the
  tracker once a day of checks is in. New floors (no shipped profile) are
  collected in `temp/floor_new/`; ship them, with the samples learned live,
  using `tools/build_floor_profiles.py ~/scratch/floor_samples
  temp/floor_new --crops temp/floor_samples --banners` (check with
  `--check` first; banner-labelled samples can be off by one if a banner was
  missed). Shipped 2026-12-15: profiles for floors 1-72 (644 samples: the
  sweep, `floor_new` 45-72, 6 learned per floor), banners for 1-72 except
  55-60 (no banner of those floors was ever collected, probably because a
  menu was open while the miner passed them; the menu banner read fixes
  that from now on). Leave-one-out `--check`: 452 confident pair decisions,
  25 wrong (5.5 %; 15 of 167 = 9 % without the learned samples), most of the
  misses between neighbouring pairs on floors 66-72.
  Unexplained miss: tracker 39, panel 36 at 2026-12-04 11:10 (Atomic vs
  Cloud; the log rotated before it was traced). Outcomes: `behind` = the
  exact value was right a few seconds earlier (after a contract jump the
  miner descends about a floor a second and the open panel hides the
  banners); only `wrong` is a tracking error. Restored floors stay
  approximate until a banner, panel read, floor tap or contract read; the
  `floor_confirm` step (third step of `floor_manager`, 60 s) forces a
  panel read when the floor has been unknown for a minute, except on a
  possibly drone-paused rainbow floor. A resume forces the read at once;
  five consecutive failed post-resume reads log one `[FLOOR] WARNING` and
  publish `floor_recheck_warning` for the floor tile tooltip. The flag is
  not timed out: a successful read clears the count and the warning.
- Contract floor button (Contracts page, about (163, 363)): an up arrow and
  the target floor in white digits on red (digits x 178-201, y 352-369),
  the banner's glyphs; the bot reads it at the tap. The Contracts page
  was believed to hide the floor-change banner of that jump; other menus
  draw it top-left (2026-12-15, above), so the Contracts page probably does
  too (not captured).
- Golden / Rainbow floor banners (2026-12-04): none seen yet (about 70
  banners, all normal), and the wiki does not describe one. Every banner is
  now compared with the sweep's banner of the same floor on its opaque parts
  (the "Floor NN" box and the ore-split row; normal <= 2.5) and kept as a
  crop in `temp/floor_banners/` (300 newest); a diff above 8 is logged as
  `[FLOOR] unusual banner on floor N`, saved as a full frame
  (`*_UNUSUAL.png`, never pruned) and published as
  `state.floor_banner_unusual`. When one shows up: label it, then decide
  whether `state.floor_special` can be derived from it. The zone title is
  see-through (the sky behind it differs between frames), so it is not
  compared. False flags seen so far (none was a special floor): a black
  bomb-rotation notification strip across the split row (now ignored: only
  the box is compared then) and the drone's rainbow shower over a banner
  (such frames are no longer read: not opaque).
- Stars worker (merged into saturn-autoplay as d282c19 and deployed
  2026-12-03 20:29; startup line `Star catcher armed (enabled=True)` seen).
  First 12 min (20:29-20:41, three bot restarts in between, miner parked on
  floor 17 for a target, few stars): 1 tap, 0 skipped, 0 failed, no errors,
  no menu changed. 10 near-miss saves, mostly the Magma lava glow beside a
  Demonite rock at (162,266) and moving ore rocks: correctly not tapped,
  only debug frames (one per minute at most). Bomb rotation measured 14 s
  with the worker running (one-pass rotation, 20:35). Still open: skip rate
  during busy workflows (needs a star-rich stretch), screencap load. Watch `[CATCH] stars: N tap(s), M skipped (other input)` lines and the
  Stars tile tooltip. If most catches are skipped during the bomb rotation,
  lower `stars.TAP_SETTLE_S`; if a tap ever changes a menu, raise it or
  extend `catcher.STAR_EXCLUDE`. Check screencap load (the frame loop every
  0.43 s on the mine) against workflow timings in `bot.log`.
- Watchers and triggered workflows ([WATCHERS_PROPOSAL.md](WATCHERS_PROPOSAL.md)):
  stages 1 (trigger queue, `trigger_workflow`) and 2 (Watchers dashboard
  section) built 2026-12-03 on branch `watchers-impl`, tested offline only.
  Live checks still open: for one day every `queued by a feature` line is
  followed by a `trigger ... ran after` or a logged expiry; `[WATCH]` hits
  match what the log shows the three workflows did. The proposal was replaced
  on 2026-12-22 by the design for one frame loop, one watch list and workflows
  with triggers; its Build plan section lists the open work.
  Pitfall: `tests/test_lootbug.py` and `tests/test_founders.py` fail with a
  numpy re-import error when run alone with `-p`; run them through the full
  `discover` (passes).
  - PR 2 (2026-12-22, branch `frame-loop/2-triggers`): workflow `triggers`
    replace `interval_s`, `interval_variance_pct` and worker-trigger fields.
    Saved old definitions translate at load (`inactive`/old `manual_only` drop
    the timer, active ones keep it; shipped watcher triggers are restored and
    overwrite `enabled_default` when watchers are added; `inactive` itself was
    removed 2026-12-23, use no triggers). Watcher
    names are validated when loading, reloading and saving through
    `/api/config/workflows/full`. `_scheduler_tick` clears `_cancel_evt` at
    the tick boundary; Auto off cancels the running top-level slug, and a
    queued timer or watcher run is re-checked after `_run_top` is set and
    dropped while Auto is off. Queue entries carry an explicit `origin`
    (`watcher`/`feature`/`manual`): a dashboard click or feature `queue_run`
    merged into a watcher entry turns it explicit and still runs. Empty
    `triggers` means no timer; `manual_only` was removed from validation,
    definitions, engine, state, dashboard and editor. `take_lock()` was added
    for steps that persist state before their first tap (no current caller;
    later workers use it). Saved `startup_defaults.workflows_enabled: false`
    still starts paused and holds auto-resume until any resume command
    (`automation_resume` or a pause toggle to running, cleared before the
    unchanged-state return); `/api/state` reports no countdown during the
    hold. The dashboard master switch and all its command handling are gone.
    `freebie_gauge` keeps `freebies.request_visit` until PR 5; its old watcher
    cooldown moved into `request_visit` (`FREEBIES_CHECK_INTERVAL_S_FIRST`).
    Normal triggered runs are listed in `workflows_waiting` only after an
    attempt returned busy (removed on run/expiry/drop). A watcher cooldown
    stamps only when `queue_run` returned True. Pitfall found while migrating
    tests: `test_econ` left `floors._last_vein` set, which made a later
    autoplay test pick veinmorph; autoplay's cleanup now clears it. When
    testing watcher triggers, stub `workflows._wf_auto_enabled`,
    `workflows._automation_paused` and `state.workflows`; a paused hit must
    not set the cooldown and an Auto-off hit must not queue, while a direct
    `queue_run` still does.
    Open at deploy: existing saved `config/user_workflows.json` files translate
    only after the new code loads them; back them up before deploying and keep
    `temp/workflow_auto.json` choices in mind (they still win over defaults).
  - PR 3 (2026-12-22, branch `frame-loop/3-watch-list`, based on merged #137):
    `features/watch_list.py` is the ordered table of 17 watchers and
    `features/watchers.py` is the new host (`check(frame)`, `every_s`,
    `needs_mine`, `says`, `on_gap`; `run` reports hits to
    `workflows.on_watcher_hit`, logs/counts errors and slow checks). The old
    host API and all `register_watcher(s)` hooks are gone. `stars.check` and
    `stars.on_gap()` replace `stars.on_frame`; off-mine frames still update
    stream/status but never tap, mask or audit; `catcher.clear_last()` forgets
    only a stale set, not the rainbow time (the `rainbow` watcher owns it from
    `frames.recent(3)`). `floors.sign_rotation_check` is the
    `sign_rotation` watcher and `floor_manager` has its trigger (urgent, 60 s,
    default cooldown 15 s). Retired `STAR_CATCHER_INTERVAL_S` and
    `FREEBIES_GAUGE_EVERY_S`; `freebie_gauge` runs every 10 s and until PR 5
    calls `freebies.request_visit` directly. See WATCHERS_PROPOSAL.md "Notes for
    PR 3" for the ordering comparison and test list. `_freebie_gauge` is the
    only temporary direct action left in the table.
  - PR 5 (2026-12-22, branch `frame-loop/5-workers`, based on `frame-loop/3-watch-list`):
    one commit each for Founders, Lootbug, Freebies and Notices. The workers'
    modules now expose `check(frame)` for the watch list and bounded actions
    (`claim`, `buy`, `_guard`/`claim`, `dismiss`) for workflow steps. Shipped
    workflows `founders` (order 2, `founders_crate`), `lootbug` (order 1,
    `lootbug_visible`), `freebies` (order 3, `freebie_gauge` cooldown 300 s plus
    fixed `every_s: 10800`) and `notices` (order 4, `notice_visible` every 30 s)
    are disabled by default. The action steps are `buy_lootbug`, `claim_founders`,
    `claim_freebies` and `dismiss_notices`. The steps capture fresh `wf_scr`
    frames and the engine keeps the action lock; Notices calls
    `workflows.take_lock()` before persisting its first archive attempt, and
    re-queues one follow-up run when notices remain after its bounded taps.
    Founders queues the urgent bomb rotation after each claim; Lootbug and
    Founders no longer know each other's schedule.
    `WORKER_AUTO_SEEDS` seeds missing workflow Auto entries from the old
    `startup_defaults` switches (`FOUNDERS_ENABLED`, `NOTICES_ENABLED`) before
    those keys are retired. Retired: Founders startup switch, intervals,
    busy-retry, template/threshold, reuse-age and busy log level; Lootbug
    interval/variance, busy retry, lock wait, reuse-age, slots, Founders trigger
    and lookahead; Freebies all check/visit interval keys; Notices startup
    switch, interval/variance and retry. Timer-derived worker state, tiles,
    switches, dashboard countdowns and settings API fields were removed. The
    persistent Notices inbox and its More badge remain; Freebie-Gems statistics
    follow the `freebies` workflow Auto switch (`workflows.sync_freebies_statistics`).
    Pitfall: removing the `freebies_toggle` command branch left a leading
    `elif` in `bot_app._dispatch`; `py_compile` caught it and it is now `if`.
    Converted-workflow tests were adapted from worker
    activation/countdown assertions to watcher hits, workflow queueing, bounded
    steps, fresh-frame verification, cancellation and retired-key migration.
    Verified (simulated, targeted): Notices/settings migration/watch list/
    config safety (74), Founders/Lootbug/Freebies/Notices/action results/
    screenshot consumers (89), workflow engine/triggers/watchers/
    workflow safety/auto resume/config safety/settings patch/settings migration/
    dashboard Python suites, and affected JavaScript suites (editors,
    connection, workflow conditions, notices, status). No real-game or PR 4
    facts change was run here; the branch starts on PR 3 and must be reconciled
    with PR 4 when that merges. No local config files were changed.
- Manual dashboard clicks (2026-12-21) are entries in `_triggers` with
  `manual=True` and `source="dashboard"`; `_manual_queue` no longer exists.
  They keep `manual=True, triggered=False` on `_run_workflow` (lock at the
  start), expire after `MANUAL_EXPIRES_S` (600 s), retry on `busy`/`no_game`/
  `paused` and are listed in `workflows_waiting` while queued. `workflows.py`
  header and PROJECT_CONTEXT "Trigger queue" have the details. Review fixes:
  a click merged onto a queued trigger is marked manual with its own 600 s
  clock (`_mark_manual`); pause toggles call `workflows.note_pause_change`
  from `bot_app` so the expiry clock stops before the next tick; a reserved
  entry is `_queue_executing` only while inside `_run_workflow`; drained
  entries re-check expiry before starting.

- Targeted upgrade (built 2026-12-03 19:15, `target_upgrade`, first target
  Transmuter Bomb Multi): watch for `[TARGET] ... armed`, `farming floor 40`,
  `[FLOORS] auto-fire: Transmuter Bomb (farming floor 40 ...)`, `prestige_check:
  held`, and the 20 pickaxe taps in Craft + Buy (unverified: the pickaxe row
  sits at (752,400) at the top of the list in World 1 late game; the frame used
  was level 33). Confirmed 19:42-19:53: met Workshop costs turn white; the
  first target (millions of Atomic bars) took 18 min of farming. Next target:
  owner's call (World 2 Workshop rows wait for the Deepsea veins; Construct
  Research Deepsea veins needs Lapis + Quartz 85.2m each on floor 44, which
  the owner would defer until the hard-floor farm strategy is refined). Ores and bars reset on prestige, so the bars are
  gathered in one held run. Watch that `contract.prestige_point_gain` still
  reaches 5/5 without Plenty/Transmuter in normal runs.
- Exp tiers (2026-12-03 16:00, replaces the level threshold): watch
  `[FLOORS] auto-fire: Exp Bomb (floor F, Exp charges N)` and the per-minute
  `bombs.exp` rows. If the stock keeps hitting 900, lower the 300 tier's
  count or floor; if it sits near 0 at the end of the climb, raise the
  floors. Owner: XP per minute is about the prestige rate, the floor sets
  the XP per charge. Owner idea (not built): floor progress is deterministic, so the
  bombs needed to clear World 1 could be computed.
- Auto-fire policy (2026-12-03 12:50, superseded by the level rule): watch for `[FLOORS] auto-fire:
  Bomb of Plenty|Transmuter Bomb (charges ...)` after a prestige and
  `auto-fire: Exp Bomb (run reached floor N)` around floor 38; `[XP]` lines
  every 5 min and `xp` rows in `temp/metrics.csv` (exp per level, cost of
  star chasing: compare xp gained per minute with `star_floor` 0 and 1).
- Star floor `after_world1` mode and early prestige (2026-12-03 12:00):
  watch for `[FLOORS] World 1 cleared (N min after the prestige)` (the
  owner asked how long 1 -> floor 42 takes after a prestige; also in
  `temp/metrics.csv` as `world1_clear_min`), the move to floor 22 with Exp
  Bomb auto-fire ON, `prestige_check: ... final stretch, ...` lines, and the
  `hindsight best` share in `[RUN]` lines (tune `final_ratio` toward 90-95%).
  Owner says Auto-catch is now nearly permanent; it still ended once at
  11:49.

- Saturn / World 2 core loop (2026-12-02, [AUTOPLAY.md](AUTOPLAY.md)):
  - Contracts (2026-12-03): confirm that later `contracts_buy` runs unlock
    up to and buy Prestige Point Gain, then the World 2 rows, as points
    accrue; compare best level and base PP/h per run (`[RUN]` lines) with
    the 127-129 before contracts. A row label hidden by the floating
    Complete button would end the step with "end of list"; watch for it.
  - Lootbug "Buy Checked" (stock template, 0.916 at (409,634)) is tapped on
    every lootbug; the popup on this layout was never captured, so whether
    checked bonuses cost gems is unknown. Capture one before trusting it.
  - Exp Bomb auto-fire: watch for `[FLOORS] Exp Bomb auto-fire ON` once
    the run reaches floor 44, and `OFF` after the next prestige.
  - Star floor: no automatic move seen yet (needs an Auto-catch buff, e.g.
    from a Founders crate); check that the floor guard leaves Auto off
    meanwhile and turns it on after the buff.
  - Bomb counts: Cherry's free-charge overlay number and the capped Plenty, Mega,
    Transmute slots are not read (pending stacks are seen as green counts,
    `floors.cherry_pending`, 2026-12-19); digit templates come from six frames, so
    an unreadable count is skipped, never guessed.
  - Founders (2026-12-03): no automatic claim seen yet; expect `[FOUNDERS]
    founders lootbox detected (score=1.000)`. How often balloons come is
    unknown (one sat uncollected for at least 20 minutes on 2026-12-03).
  - Notices (2026-12-03): on, but no notice has appeared since; its
    templates come from another setup.
  - Bomb rotation: `bomb_fire_mode_all` (2026-12-05) ran as a no-op in the
    first post-deploy rotation (01:16:39; the mode was already Fire All) and
    the rotation completed; the live click that switches slow/rapid back has
    not been seen yet, and a mode icon that matches none of the three still
    leaves `fire_all_bomb_tpl` missing and aborts with the panel open.
  - Tune `prestige_check.ratio` with the `[RUN] ... base PP/h` lines (0.08
    is the theoretical optimum; post-prestige overhead is about 30 s).
  - Obelisk fights are not automated: obelisk 29 has 18.5t armor, pickaxe
    damage was about 2m at level 58. Read the Fight tab's pickaxe damage at
    the end of a run to see whether any run gets close.
  - Freebies on this account: one Claim tap took all banked packs (7 banked)
    while statistics count 5 gems per tap, so gem statistics undercount.
  - The event grid and templates are Christmas-specific; recheck them when
    the next event starts (February, wiki: every other month).
  - Popups not handled: launch Agreement dialog and Offline Gains dialog
    after a game restart (see AUTOPLAY.md).

- Emulator restart (2026-11-29, off): no live restart yet (user decides when).
  To check on the first one: `[EMULATOR] taskkill PID ...` succeeds, whether
  `--cmd launchApp --package` starts the game by itself (else `game not in
  front -> launched`), boot time (`Android booted after Ns`), and the saved
  frame in `temp/emulator_restart/`. Popups after the relaunch (offline
  earnings or similar) are not handled: the notices feature is off locally and
  its templates only cover level and shard notices; build a template from the
  saved frame if one appears. Measure the leak rate from the `[EMULATOR] PID
  ...` lines and adjust `EMULATOR_RESTART_MEMORY_GB` / `_INTERVAL_H`. Not
  built: starting BlueStacks when no HD-Player listens on the port at all
  (crashed emulator); the worker only logs that case.


- Items feature (2026-11-25, `features/items.py`, off by default): built, not yet run live. User policy: pickaxe-related items (Primal Meat, Rock Cake, Juicy Plums, Apple, Pike) only for obelisk fights (via `use_items` in `obelisk_fight`; a damage warning blocks them for 2 h); Bread, Drone Juice, Banana Coffee, Eye of Newt kept running with reserve 2; Strawberries while not Level Capped; Chaos Totem with the bomb rotation (reserve 2); Blue Cow at once; Skill Bits and Charge Magnet manual; chests and relics every 30 min. To verify after switching `ITEMS_ENABLED` on and restarting: `[ITEMS] bag:` lines, `[ITEMS] used ...`, `[ITEMS] chest yield:`, relic opening without any tap left of x 560, `item_record.json`. Unverified: whether item buffs count for the obelisk armor check; Blue Cow template (none held; 0.929 on Drone Juice, resolved by best-template-per-slot); the digit '9'; the 'Tap anywhere' close tap at (450,1300).
- Drone point check and floor Auto guard (2026-11-24): not yet observed live. Look for `[WF] read_number drone_points=` (two lines per prestige, the second increased) and `[FLOOR_AUTO]` lines.
- Restart pending (2026-11-24, all code since `267d269`): floor-trip Auto handling, gold upgrades option, Pause after current, Lootbug lock waiting, craft target `next`, exec-out screenshots, page polling, the new '4' and '3' glyphs, the level-counter purchase check. After the restart check the log for `method=exec_out`, `floor trip ... returning after`, `[LOOTBUG] lootbug visible ... waiting`, and `bought upgrade ... (level n -> n+1)` / `not confirmed ... -> skipping this row`. Floor Auto off is now switched back on by the floor Auto guard (`[FLOOR_AUTO]`).
- Obelisk timer scheduling (not built): the HUD countdown (`m:ss`, about (805-885, 475-505)) uses the pixel font at 17 px height; the digit reader reads only some digits there, and ':' breaks segmentation. It needs its own digit references and a workflow step that sets the next due time. Current cost of polling: one screenshot per 60 s, at most about 60 s late per 20 min cooldown.
- Screenshots: `exec_out` capture (2026-11-24) not yet observed in the running bot; check `method=exec_out` and `elapsed=` in `[SCREENSHOT]` lines after a restart.
- Free rows (2026-11-25): needs a restart. Watch for `bought upgrade at y=397 (free; ...)` right after a prestige, and check whether consecutive free levels are all bought (the confirmation relies on the level box appearing or going up).
- Pickaxe fix and fast scroll-to-top (2026-11-25): needs a restart. Watch for `copper` in `missing:`, a Craft of copper (copper ore comes from floors 1-4: a floor trip), `bought upgrade ... (copper ...)`, and fewer `[SCROLL] down` lines per page opening (2 instead of 3-5).
- Workshop below maxed rows (2026-11-27): needs a restart. Expect "Workshop: 1 buyable row(s)" (Cherry Bomb) and amethyst/topaz/obsidian in the craft targets. Once Cherry Bomb is bought, the bomb rotation workflow needs a Cherry slot.
- Workshop buying confirmed live 2026-11-25 (level 0 -> 1 at 03:42, 1 -> 2 at 04:09, confirmed by the level box).
- Freebies close template: verify after the next restart (`tap close-menu`).
- Freebies via the Store (2026-11-27): needs a restart. Expect `tap Store`, `claimed 2 of 2 banked (confirmed)` and gems +5 per claim about every 15 min. Unverified: lit Claim colour, the banked count right after a claim, a possible reward popup (an unconfirmed claim dumps its frame to `temp/freebies_debug/`), and where the Store list opens when reached from the menu.
- Whether drone upgrades survive prestige: compare before/after the next prestige.
- Skill Tree (2026-11-27): built, dry run on locally. After a restart expect `[ITEMS] combined 10 Skill Bits` once 10 are held and `[SKILL_TREE] page 1: owned@..., buyable@...` with `dry run: node ... is affordable`; frames in `temp/skill_tree_debug/`. To check before switching `ITEMS_SKILL_TREE_DRY_RUN` off: the lit cost button colour (threshold red > 115), whether buying shows a confirmation, how an owned node looks when selected, whether scrolling with drags in the left margin (x 20-120) moves the tree and stops at its ends, and whether a buyable node's ring stays above 65 when selected.
- An Upgrades pin was added to the bottom bar by a stray tap (harmless; remove via Setup Pins).
- Bomb rotation: one round every 30 s; Basic's and Infinity's "0" are checked (drain), other bombs still get one tap even when empty (no-op). Infinity Bomb added 2026-11-25 (slot 5, `infinity_bomb_tpl` 0.998 live); live 09:49 it fired 5 times from a full 5, and at 09:51 the slot read "0" so the drain steps skipped (shots 2.7 s apart all register). Whether the damage multiplier is visible anywhere, and whether it lasts until prestige, is unverified. Recharge upgrades change the ideal interval.
- Bar types beyond World 1 floor 20 (VR-Demonite has an ore icon but no bar template yet) need templates as they unlock.
- The default workflows in `config/config_workflows.py` still contain the original `auto_prestige` (level 127 plus an unconditional floor-Auto tap) and `close_pin_tpl`.
