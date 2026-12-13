"""Contract rows (Game tier).

The 20 rows of the Contracts page, in screen order, from the wiki Contracts
page (read 2026-12-10 through the MediaWiki API; the cost table is copied
in docs/CONTRACTS.md). A row unlocks one level at a time after the row above
it has a level. Caps are the wiki base caps; the account's
`contract_cap_increase` adds to them (+2 on the 2026-12-08 account).

The per-level costs are in docs/CONTRACTS.md. They are not duplicated here
because the account's `contract_upgrade_cost_reduction` scales them (0.632
on the 2026-12-08 account), so a cost table in code would be wrong for every
other account. The rows, their effects and their caps are the same for all
accounts.
"""

# Contracts ask for World 1 bars until this contract number; a World 2 run
# advances them only from stocked World 1 bars and the contract floor trips.
CONTRACT_WORLD1_BAR_UNTIL = 2500

CONTRACT_ROWS = (
    {"row": 0, "name": "Pickaxe Damage Per Contract", "effect": "+1% x contracts done", "cap": 3},
    {"row": 1, "name": "Triple Craft Chance", "effect": "+1%", "cap": 7},
    {"row": 2, "name": "Pickaxe Super Crit Chance", "effect": "+2%", "cap": 7},
    {"row": 3, "name": "Bomb Recharge Rate", "effect": "+3%", "cap": 7},
    {"row": 4, "name": "Exp Gain", "effect": "+10%", "cap": 7},
    {"row": 5, "name": "Pickaxe Crit Damage", "effect": "+8%", "cap": 7},
    {"row": 6, "name": "Pickaxe Damage", "effect": "+15%", "cap": 5},
    {"row": 7, "name": "Upgrade Bar Cost", "effect": "-5%", "cap": 5},
    {"row": 8, "name": "Prestige Point Gain", "effect": "+10%", "cap": 5},
    {"row": 9, "name": "10x Craft Chance", "effect": "+1%", "cap": 3},
    {"row": 10, "name": "Bomb Damage Per Contract", "effect": "+1% x contracts done", "cap": 3},
    {"row": 11, "name": "Ore Sell Price", "effect": "+15%", "cap": 12},
    {"row": 12, "name": "Vein Income Multiplier", "effect": "+4%", "cap": 7},
    {"row": 13, "name": "Pickaxe and Bomb Ultra Crit", "effect": "+1%", "cap": 7},
    {"row": 14, "name": "Golden Floor Multiplier", "effect": "+3%", "cap": 7},
    {"row": 15, "name": "Golden Vein Chance", "effect": "+1%", "cap": 7},
    {"row": 16, "name": "Super Star Spawn Rate", "effect": "+3%", "cap": 7},
    {"row": 17, "name": "Base Game Speed", "effect": "+1%", "cap": 12},
    {"row": 18, "name": "Rainbow Floor Multi", "effect": "+2%", "cap": 12},
    {"row": 19, "name": "Super Star Supernova Chance", "effect": "+0.15%", "cap": 12},
)
