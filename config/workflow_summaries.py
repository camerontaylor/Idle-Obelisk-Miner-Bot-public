"""What each shipped workflow does, in a sentence or two for the dashboard (pure data).

The `description` in config_workflows.py is the technical one, shown in the
workflow editor. A workflow that is not listed here (one the owner made) shows
its description. tests/test_dashboard_state.py checks that every shipped
workflow is listed.
"""

SUMMARIES = {
    "lootbug": "Taps a Lootbug and buys the rewards checked in its popup.",
    "founders": "Claims Founders crates, then asks for a bomb rotation.",
    "freebies": "Opens the Store and claims every banked Freebie Pack.",
    "notices": "Saves a picture of a game notice and dismisses it. The pictures are under More, Notices.",
    "craft_and_buy": "Craft All, then Buy All on the Upgrades page. The buying part follows Buy upgrades under Plan, Run.",
    "exp_gain_rush": "Crafts and buys every 2 minutes from World 2 on, until Exp Gain has its target level.",
    "contracts_buy": "Completes contracts and buys the rows of the contract plan, which is set under Plan, Run.",
    "contracts_delve": "Completes contracts and jumps to the current contract floor while there are bombs to spare. Buys nothing.",
    "event_collect": "Opens the seasonal event, taps its ores and returns. Does nothing when no event is on.",
    "auto_prestige": "Prestiges when the strategy says it is time.",
    "stats_panel_open": "Opens the stats panel on the left of the mine when it was closed.",
    "stats_export": "Exports the game's stats and reads the upgrade, contract, gem and pet levels from them.",
    "agent_jobs": "Runs the short page visits an agent asks for. They look and take pictures, they never buy.",
    "arch_read": "Reads the Archaeology stats, upgrade levels, fragments and cards.",
    "star_levels": "Buys the next level of a star once enough of its stars are collected, and reads the level caps every "
                   "30 minutes. Never discovers a new star, which costs gems.",
    "items": "Keeps the chosen items running, opens chests, combines Skill Bits and visits the Skill Tree when each is "
             "due. What it may use is under More, Settings, Items.",
    "arch_apply": "Sets the Archaeology stats and buys the upgrades of the plan. On its timer it waits until it can "
                  "afford them; Run now does it at once.",
    "arch_crosshairs": "Taps the red and gold crosshairs at the Digsite for up to 10 minutes. The bot does not mine "
                       "meanwhile, but other workflows get their turn.",
    "arch_crosshairs_fast": "Taps the crosshairs at full speed while you spend banked seconds. Start the spending yourself. It "
                            "ends when the seconds are spent or when you leave the Digsite; other workflows wait.",
    "currency_panel": "Opens the Currencies panel and reads every balance on it.",
    "challenge_claim": "Claims a finished challenge.",
    "prestige": "Prestiges now, then buys every prestige upgrade it can afford. It resets the run.",
    "floor_manager": "Moves to the floor the strategy wants and sets the bomb on auto-fire.",
    "target_upgrade": "Collects what the next build target costs and buys it. The list is under Plan, Targets.",
    "bomb_basic_rotation_all": "Fires Battery, Gem, Cherry and D20, then Chain and Basic while there are bombs to spare, and "
                               "Founders from 30,000 charges.",
    "bomb_rotation_fire": "Part of Bomb-Rotation: one round of firing. Needs the bomb panel open.",
    "bomb_gem_chain": "Part of Bomb-Rotation: Battery, Gem, Cherry, Battery again and D20.",
    "bomb_spend_cherry": "Fires Battery bombs to use up free Cherry charges.",
    "bomb_fire_mode_all": "Part of Bomb-Rotation: sets the bomb panel to Fire All.",
    "buff_totem": "Uses one Chaos Totem when a Bomb Recharge buff starts, and records how many charges it brought.",
}
