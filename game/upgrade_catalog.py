"""What the build targets can buy (Game tier): facts about each upgrade, no
choices. The choices (order, level, on/off, collect or buy) are the list in
config/build_targets.json; see docs/BUILD_TARGETS.md.

One entry per upgrade, never one per level: `cap` is its highest level (as last
seen: statues and Increase Upgrade Caps raise some) and a cost that changes with the level is a {level: costs} table. A cost is named
as in the game: a bar by its ore ("Omeletite"), "<Zone> veins", or "gems".
The order is the order of the cost boxes on the row (features/targets.LAYOUTS).

To add an upgrade: cut its row label (Workshop, Construct, Stargazing:
images/workflows/targets/) or its icon crop (Upgrades page:
images/workflows/menu/this_prestige/upgrades/rows/) and add an entry here.
"""
from dataclasses import dataclass

GEMS = "gems"
VEINS_SUFFIX = " veins"
UPGRADES_PAGE = "upgrades"
CHALLENGE_PAGE = "challenge"
CHALLENGE = "mine_ore_challenge"


@dataclass(frozen=True)
class Upgrade:
    id: str
    label: str
    page: str                 # features/targets.LAYOUTS key, "upgrades" or "challenge"
    costs: object             # (resource, ...) or {level: (resource, ...)}
    cap: int = 1              # highest level (1 = bought once)
    template: str = ""        # row label image (Workshop, Construct, Stargazing)
    label_dy: int = 0         # template -> one-line label offset (two-line labels)
    row: str = ""             # features/upgrade_rows library name (Upgrades page)
    # (stats export key, its value at level 1): the level is read from the export.
    # Only for keys whose meaning was checked in game.
    export: tuple = ()
    export_max_age_s: float = 0.0   # run the export when older than this; 0 = never
    # ((upgrade id, level), ...) that must all be bought first, or {level: (...)}
    # when only some levels need them (like `costs`).
    needs: object = ()
    start_at_floor: int = 0   # default for the target option of the same name
    farm_floor: int = 0       # default for the target option of the same name

    @property
    def resets(self):
        """Lost on every prestige (the Upgrades page); everything else is permanent."""
        return self.page == UPGRADES_PAGE

    def costs_at(self, level):
        """The costs of buying `level`; past the table, those of its last row."""
        return _at_level(self.costs, level)

    def needs_at(self, level):
        """What must be bought before `level` can be; () below the table."""
        if isinstance(self.needs, dict) and level < min(self.needs):
            return ()
        return _at_level(self.needs, level)


def _at_level(table, level):
    if not isinstance(table, dict):
        return table
    known = [lv for lv in table if lv <= level] or [min(table)]
    return table[max(known)]


def _permanent(id, label, page, template, costs, **kw):
    return Upgrade(id, label, page, costs, template=f"workflows/targets/{template}_tpl.png", **kw)


def _run(id, label, row, bar, cap, **kw):
    return Upgrade(id, label, UPGRADES_PAGE, (bar,), cap=cap, row=row, **kw)


_STATUE = "statues_gem_icon"

ALL = (
    # --- Stargazing -> Upgrades ---
    # Level = stars_regular_upgrades_array[6]; veins per level: wiki Stargazing table.
    _permanent("super_star_10x_chance", "Super Star 10x Chance", "stargazing_upgrades", "stars_super_star_10x",
               {lv: ("Jungle veins" if lv % 2 else "Volcano veins",) for lv in range(10, 21)}, cap=20,
               export=("stars_regular_upgrades_array[6]", 1), export_max_age_s=900),
    # Level = stars_regular_upgrades_array[0]; costs: wiki Stargazing (level 14 seen
    # in game; levels below 13, long bought, are left out: some cost Super Stars). Veins of a zone not researched yet cannot be mined,
    # so those levels wait for the research. World 4's zones (19 on) have no floors here.
    _permanent("upgrade_telescope", "Upgrade Telescope", "stargazing_upgrades", "stars_upgrade_telescope", {
        13: ("Valley veins",), 14: ("Jurassic veins",), 15: ("Roman veins",), 16: ("Industrial veins",),
        17: ("Warfront veins",), 18: ("Neon veins",), 19: ("Wonderland veins",), 20: ("Enchanted veins",),
        21: ("Candyland veins",), 22: ("Candyland veins",), 23: ("Enchanted veins",)}, cap=23,
               export=("stars_regular_upgrades_array[0]", 1), export_max_age_s=900,
               needs={17: (("unlock_warfront_veins", 1),), 18: (("unlock_neon_veins", 1),)}),
    # "Increase the cap of the previous four upgrades" by 1 a level. Telescope level 17
    # unlocks the row (seen 2027-01-02, 0/5); costs: wiki Stargazing, level 1 as in game.
    _permanent("capper_upper", "Capper Upper", "stargazing_upgrades", "stars_capper_upper", {
        1: ("Jurassic veins",), 2: ("Roman veins",), 3: ("Industrial veins",), 4: ("Warfront veins",),
        5: ("Neon veins",)}, cap=5, export=("stars_regular_upgrades_array[8]", 1), export_max_age_s=900,
               needs={1: (("upgrade_telescope", 17),),
                      5: (("upgrade_telescope", 17), ("unlock_neon_veins", 1))}),

    # --- Construct -> Research (vein_researched_array counts the zones: 7 = Deepsea) ---
    _permanent("unlock_deepsea_veins", "Unlock Deepsea Zone Veins", "construct_research", "research_deepsea_veins",
               ("Atomic veins", "Lapis", "Quartz"), export=("vein_researched_array", 7)),
    _permanent("deepsea_vein_spawn_rate", "Deepsea Vein Spawn Rate 2x", "construct_research",
               "research_deepsea_spawn_rate", (GEMS, "Glacialite", "Twinklestone")),
    _permanent("unlock_beach_veins", "Unlock Beach Zone Veins", "construct_research", "research_beach_veins",
               ("Deepsea veins", "Sandcasium", "Clamite")),
    _permanent("unlock_jungle_veins", "Unlock Jungle Zone Veins", "construct_research", "research_jungle_veins",
               ("Valley veins", "Macawrock", "Cocore"), export=("vein_researched_array", 10)),
    _permanent("jungle_vein_spawn_rate", "Jungle Vein Spawn Rate 2x", "construct_research",
               "research_jungle_spawn_rate", (GEMS, "Rafflenium", "Carnivorian"),
               export=("vein_2x_spawn_array", 10)),
    _permanent("unlock_volcano_veins", "Unlock Volcano Zone Veins", "construct_research", "research_volcano_veins",
               ("Jungle veins", "Infernite", "Blood-Onyx"), export=("vein_researched_array", 11)),
    _permanent("volcano_vein_spawn_rate", "Volcano Vein Spawn Rate 2x", "construct_research",
               "research_volcano_spawn_rate", (GEMS, "Cyrogem", "Pinnaclite"),
               export=("vein_2x_spawn_array", 11), export_max_age_s=3600),
    _permanent("unlock_jurassic_veins", "Unlock Jurassic Zone Veins", "construct_research", "research_jurassic_veins",
               ("Volcano veins", "Omeletite", "Resinite"), export=("vein_researched_array", 12)),
    _permanent("jurassic_vein_spawn_rate", "Jurassic Vein Spawn Rate 2x", "construct_research",
               "research_jurassic_spawn_rate", (GEMS, "Impactium", "Tricerastone"),
               export=("vein_2x_spawn_array", 12), export_max_age_s=3600),
    _permanent("unlock_roman_veins", "Unlock Roman Zone Veins", "construct_research", "research_roman_veins",
               ("Jurassic veins", "Duelysium", "Arcusite"), export=("vein_researched_array", 13)),
    # The page shows one row of each chain, the next one. A rate row reads
    # "Requires <Zone> Vein To Unlock" until its zone is unlocked, and comes only
    # after the rate before it. World 4's zones (Wonderland on) are not here:
    # features/ore_map.py ends at floor 102.
    _permanent("roman_vein_spawn_rate", "Roman Vein Spawn Rate 2x", "construct_research",
               "research_roman_spawn_rate", (GEMS, "Phalanxite", "Guardium"),
               export=("vein_2x_spawn_array", 13), export_max_age_s=3600,
               needs=(("unlock_roman_veins", 1), ("jurassic_vein_spawn_rate", 1))),
    _permanent("unlock_industrial_veins", "Unlock Industrial Zone Veins", "construct_research",
               "research_industrial_veins", ("Roman veins", "Cognite", "Telophite"),
               export=("vein_researched_array", 14), needs=(("unlock_roman_veins", 1),)),
    # Not seen in game yet: costs from the wiki (Construct, read 2026-12-28), labels
    # put together from the page's own glyphs (tools/compose_research_labels.py).
    _permanent("industrial_vein_spawn_rate", "Industrial Vein Spawn Rate 2x", "construct_research",
               "research_industrial_spawn_rate", (GEMS, "Steamstone", "Equinine"),
               export=("vein_2x_spawn_array", 14), export_max_age_s=3600,
               needs=(("unlock_industrial_veins", 1), ("roman_vein_spawn_rate", 1))),
    _permanent("unlock_warfront_veins", "Unlock Warfront Zone Veins", "construct_research",
               "research_warfront_veins", ("Industrial veins", "Dynamite", "Genevium"),
               export=("vein_researched_array", 15), needs=(("unlock_industrial_veins", 1),)),
    _permanent("warfront_vein_spawn_rate", "Warfront Vein Spawn Rate 2x", "construct_research",
               "research_warfront_spawn_rate", (GEMS, "Manhattite", "Rationium"),
               export=("vein_2x_spawn_array", 15), export_max_age_s=3600,
               needs=(("unlock_warfront_veins", 1), ("industrial_vein_spawn_rate", 1))),
    _permanent("unlock_neon_veins", "Unlock Neon Zone Veins", "construct_research", "research_neon_veins",
               ("Warfront veins", "Vaporium", "Palmite"),
               export=("vein_researched_array", 16), needs=(("unlock_warfront_veins", 1),)),
    _permanent("neon_vein_spawn_rate", "Neon Vein Spawn Rate 2x", "construct_research",
               "research_neon_spawn_rate", (GEMS, "Ransomite", "MVPD-1988"),
               export=("vein_2x_spawn_array", 16), export_max_age_s=3600,
               needs=(("unlock_neon_veins", 1), ("warfront_vein_spawn_rate", 1))),

    # --- Construct -> Statues. The tab shows only the next statue, so the level
    # is the number of statues done (wiki "Gilded Statue Costs" and platinized order).
    _permanent("gild_statues", "Gild Statues", "construct_statues", _STATUE, {
        1: ("Stone veins", "Adamant", GEMS), 2: ("Magma veins", "Obsidian", GEMS),
        3: ("Virtual veins", "VR-Demonite", GEMS), 4: ("Space veins", "Meteorite", GEMS),
        5: ("Cloud veins", "Angelite", GEMS), 6: ("Atomic veins", "Radion-73", GEMS),
        7: ("Stone veins", "Copper", GEMS), 8: ("Virtual veins", "VR-Tin", GEMS),
        9: ("Atomic veins", "Enemite", GEMS)}, cap=9),
    _permanent("platinize_statues", "Platinize Statues", "construct_platinize", _STATUE, {
        1: ("Stone veins", "Tin", "Copper", "Mithril", "Adamant", GEMS),
        2: ("Magma veins", "Amethyst", "Topaz", "Obsidian", "Demonite", GEMS),
        3: ("Virtual veins", "VR-Tin", "VR-Amethyst", "VR-Demonite", "VR-ERROR", GEMS),
        4: ("Space veins", "Lunarium", "Earth-C-137", "Meteorite", "Singularity", GEMS),
        5: ("Cloud veins", "Halium", "Blasphemite", "Angelite", "Elysium", GEMS),
        6: ("Atomic veins", "Enemite", "Beepboopium", "Radion-73", "Cranium", GEMS),
        7: ("Deepsea veins", "Lapis", "Quartz", "Glacialite", "Twinklestone", GEMS),
        8: ("Beach veins", "Sandcasium", "Clamite", "Thunderstone", "Crabrock", GEMS),
        9: ("Valley veins", "Tin", "Frostbite", "Icebloom", "Pinguinus", GEMS)},
        cap=9, needs=(("gild_statues", 9),)),     # same tab and row template as the gilds
    # World 3: one panel for all nine, the game picks the statue at random; costs
    # by the number built (rows 1 and 2 seen in game 2026-12-28, 3-9 from the
    # wiki). The platinized statues come first: the reader takes the first panel
    # on the tab. statue_<n>_set2 is the stage of World 3 statue n, 0 = not built.
    _permanent("build_w3_statues", "Build World 3 Statues", "construct_platinize", _STATUE, {
        1: ("Jurassic veins", "Infernite", "Blood-Onyx", "Omeletite", "Resinite", GEMS),
        2: ("Jurassic veins", "Omeletite", "Resinite", "Impactium", "Tricerastone", GEMS),
        3: ("Jurassic veins", "Crabrock", "Pinguinus", "Duelysium", "Arcusite", GEMS),
        4: ("Roman veins", "Impactium", "Tricerastone", "Phalanxite", "Guardium", GEMS),
        5: ("Roman veins", "Duelysium", "Phalanxite", "Cognite", "Telophite", GEMS),
        6: ("Roman veins", "Resinite", "Tricerastone", "Steamstone", "Equinine", GEMS),
        7: ("Industrial veins", "Infernite", "Omeletite", "Duelysium", "Cognite", GEMS),
        8: ("Industrial veins", "Blood-Onyx", "Impactium", "Guardium", "Equinine", GEMS),
        9: ("Industrial veins", "Cognite", "Telophite", "Steamstone", "Equinine", GEMS)},
        cap=9, export=("statue_*_set2>=1", 1), export_max_age_s=3600,
        needs=(("world_3_monument", 1), ("platinize_statues", 9))),
    # The same panel once all nine are built (wiki Construct, "World 3 Gilded Statue
    # Cost", read 2027-01-02). Stage 2 of statue_<n>_set2 = gilded, as in World 1.
    _permanent("gild_w3_statues", "Gild World 3 Statues", "construct_platinize", _STATUE, {
        1: ("Warfront veins", "Dynamite", "Genevium", "Manhattite", "Rationium", GEMS),
        2: ("Warfront veins", "Vaporium", "Palmite", "Duelysium", "Arcusite", GEMS),
        3: ("Warfront veins", "Infernite", "Cyrogem", "Genevium", "Rationium", GEMS),
        4: ("Neon veins", "Tricerastone", "Guardium", "Vaporium", "Ransomite", GEMS),
        5: ("Volcano veins", "Equinine", "Rationium", "Vaporium", "Palmite", GEMS),
        6: ("Roman veins", "Phalanxite", "Steamstone", "Manhattite", "Ransomite", GEMS),
        7: ("Industrial veins", "Cognite", "Steamstone", "Genevium", "Palmite", GEMS),
        8: ("Warfront veins", "Dynamite", "Genevium", "Manhattite", "Rationium", GEMS),
        9: ("Neon veins", "Vaporium", "Palmite", "Ransomite", "MVPD-1988", GEMS)},
        cap=9, export=("statue_*_set2>=2", 1), export_max_age_s=3600,
        needs={1: (("build_w3_statues", 9), ("unlock_warfront_veins", 1)),
               4: (("build_w3_statues", 9), ("unlock_neon_veins", 1))}),

    # --- Construct -> Monuments ---
    _permanent("world_3_monument", "World 3 Monument", "construct_monuments", "monuments_build_cost",
               ("Valley veins", "Jungle veins", "Volcano veins", GEMS), export=("worlds_unlocked", 3)),

    # --- Workshop ---
    _permanent("transmuter_bomb_multi_10x", "Transmuter Bomb Multi 9x > 10x", "workshop",
               "workshop_transmuter_bomb_multi", ("Beepboopium", "Radion-73", "Cranium")),
    _permanent("megabomb_damage_mark", "Megabomb Damage Mark", "workshop", "workshop_megabomb_damage_mark",
               ("Twinklestone", "Sandcasium", "Clamite"), cap=7),
    _permanent("workshop_w2_bomb_damage", "Workshop W2 Bomb Damage", "workshop", "workshop_bomb_damage",
               ("Lapis", "Quartz", "Glacialite"), cap=24),
    _permanent("transmuter_applies_plenty", "Transmuter applies Plenty", "workshop",
               "workshop_transmuter_plenty_chance", ("Thunderstone", "Crabrock", "Hailstone"), label_dy=20),
    # Caps as read in game on 2027-01-02. They move: each is a base (20 for Bomb
    # Damage and Sushi, 25 for the others) plus `bomb_workshop_cap_increase` of the
    # stats export (10 on 2026-12-27, 12 now). A maxed row leaves the page.
    # workshop_array slots: each checked in game (docs/DEVELOPMENT_NOTES.md).
    _permanent("workshop_w3_bomb_damage", "Workshop W3 Bomb Damage", "workshop", "workshop_w3_bomb_damage",
               ("Omeletite", "Resinite", "Impactium"), cap=32, export=("workshop_array[21]", 1)),
    _permanent("workshop_w3_morph_chance", "Workshop W3 Morph Chance", "workshop", "workshop_w3_morph_chance",
               ("Resinite", "Impactium", "Tricerastone"), cap=37, export=("workshop_array[18]", 1)),
    _permanent("workshop_w3_pickaxe_damage", "Workshop W3 Pickaxe Damage", "workshop", "workshop_w3_pickaxe_damage",
               ("Arcusite", "Phalanxite", "Guardium"), cap=37, export=("workshop_array[19]", 1)),
    _permanent("workshop_w3_turns_ores_gold", "Workshop W3 Turns Ores Gold", "workshop",
               "workshop_w3_turns_ores_gold", ("Telophite", "Steamstone", "Equinine"), cap=37,
               export=("workshop_array[20]", 1)),
    _permanent("workshop_w3_hamburger_bonus", "Workshop W3 Hamburger Bonus", "workshop",
               "workshop_w3_hamburger_bonus", ("Dynamite", "Manhattite", "Vaporium"), cap=37,
               export=("workshop_array[22]", 1)),
    _permanent("workshop_w3_plenty_bomb_multi", "Workshop W3 Plenty Bomb Multi", "workshop",
               "workshop_w3_plenty_bomb_multi", ("Genevium", "Palmite", "MVPD-1988"), cap=37,
               export=("workshop_array[23]", 1)),
    # Unlocked by Obelisk 55. No export slot yet: 24 is likely, but it was 0 with
    # the row at 0. The last World 3 row (Obelisk 60) has not been seen.
    _permanent("workshop_w3_sushi_fishing_ticks", "Workshop W3 Sushi Fishing Ticks", "workshop",
               "workshop_w3_sushi_fishing_ticks", ("Palmite", "Ransomite", "MVPD-1988"), cap=32),

    # --- Upgrades page: lost on every prestige; each level also costs gold ---
    # The pickaxe's bar changes with the level: it is read off the row's icon and
    # the bar here only stands until the first read. It costs no gold.
    _run("upgrade_pickaxe", "Upgrade Pickaxe", "all_upgrade_pickaxe", "Tricerastone", 171, start_at_floor=73,
         export=("regular_upgrades_array[0]", 1)),
    _run("bomb_damage_w2", "Bomb Damage (World 2)", "w2_bomb_damage", "Lapis", 47),
    _run("pickaxe_damage_per_statue", "P.Dmg Per Statue Owned", "w2_pdmg_per_statue", "Twinklestone", 97),
    _run("exp_gain", "Exp Gain", "w2_exp_gain", "Sandcasium", 97),
    _run("pickaxe_ultra_crit", "Pickaxe Ultra Crit", "w2_pickaxe_ultra_crit", "Clamite", 13),
    _run("bar_output", "Bar Output", "w2_bar_output", "Thunderstone", 13),
    _run("omega_crit", "Omega Crit", "w2_omega_crit", "Crabrock", 13),
    _run("bomb_ultra_crit", "Bomb Ultra Crit", "w2_bomb_ultra_crit", "Hailstone", 18),
    _run("triple_contract_chance", "Triple Contract Chance", "w2_triple_contract", "Rafflenium", 20,
         start_at_floor=72),
    _run("fuel_save_chance", "Fuel Save Chance", "w2_fuel_save_chance", "Infernite", 50, start_at_floor=72),
    # Floor 71 drops Pinnaclite (game speed -25 %), so Cyrogem is farmed on 70.
    _run("rainbow_vein_chance", "Rainbow Vein Chance", "w2_rainbow_vein_chance", "Cyrogem", 30,
         start_at_floor=72, farm_floor=70),
    _run("rainbow_floor_multi", "Rainbow Floor Multi", "w2_rainbow_floor_multi", "Pinnaclite", 40,
         start_at_floor=72),
    _run("pickaxe_damage_w3", "Pickaxe Damage (World 3)", "w3_pickaxe_damage", "Omeletite", 50, start_at_floor=73,
         export=("regular_upgrades_array[53]", 1)),       # 2.36x = 1 + 0.04 x 34 (2026-12-28)
    # Unlocks at player level 240; Guardium drops on floors 83-84.
    _run("galactic_rainbow_chance", "Galactic Rainbow Chance", "w3_galactic_rainbow_chance", "Guardium", 50,
         start_at_floor=84, export=("regular_upgrades_array[60]", 1)),    # 0 until it unlocked (2026-12-28)
    # Unlocks at player level 245; Cognite drops on floors 85-86.
    _run("pick_bomb_damage", "Pick & Bomb Damage", "w3_pick_bomb_damage", "Cognite", 50,
         start_at_floor=85, export=("regular_upgrades_array[61]", 1)),    # 20 after a buy at 19/50 (2026-12-29)
    # Unlocks at player level 260; Equinine drops on floors 89-90, most on 90.
    _run("base_game_speed", "Base Game Speed", "w3_base_game_speed", "Equinine", 50,
         start_at_floor=90, export=("regular_upgrades_array[64]", 1)),    # by the order of the rows (2027-01-02)

    # --- A challenge that counts mined ore; the target names the ore ---
    Upgrade(CHALLENGE, "Challenge: mine an ore", CHALLENGE_PAGE, ()),
)

BY_ID = {u.id: u for u in ALL}


def vein_zone(resource):
    """"Volcano veins" -> "Volcano"; "" for any other resource."""
    text = str(resource or "")
    return text[:-len(VEINS_SUFFIX)] if text.endswith(VEINS_SUFFIX) else ""


def is_bar(resource):
    return bool(resource) and resource != GEMS and not vein_zone(resource)
