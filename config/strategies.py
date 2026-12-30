# config/strategies.py - the strategy presets and the declared store schema
"""Strategy presets and the schema of the `strategy` section in
`config/user_settings.json` (docs/ARCHITECTURE_IMPLEMENTATION_PLAN.md section 5,
design section 5).

Pure data, like `config/registry.py`: no project imports, so settings,
validation, the API, the dashboard and the tests can all read it without
cycles. `features/policy/strategy.py` turns a preset plus its saved overrides
into the frozen `Strategy` record the bot reads.

A field is addressed by a dotted key (`prestige.at_level`,
`activities.delve`, `buy.contracts`). Overrides are saved per preset, so
tuning happybot's level does not touch the prestige preset and is still there
after a week in another strategy.

The store (section `strategy`):

    {"active": "<preset>",
     "overrides": {"<preset>": {"<dotted.field>": value}}}

Only the fields below are stored. Fields the record derives keep no store
entry: `prestige.source` (from the floor mode), `bombs.exp.rule` / `bombs.exp.floor_estimate_ok` (happybot's
floor mode), `bombs.exp.first` (the prestige rule), `chain.always_running`
(buy.upgrades), `buy.buy_all_unlimited` / `buy.craft_buy_before_prestige`
(the pets and happybot floor modes) and `buy.before_prestige` (from
`buy.prestige_transmuter` and `buy.prestige_bomb`).

`buy.buy_all_unlimited` (Buy All runs every pass, pets and Happy-Bot) is
not the stored `buy.buy_all_passes` limit: that limit applies elsewhere,
and there 0 also means no limit.

Store version 7 (simplification plan S2, 2026-12-30) adds the prestige limits
`prestige.after_minutes` and `prestige.at_floor` (both 0: off) and retires
`prestige.mode_level`: one level, `prestige.at_level`, is what the check
prestiges at and what the level watcher asks an earlier check for.

Store version 3 adds `drones.pause_below_floor` (the retired settings key
`DRONE_PAUSE_BELOW_FLOOR`, owner 2026-12-12); version 2 added the Chain and
Drones rows. The migration carries explicit old values as per-preset
overrides and leaves the old keys in the file until phase 6.
"""
from dataclasses import dataclass
import math

from game.zones import ULTRA_CRIT_FIRST_FLOOR

# features/floors.FLOOR_PRIORITY_MODES. "setting" is transitional: it keeps
# today's FLOOR_PRIORITY value until phase 4 dissolves the floor modes. This is
# the one list phase 2 validates against; features/policy/strategy.py derives
# its own (without the sentinel) from it, and tests/test_strategy_store.py
# checks it against the floors map and the registry choices, so a mode added
# to the game cannot be silently mapped to "contracts" here.
FLOOR_MODE_CHOICES = ("setting", "progression", "stars", "contracts", "leveling",
                      "veinmorph", "pets", "happybot", "delve_stars", "platinize")
# The transitional floor modes as the activities they stand for (phase 4a,
# plan section 7). While `floor_mode` exists it is still what the live floor
# code reads; the record derives these four activity fields from it, and a
# migration or a saved floor_mode override persists them as the matching
# activity overrides (features/policy/strategy.py). `hold` is off in the
# never-prestige modes until DEEP_HOLD_FLOOR is set again (owner, 2026-12-12).
_STAR = {"star_park": True, "star_follow": True, "vein_spend": True, "hold": False}
_CLIMB_HOLD = {"star_park": True, "star_follow": True, "vein_spend": True, "hold": True}
FLOOR_MODE_ACTIVITIES = {
    "progression": _CLIMB_HOLD,
    "pets": _CLIMB_HOLD,
    "happybot": _CLIMB_HOLD,
    "stars": _STAR,
    "veinmorph": _STAR,
    "delve_stars": _STAR,
    "contracts": {"star_park": True, "star_follow": False, "vein_spend": True, "hold": False},
    "leveling": {"star_park": False, "star_follow": False, "vein_spend": False, "hold": False},
    # Platinize: permanent Stone star tracking, no climb hold.
    "platinize": _STAR,
}
ACTIVITY_FIELDS = (("activities.star_park", "star_park"),
                   ("activities.star_follow", "star_follow"),
                   ("activities.vein_spend", "vein_spend"),
                   ("activities.hold", "hold"))
CONTRACT_PLANS = ("prestige", "deep", "fight")
PRESTIGE_RULES = ("never", "level", "xp")
# The bombs the prestige workflow can force (owner 2026-12-14: pets prestiges on Plenty).
PRESTIGE_BOMBS = ("transmuter", "plenty")
PRESTIGING_PRESETS = ("prestige", "pets", "happybot")
# The level and the limits a prestige rule reads. A present but invalid value
# means an unreadable one, so the preset reads as never instead of falling
# back to its own level or limit (review follow-up 5, CR F2); an absent key
# still inherits.
THRESHOLD_KEYS = frozenset({"prestige.at_level", "prestige.after_minutes",
                            "prestige.at_floor"})
# Fields an older store may still hold. `prestige.mode_level` (the floor
# mode's own level, pets and Happy-Bot) merged into `prestige.at_level` with
# store version 7: the check always prestiged at `at_level`, so the saved
# `at_level` stays and the second number is dropped on the read.
RETIRED_FIELDS = ("prestige.mode_level",)

# The owner's Auto-Prestige switch on a preset whose own rule is never. It is
# not a field (the dashboard has no row for it); the switch writes it, and a
# hand-edited file may carry it. `prestige.rule` itself is never accepted from
# a file unless it is "never", so a preset default cannot be armed by editing
# the JSON (review follow-up 2, Muse M1 / CR F1).
ARMED_KEY = "prestige.armed_by_owner"

# Dashboard order (the selector). PRESETS also holds the extends links.
PRESET_NAMES = ("deep", "leveling", "prestige", "pets", "happybot", "platinize")
# Presets that existed in an older store and were removed: `farm` went with
# Grainbow (PR 1 of docs/COMBO_ROWS_PLAN.md). A store whose active preset is
# one of these loads as deep, never prestiging (`normalize_section`).
RETIRED_PRESETS = ("farm",)

# Drone suits, in the Drones grid's order (features/drone_suits.GRID reads
# this list, so the policy and the actuator cannot drift). Rows 1-3 of the
# grid as read on the collection frames 2026-12-12 (five per row).
SUITS = ("bombbear", "chain", "midas", "frogger", "veinseeker",
         "starburst", "elixir", "void", "angler", "prism",
         "minotaur")
SUIT_CHOICES = ("off",) + SUITS
SUIT_LABELS = {
    "bombbear": "Bomb Bear",
    "chain": "Chain Bomber",
    "midas": "Midas",
    "frogger": "Frogger",
    "veinseeker": "Veinseeker",
    "starburst": "Starburst",
    "elixir": "Elixir",
    "void": "Void",
    "angler": "Angler",
    "prism": "Prism",
    "minotaur": "Minotaur",
}
MAX_SUITS = 3   # suits worn at once: the third drone (skill "Three's A Crowd", owner 2026-12-22)

# Drone suit protocols (phase 4d, docs/DRONE_SUIT_PROTOCOL.md section 2). A
# protocol is an ordered list of (condition, (suit_a, suit_b, suit_c)); the
# first row whose condition holds gives the wanted suits. No row holds: the
# suits are left as they are (the owner's "neither bomb" state). A row names two
# or three different known suits in priority order: with only two slots the
# actuator wears the first two. Owner 2026-12-12: the goals are super stars and
# gold; ~22:15 superseded "Elixir is not kept" for the star-chasing pair
# (Veinmorpher: Void + Elixir, so the Elixir buffs stay while the Veinmorpher
# runs); Plenty stays Chain Bomber + Midas. Live in a4052c1.
# Owner 2026-12-19: "When locked on a floor to harvest veins, the drone swapping
# mechanism should switch to vein drone and void": `vein_farm` (a build target
# holds the floor for its short veins, state.target_veins) is the first row of every
# protocol that swaps suits.
# Owner 2026-12-20: "Starburst should never be used when not on a star parked":
# `star_parked` (the star_park / star_follow activity on its star floor) is the
# only row that wears Starburst; every other known slot wears Elixir + Void.
# Third drone (owner 2026-12-22: "possible to have 3 drone skills at once"). The
# first two suits of each row are the owner's pairs; the third is chosen here
# from the owner's earlier rules: Elixir is always worn (its random buffs keep
# running; "leave elixir in the other slot", 2026-12-12), Veinseeker is the
# "otherwise" suit (same message), Midas stays Plenty only and Starburst star
# park only. Void + Chain + Elixir is also the wiki's Platinize Statues trio.
SUIT_CONDITIONS = ("vein_farm", "plenty_in_use", "veinmorph_in_use", "transmuter_in_use",
                   "star_parked", "always")
STAR_PARK_ROW = ("star_parked", ("elixir", "starburst", "void"))
VEIN_FARM_ROW = ("vein_farm", ("veinseeker", "void", "elixir"))
SUIT_PROTOCOLS = {
    # Owner 2026-12-16: "Anything where there is midas but not plenty should be
    # changed ... all cases not with plenty (main or pulsed) to be elixir and
    # starburst (changed from void)". Every known slot that is not Plenty
    # (Veinmorpher, Exp, Transmuter, destructive, off) now has a row.
    "stars_gold": {
        "label": "Vein farm: Veinseeker + Void + Elixir; Plenty (auto or pulsed): Chain + Midas + Elixir; "
                 "star parked: Elixir + Starburst + Void; otherwise: Elixir + Void + Veinseeker",
        "rows": (VEIN_FARM_ROW,
                 ("plenty_in_use", ("chain", "midas", "elixir")),
                 STAR_PARK_ROW,
                 ("always", ("elixir", "void", "veinseeker"))),
    },
    # Owner 2026-12-13: Plenty engaged on auto-fire or pulsed by transmute+pulse
    # -> Chain Bomber + Void; no Plenty -> Elixir + Starburst.
    "stars_bars": {
        "label": "Vein farm: Veinseeker + Void + Elixir; Plenty (auto or pulsed): Chain + Void + Elixir; "
                 "star parked: Elixir + Starburst + Void; otherwise: Elixir + Void + Veinseeker",
        "rows": (VEIN_FARM_ROW,
                 ("plenty_in_use", ("chain", "void", "elixir")),
                 STAR_PARK_ROW,
                 ("always", ("elixir", "void", "veinseeker"))),
    },
    # Owner 2026-12-23: Elixir + Bomb Bear always; the third suit follows the
    # activity (Starburst on a star, Veinseeker on a vein target, else Frogger).
    # No Plenty row on purpose: the bomb in use does not change the suits.
    "el_bear_plus": {
        "label": "Star parked: Elixir + Bomb Bear + Starburst; vein farm: Elixir + Bomb Bear + Veinseeker; "
                 "otherwise: Elixir + Bomb Bear + Frogger",
        "rows": (("star_parked", ("elixir", "bombbear", "starburst")),
                 ("vein_farm", ("elixir", "bombbear", "veinseeker")),
                 ("always", ("elixir", "bombbear", "frogger"))),
    },
    # Owner 2026-12-27 (Pinnacle ore card challenge: many ores at once): as
    # el_bear_plus, with Void instead of Frogger outside stars and vein farms.
    "el_bear_void": {
        "label": "Star parked: Elixir + Bomb Bear + Starburst; vein farm: Elixir + Bomb Bear + Veinseeker; "
                 "otherwise: Elixir + Bomb Bear + Void",
        "rows": (("star_parked", ("elixir", "bombbear", "starburst")),
                 ("vein_farm", ("elixir", "bombbear", "veinseeker")),
                 ("always", ("elixir", "bombbear", "void"))),
    },
    "off": {"label": "No suit changes", "rows": ()},
}
SUIT_PROTOCOL_CHOICES = tuple(SUIT_PROTOCOLS)
CHAIN_STATES = ("running", "paused")
# Owner 2026-12-12: the first floor where a bomb no longer one-shots the ore
# ("Ultra crit+ only"), so all drones pause below it.
# The preset default and the value an absent old DRONE_PAUSE_BELOW_FLOOR
# adopts; an explicit 0 keeps the old always-running rule.
DRONE_PAUSE_BELOW_DEFAULT = ULTRA_CRIT_FIRST_FLOOR

# The auto-fire bomb table's strategy data (design 7.1). An order entry is
# `(bomb, stock)`: `bomb` is one of BOMB_ENTRIES, `stock` the minimum stock
# level it needs ("available", "excess") or None for the bomb's own
# eligibility. "resource" means Plenty or the Transmuter (the one that
# qualifies and is firing, else the fuller one). "destruct" means Mega,
# Infinity or Founders from BOMB_DESTRUCT_FLOOR. These keys are preset data,
# not stored fields yet: phase 3a has no dashboard editor for an order (phase
# 6), so an override for them is dropped like any unknown key.
BOMB_ENTRIES = ("exp", "veinmorph", "plenty", "transmuter", "destruct", "resource", "off")
STOCK_LEVELS = ("available", "excess")
INTERNAL_FIELD_KEYS = ("bombs.order", "bombs.park", "bombs.exp")
# The step's `exp_floor_tiers` (config/config_workflows.py `_AUTOFIRE_STEP`):
# 0:44,excess:38. Happy-Bot replaces it with HAPPYBOT_EXP_FLOOR /
# HAPPYBOT_EXP_EXCESS_FLOOR (30 / 22). `after_exp_gain` is the Exp Gain gate
# (24, read against this run's Exp Gain level); 0 means the floor tiers are the gate
# (Happy-Bot). Since 2026-12-15 it no longer follows EXP_GAIN_TARGET, which gates buying only.
EXP_ORDER_DEFAULT = {"after_exp_gain": 24, "from_floor": 44, "excess_from_floor": 38,
                     "floor_estimate_ok": False}
EXP_ORDER_HAPPYBOT = {"after_exp_gain": 0, "from_floor": 30, "excess_from_floor": 22,
                      "floor_estimate_ok": True}
# Owner decisions a and b as rows (design section 10): the prestige order
# fires on the climb hold floor (it is not a star park) with the Veinmorpher
# preferred over the resource bombs, and Exp only from its own start floor;
# a star park uses `park` (Exp, Veinmorpher, then the order and the
# fallback; owner 2026-12-15: no "off" entry). Applied at cutover.
PRESTIGE_BOMB_ORDER = (("exp", None), ("veinmorph", None), ("destruct", None),
                       ("resource", "excess"))
PRESTIGE_BOMB_PARK = (("exp", None), ("veinmorph", None))
# Deep run (owner decision h): in excess first (Veinmorpher, Transmuter,
# Plenty), then destructive from the destruct floor, then the same three and
# Exp while available. No park order: a star floor uses this order. Owner
# 2026-12-20: no "Exp in excess" entry (it put Exp on auto-fire ahead of the
# destructive bombs on every World 3 floor).
# This is the default order; the live setting DEEP_RESOURCE_BOMBS picks the
# resource bombs and their rank and drops the Exp entries below
# EXP_MIN_FLOOR (`bomb_policy.deep_order`, applied in `facts.value_order` for
# a run that does not prestige). Live `5bd9c50`.
DEEP_BOMB_ORDER = (("veinmorph", "excess"), ("transmuter", "excess"), ("plenty", "excess"),
                   ("destruct", None), ("veinmorph", "available"),
                   ("transmuter", "available"), ("plenty", "available"), ("exp", "available"))


PRESTIGE_AFTER_MINUTES_MAX = 10080   # one week


@dataclass(frozen=True)
class Field:
    """One stored strategy field (the dashboard form is generated from these)."""
    key: str                      # dotted name in the store
    label: str
    kind: str                     # int | bool | choice
    hint: str
    group: str
    min: int | None = None
    max: int | None = None
    choices: tuple = ()
    editable: bool = True         # False: only the Auto-Prestige switch writes it

    def field_dict(self):
        """JSON-safe description (same shape as registry.field)."""
        out = {"key": self.key, "label": self.label, "kind": self.kind, "hint": self.hint,
               "group": self.group, "editable": self.editable}
        if self.kind == "int":
            out["min"], out["max"] = self.min, self.max
        if self.kind == "choice":
            out["choices"] = list(self.choices)
        return out


FIELDS = (
    # The rule is not editable on the card: only the Auto-Prestige switch (or
    # the preset itself) sets it (plan section 5 task 5, coordinator decision C).
    Field("prestige.rule", "Prestige rule", "choice", "never, level or xp", "Prestige",
          choices=PRESTIGE_RULES, editable=False),
    Field("prestige.at_level", "Prestige at level", "int",
          "The level the Auto-Prestige switch prestiges at. 0: prestige by the XP-bar rule.", "Prestige",
          min=0, max=999),
    Field("prestige.latest_level", "Prestige at the latest", "int",
          "0: off. Otherwise the prestige waits above the target while the Exp Bomb has charges "
          "and prestiges at this level at the latest.", "Prestige", min=0, max=999),
    Field("prestige.after_minutes", "Prestige after minutes", "int",
          "0: off. Otherwise prestige once the run is this many minutes old, whatever the level. "
          "Only while Auto-Prestige is on.", "Prestige", min=0, max=PRESTIGE_AFTER_MINUTES_MAX),
    Field("prestige.at_floor", "Prestige at floor", "int",
          "0: off. Otherwise prestige once the deepest floor reached in this run is this floor, "
          "whatever the level. Only while Auto-Prestige is on.", "Prestige", min=0, max=999),
    Field("floor_mode", "Floor mode", "choice",
          "Who decides the floor (transitional until phase 4). setting: keep today's FLOOR_PRIORITY.",
          "Floor", choices=FLOOR_MODE_CHOICES),
    Field("activities.target_farm", "Target farming", "bool",
          "Farm the bars of an armed target and buy it (workflow Targeted Upgrade).", "Activities"),
    Field("activities.delve", "Deep Delve", "bool",
          "Jump to contract floors and spend Plenty / the Transmuter there (workflow Contracts: Deep Delve).",
          "Activities"),
    # Phase 4a: the floor activities the transitional floor modes stand for.
    # The record derives them from the effective floor mode unless one is
    # overridden here; phase 4b reads these fields instead of the mode.
    Field("activities.star_park", "Star park", "bool",
          "Park on a star floor while the star buff runs, ahead of target farming (owner 2026-12-12).",
          "Activities"),
    Field("activities.star_follow", "Star floors", "bool",
          "Follow the deepest star floor when no buff needs parking, in the strategy's zone.",
          "Activities"),
    Field("activities.vein_spend", "Vein spending", "bool",
          "Move to a floor with veins while the Veinmorpher is in excess and the floor it would hold "
          "has none (owner 2026-12-11, decision i).",
          "Activities"),
    Field("activities.hold", "Hold a floor", "bool",
          "Hold the run's climb floor after it is reached (prestige runs); DEEP_HOLD_FLOOR in "
          "never-prestige runs.",
          "Activities"),
    Field("buy.upgrades", "Buy upgrades", "bool",
          "Let Craft + Buy buy on the Upgrades page. Off: it only crafts.", "Buying"),
    Field("buy.buy_all_passes", "Buy All passes (0 = no limit)", "int",
          "Stored limit for Buy All on World 2 floors: 0 means no limit (econ.buy_all_spent). "
          "Separate from Buy All every pass, which the pets and Happy-Bot floor modes derive.",
          "Buying", min=0, max=1000),
    Field("buy.contracts", "Contract plan", "choice",
          "Contracts buy order: prestige (default), deep (deep-farm build) or fight (damage first, then deep).",
          "Buying", choices=CONTRACT_PLANS),
    Field("buy.contracts_on", "Contract buys", "bool",
          "Run the Contracts buy workflow (Complete and the plan's rows).", "Buying"),
    Field("buy.sell_surplus", "Sell surplus ore", "bool",
          "Sell the World 2 ores an earlier Craft + Buy pass of this run already crafted.", "Buying"),
    Field("buy.prestige_transmuter", "Bomb before prestige", "bool",
          "Put a bomb (Bomb before prestige: which) on auto-fire while the prestige workflow runs.", "Buying"),
    Field("buy.prestige_bomb", "Bomb before prestige: which", "choice",
          "The bomb the prestige workflow puts on auto-fire: transmuter or plenty (Bomb of Plenty).",
          "Buying", choices=PRESTIGE_BOMBS),
    Field("buy.exp_gain_rush", "Exp Gain rush", "bool",
          "Run Craft + Buy every 2 minutes while Exp Gain is below EXP_GAIN_TARGET on Sandcasium floors.",
          "Buying"),
    # Phase 4c: the Chain and drone rows (design 7.3, 7.4 and owner decisions
    # f and j). The old CHAIN_RUN_FLOOR / chain_kept_running / GRAINBOW_CHAIN_SUIT
    # keys stay in the settings file until phase 6 and are retired from the form;
    # the migration carries their explicit values here.
    Field("chain.run_floor", "Chain from floor", "int",
          "0: no floor row (the default below decides). Otherwise Chain runs from this floor down; "
          "a migrated CHAIN_RUN_FLOOR also sets the default to paused, so the old pause above the floor "
          "is kept. Crit-requirement floors always run Chain.",
          "Chain", min=0, max=1000),
    Field("chain.default", "Chain otherwise", "choice",
          "What Chain does when no row applies. Owner 2026-12-11: running unless set.",
          "Chain", choices=CHAIN_STATES),
    Field("chain.always_running", "Chain always running", "bool",
          "Run Chain on every exact floor (the old no-upgrades challenge rule, now a stored row). "
          "It no longer follows the buying switch.",
          "Chain"),
    Field("drones.protocol", "Suit protocol", "choice",
          "Which suits to wear (up to three; with two drone slots, the first two). stars_gold - Plenty in use, "
          "on auto-fire or pulsed by transmute+pulse: Chain Bomber + Midas + Elixir. stars_bars - Plenty "
          "in use: Chain Bomber + Void + Elixir. Both of these - vein farm: Veinseeker + Void + Elixir; star park: "
          "Elixir + Starburst + Void (owner 2026-12-20: Starburst only star parked); otherwise: "
          "Elixir + Void + Veinseeker (not while the slot is unknown). A bomb pulsed by transmute+pulse counts as in use for the Plenty and "
          "Veinmorpher rows of every protocol. el_bear_plus - Elixir + Bomb Bear always, plus Starburst "
          "star parked, Veinseeker on a vein farm, else Frogger; the bomb in use does not matter. "
          "el_bear_void - the same with Void instead of Frogger. "
          "off: no suit changes. Replaces the 4c "
          "'Suit otherwise' / 'Suit while Plenty' / 'Put the suit back' rows.",
          "Drones", choices=SUIT_PROTOCOL_CHOICES),
    # Owner 2026-12-13: "Suspend suit switching (currently don't have fuel so not
    # optimal to switch). I request a new toggle that turns such switching on
    # and off." Off: no suit changes from either actuator (the interim pair
    # switcher and the protocol); the protocol choice is kept for when it is
    # switched back on.
    Field("drones.switching", "Drone swapping", "bool",
          "On: the drone suits are swapped as the suit protocol says. Off: no suit changes at all, "
          "e.g. while there is no drone fuel; the protocol choice is "
          "kept for when it is back on.",
          "Drones"),
    Field("drones.pause_below_floor", "Pause all drones below", "int",
          "0: off (the right toggle always runs). Otherwise all drones are paused on an exactly read "
          "floor below this one (owner 2026-12-12: 55, the first floor where a bomb no longer "
          "one-shots the ore and drones interfere with it). A guessed floor leaves the toggle as it is.",
          "Drones", min=0, max=1000),
)
FIELD_BY_KEY = {field.key: field for field in FIELDS}


# Owner rationale per preset (from DECISION_INVENTORY.md "Conceptual modes the
# owner switches between" and the design's "Today's modes as strategies":
# a preset is a saved set of switches the owner used to flip by hand).
#
# - prestige: the "back to prestige runs" mode (2026-12-07 to 12-10):
#   progression floors, Auto-Prestige at PRESTIGE_TARGET_LEVEL with the
#   PRESTIGE_MAX_LEVEL buffer, two Buy All passes, the prestige contract plan,
#   the Transmuter before the prestige. `floor_mode` "setting" keeps today's
#   FLOOR_PRIORITY so selecting this preset does not move the miner until
#   phase 4 replaces the floor modes.
# - pets: FLOOR_PRIORITY pets (owner 2026-12-10): short runs for Happy-Bot
#   level-ups and the World 2 Dwarf quest (prestige at 160, no max buffer,
#   no Buy All pass limit, Craft + Buy once more before the prestige).
# - happybot: FLOOR_PRIORITY happybot (owner 2026-12-11): pets with shorter
#   runs (prestige at 135) and the Exp Bomb on World 1 floors from
#   HAPPYBOT_EXP_FLOOR / HAPPYBOT_EXP_EXCESS_FLOOR (tools/happybot_model.py).
# - deep: the deep run / deep dive (2026-12-04, 12-11): no prestige,
#   veinmorph floors, Deep Delve for the overflowing resource bombs, the deep
#   contract plan. The live configuration of 2026-12-11 migrates here.
#   DEEP_RESOURCE_BOMBS (owner 2026-12-12: transmuter+plenty | plenty+transmuter |
#   plenty, and no Exp below EXP_MIN_FLOOR) stays a plain setting until phase 3
#   puts it into `bombs.order`; SUIT_SWITCH and the suit pairs are phase 4 rows
#   (plan section 11, "Where new things go").
# - farm: removed (PR 1 of docs/COMBO_ROWS_PLAN.md): it was the Grainbow
#   resource farm (12-04 evening to 12-07, star floors, Grainbow hunting and
#   Deep Delve on cheap floors). A store on it loads as deep, never prestiging.
# - platinize: the Platinize Statues resource run (owner 2026-12-12, after
#   contracts hunting): permanent star tracking on Stone floors 1-8 with the
#   LOWEST inside Stone (owner: "more time on 2 and less on 5; far more of
#   those resources are required"), the Veinmorpher before the resource
#   bombs, no Exp and no prestige. It reads TRANSMUTE_HOLD and the floor
#   bands; it sets no hold mode.
# - leveling: climb with floor Auto and destructive bombs (12-05 15:58), no
#   star floors, no contract jumps, no target farming.
#
# challenge is not built: the design reconstructs it as "extends any" with the
# upgrades off; listed as open in the phase 2 PR.
PRESETS = {
    "prestige": {
        "label": "Prestige runs",
        "note": "A full run that prestiges at a level: target farming, star parks and the buff holds, "
                "Buy All twice, the prestige contract plan.",
        "extends": None,
        "fields": {
            "prestige.rule": "level",
            "prestige.at_level": 160,
            "prestige.latest_level": 185,
            "prestige.after_minutes": 0,
            "prestige.at_floor": 0,
            "floor_mode": "setting",
            "activities.target_farm": True,
            "activities.star_park": True,
            "activities.star_follow": True,
            "activities.vein_spend": True,
            "activities.hold": True,
            "activities.delve": False,
            "buy.upgrades": True,
            "buy.buy_all_passes": 2,
            "buy.contracts": "prestige",
            "buy.contracts_on": True,
            "buy.sell_surplus": False,
            "buy.prestige_transmuter": True,
            "buy.prestige_bomb": "transmuter",
            "buy.exp_gain_rush": True,
            "chain.run_floor": 0,
            "chain.default": "running",
            "chain.always_running": False,
            "drones.protocol": "stars_gold",
            "drones.switching": True,
            "drones.pause_below_floor": DRONE_PAUSE_BELOW_DEFAULT,
            # Owner 2026-12-26: "Veinmorpher should definitely not be on. Not
            # only is plenty prioritised, exp upgrade threshold is also met. So
            # it should be exp and vein is way off." The resource bombs move
            # ahead of the Veinmorpher, as on `pets`, so Plenty carries the
            # climb below the Exp start floor instead of the Veinmorpher taking
            # the slot (`value order: veinmorph -> veinmorph`, live at floor 68
            # on 2026-12-26 08:2x).
            #
            # The Exp Gain gate is OFF for this preset (after_exp_gain 0):
            # the floor tiers are the gate, so Exp takes the slot from
            # excess_from_floor 38 (Exp is always in excess since owner
            # 2026-12-26, "income now exceeds possible expenditure ... for all
            # bombs") instead of from_floor 44. Owner 2026-12-26: "You may
            # switch off the delay for exp bomb use at a level that suits
            # (including before the relevant floor). Just ensure adequate
            # upgrades are being purchased."
            #
            # It replaced the gate at 24, which failed SHUT on an unread level:
            # the level resets to None each run (features/econ.py:102) and only
            # Craft + Buy's row scan sets it, so a 15-min pause at 15:01 on
            # 2026-12-26 left `Exp Gain unread/24` for a whole run - Plenty held
            # the slot, the Exp Bomb fired ~0 times and base PP/h halved to
            # 1.46e+08 from 2.57e+08. `pets` extends this preset and does not
            # override `bombs.exp`, so it inherits the gate-off; `happybot`
            # already had it off. The independent presets (`deep`,
            # `platinize`, `leveling`) set EXP_ORDER_DEFAULT themselves and
            # keep the gate at 24.
            "bombs.order": (("exp", None), ("resource", "excess"),
                            ("veinmorph", None), ("destruct", None)),
            "bombs.park": PRESTIGE_BOMB_PARK,
            # History of the start floor, kept because it explains why the
            # numbers in the changelog move around. 55 was first set for a
            # reason that turned out to be wrong - the apparent fall from 251-262 to 153/155 World 2 upgrades
            # was a counting artefact, because the mid-run row scan was reachable
            # only through the Exp Gain gate and the total counts a row the game
            # hides at its cap only when an earlier scan in the same run saw it
            # (the corrected figures, 259 and 261, are inside the baseline band).
            # The real measured cost of the early start is gold held before the
            # prestige: 6.9e15 and 9.2e15 against 14e15-27e15. The scan now runs
            # once a run regardless of the gate (config/config_workflows.py,
            # econ.w2_rows_unread), so the measurement no longer disappears with
            # it and the next comparison is on real numbers.
            # Arm C, and the end of the World 2-only rule (owner 2026-12-26
            # ~20:00: "I thought this was testing the consequences of removing
            # the rule. Remove permanently. Add back if data indicates drastic
            # cost."). The Exp Bomb now starts in World 1.
            #
            # The rule it replaces was "start the Exp Bomb only after a World 2
            # floor" (owner ~16:05), which produced arm A at 55 and arm B at 43.
            # Those arms are closed: three clean runs at 55 gave 1026 +/- 19
            # contracts and four at 43 gave 996 +/- 32, a 2.9% difference at
            # t ~ 1.4, p ~ 0.2 - no detectable cost, and every run in both arms
            # cleared the 750 the pet levels need by minute 5. The data cannot
            # exclude a real cost of up to about 5%, which is why the owner's
            # "add back if data indicates drastic cost" is the standing
            # condition rather than a closed question. docs/CHANGELOG.md has the
            # per-run table and the two withdrawn measurements.
            #
            # 30 and 22 are the happybot values, but only those two fields are
            # taken: EXP_ORDER_HAPPYBOT also sets floor_estimate_ok=True, which
            # is happybot's floor mode and not part of this change.
            #
            # excess_from_floor is the field that governs the real start, since
            # the Exp stock sits permanently at its cap and the bot is therefore
            # always in the excess tier (features/policy/autofire.py:121). For
            # 22 to do anything, EXP_MIN_FLOOR must be at or below 22: it is 30
            # in the live config/user_settings.json (default 0) and
            # exp_floor_blocked would otherwise make this silently inert. It
            # never bound at 55 or 43, which is why the arms did not expose it.
            "bombs.exp": dict(EXP_ORDER_DEFAULT, after_exp_gain=0,
                              from_floor=30, excess_from_floor=22),
        },
    },
    "pets": {
        "label": "Pets",
        "note": "Short prestige runs for Happy-Bot level-ups and the World 2 Dwarf quest: no Buy All pass limit, "
                "Craft + Buy once more before the prestige.",
        "extends": "prestige",
        "fields": {
            "prestige.at_level": 160,
            "prestige.latest_level": 0,
            "floor_mode": "pets",
            "buy.buy_all_passes": 0,
            "buy.prestige_bomb": "plenty",   # owner 2026-12-14: Plenty, not the Transmuter
            # Owner 2026-12-26: "Plenty is the needed bomb currently, until exp
            # starts" - for the polychrome ores and to finish contracts for the
            # pet quest. Exp keeps the slot first, so Plenty yields the moment
            # Exp can fire; Plenty in excess then outranks the Veinmorpher
            # instead of trailing it. Without this the inherited prestige order
            # put Plenty last and an in-excess Veinmorpher (22.6k charges) took
            # every World 1 floor after a prestige.
            "bombs.order": (("exp", None), ("resource", "excess"),
                            ("veinmorph", None), ("destruct", None)),
        },
    },
    "happybot": {
        "label": "Happy-Bot",
        "note": "Rapid prestige runs for the most level-ups per minute: prestige at 135 and the Exp Bomb on "
                "World 1 floors (HAPPYBOT_EXP_FLOOR / HAPPYBOT_EXP_EXCESS_FLOOR).",
        "extends": "pets",
        "fields": {
            "prestige.at_level": 135,
            "prestige.latest_level": 0,
            "floor_mode": "happybot",
            "bombs.exp": dict(EXP_ORDER_HAPPYBOT),
        },
    },
    "deep": {
        "label": "Deep run",
        "note": "No prestige: climb and hold, veinmorph floors, Deep Delve for the resource bombs, the deep "
                "contract plan. The 2026-12-11 live configuration.",
        "extends": None,
        "fields": {
            "prestige.rule": "never",
            "prestige.at_level": 0,
            "prestige.latest_level": 0,
            "prestige.after_minutes": 0,
            "prestige.at_floor": 0,
            "floor_mode": "veinmorph",
            "activities.target_farm": True,
            "activities.star_park": True,
            "activities.star_follow": True,
            "activities.vein_spend": True,
            "activities.hold": False,
            "activities.delve": True,
            "buy.upgrades": True,
            "buy.buy_all_passes": 0,
            "buy.contracts": "deep",
            "buy.contracts_on": True,
            "buy.sell_surplus": False,
            "buy.prestige_transmuter": False,
            "buy.prestige_bomb": "transmuter",
            "buy.exp_gain_rush": False,
            "chain.run_floor": 0,
            "chain.default": "running",
            "chain.always_running": False,
            "drones.protocol": "stars_gold",
            "drones.switching": True,
            "drones.pause_below_floor": DRONE_PAUSE_BELOW_DEFAULT,
            "bombs.order": DEEP_BOMB_ORDER,
            "bombs.park": (),
            "bombs.exp": dict(EXP_ORDER_DEFAULT),
        },
    },
    "platinize": {
        "label": "Platinize",
        "note": "Platinized statue resource collection after contracts: permanent Stone star tracking on the "
                "lowest floor, Veinmorpher then the resource bombs, no Exp, no prestige.",
        "extends": "deep",
        "fields": {
            "floor_mode": "platinize",
            "activities.target_farm": True,
            "activities.star_park": True,
            "activities.star_follow": True,
            "activities.vein_spend": True,
            "activities.hold": False,
            "activities.delve": False,
            "buy.contracts_on": False,
            "buy.exp_gain_rush": False,
            # Owner 2026-12-12: Veinmorpher first, then the resource bombs.
            # No Exp row. The preset's own floor minimum blocks the 3x-buff
            # Exp row (and any other Exp pick) below floor 60 without relying
            # on the user's EXP_MIN_FLOOR setting; the live `exp_floor_min`
            # uses the higher of the two.
            "bombs.order": (("veinmorph", None), ("resource", "excess"),
                            ("resource", "available")),
            "bombs.park": (),
            "bombs.exp": dict(EXP_ORDER_DEFAULT, min_floor=60),
        },
    },
    "leveling": {
        "label": "Leveling",
        "note": "Climb with floor Auto and destructive bombs: no star floors, no contract jumps, no target "
                "farming, no prestige.",
        "extends": None,
        "fields": {
            "prestige.rule": "never",
            "prestige.at_level": 0,
            "prestige.latest_level": 0,
            "prestige.after_minutes": 0,
            "prestige.at_floor": 0,
            "floor_mode": "leveling",
            "activities.target_farm": False,
            "activities.star_park": False,
            "activities.star_follow": False,
            "activities.vein_spend": False,
            "activities.hold": False,
            "activities.delve": False,
            "buy.upgrades": True,
            "buy.buy_all_passes": 0,
            "buy.contracts": "prestige",
            "buy.contracts_on": True,
            "buy.sell_surplus": False,
            "buy.prestige_transmuter": False,
            "buy.prestige_bomb": "transmuter",
            "buy.exp_gain_rush": True,
            "chain.run_floor": 0,
            "chain.default": "running",
            "chain.always_running": False,
            "drones.protocol": "stars_gold",
            "drones.switching": True,
            "drones.pause_below_floor": DRONE_PAUSE_BELOW_DEFAULT,
            "bombs.order": (("destruct", None),),
            "bombs.park": (),
            "bombs.exp": dict(EXP_ORDER_DEFAULT),
        },
    },
}

# Combo row defaults (docs/COMBO_ROWS_PLAN.md section 4; the model and the
# validation live in features/policy/combos.py). One whole row per activity:
# `star`, `target_ore`, `target_veins` and `other` (everything else, including
# on the way to a star). Every row carries the Transmuter pulse with 0 clicks.
# The drones are taken from each preset's current `drones.protocol` in
# SUIT_PROTOCOLS (all of these presets use stars_gold): star_parked -> `star`,
# vein_farm -> `target_veins`, `always` -> the rest, and the plenty_in_use
# suits where the row's bomb is Plenty. A step that changes the bomb of a
# stars_* protocol the drones depend on also names the drones it needs.
# `farm` is intentionally absent (removed by the Grainbow PR).
_COMBO_PLENTY_SUITS = ("chain", "midas", "elixir")
_COMBO_STAR_SUITS = ("elixir", "starburst", "void")
_COMBO_VEIN_SUITS = ("veinseeker", "void", "elixir")
_COMBO_ALWAYS_SUITS = ("elixir", "void", "veinseeker")


# Owner 2026-12-28, after "Reset all" had silently taken the pulse clicks away:
# "Pulse should always default on." Every preset row pulses the Transmuter and
# clicks from the first floor where a set outlives one bomb round.
COMBO_CLICKS = 4
COMBO_CLICKS_FROM = 43
# Owner 2026-12-28: the two settings that are "almost always the same for all
# roles" belong to the card, not to a row. The clicks every row uses that names
# no `extra` of its own, and the bomb that replaces the Veinmorpher past the
# last vein floor. Stored as `strategy.combo_defaults`; the model, the
# validation and `with_defaults` live in features/policy/combos.py.
COMBO_DEFAULTS = {
    "clicks": COMBO_CLICKS,
    "clicks_from": COMBO_CLICKS_FROM,
    "vein_swap": "plenty",
}


def _combo_row(auto, drones, steps=()):
    """Build one COMBO_ROWS row with its own dict and list objects."""
    # No `extra`: every preset row takes the card's clicks default
    # (COMBO_DEFAULTS, owner 2026-12-28). A row names its own only to override.
    row = {
        "auto": auto,
        "pulse": "transmuter",
        "drones": list(drones),
        "steps": [],
    }
    for step in steps:
        clean = {"from": step["from"]}
        for part in ("auto", "pulse"):
            if part in step:
                clean[part] = step[part]
        if "extra" in step:
            clean["extra"] = dict(step["extra"])
        if "drones" in step:
            clean["drones"] = list(step["drones"])
        row["steps"].append(clean)
    row["steps"].sort(key=lambda step: step["from"])
    return row


def _prestige_combo_rows():
    return {
        "star": _combo_row("plenty", _COMBO_PLENTY_SUITS, [
            {"from": 22, "auto": "exp", "drones": _COMBO_STAR_SUITS}]),
        "target_ore": _combo_row("plenty", _COMBO_PLENTY_SUITS),
        "target_veins": _combo_row("veinmorph", _COMBO_VEIN_SUITS),
        "other": _combo_row("plenty", _COMBO_PLENTY_SUITS, [
            {"from": 22, "auto": "exp", "drones": _COMBO_ALWAYS_SUITS}]),
    }


COMBO_ROWS = {
    "deep": {
        "star": _combo_row("plenty", _COMBO_PLENTY_SUITS),
        "target_ore": _combo_row("plenty", _COMBO_PLENTY_SUITS),
        "target_veins": _combo_row("veinmorph", _COMBO_VEIN_SUITS),
        "other": _combo_row("plenty", _COMBO_PLENTY_SUITS),
    },
    "prestige": _prestige_combo_rows(),
    "pets": _prestige_combo_rows(),
    "happybot": _prestige_combo_rows(),
    "platinize": {
        "star": _combo_row("veinmorph", _COMBO_STAR_SUITS),
        "target_ore": _combo_row("plenty", _COMBO_PLENTY_SUITS),
        "target_veins": _combo_row("veinmorph", _COMBO_VEIN_SUITS),
        "other": _combo_row("veinmorph", _COMBO_ALWAYS_SUITS),
    },
    "leveling": {
        "star": _combo_row("plenty", _COMBO_PLENTY_SUITS),
        "target_ore": _combo_row("plenty", _COMBO_PLENTY_SUITS),
        "target_veins": _combo_row("veinmorph", _COMBO_VEIN_SUITS),
        "other": _combo_row("veinmorph", _COMBO_ALWAYS_SUITS, [
            {"from": 79, "auto": "plenty", "drones": _COMBO_PLENTY_SUITS},
            {"from": 90, "auto": "mega", "drones": _COMBO_ALWAYS_SUITS},
        ]),
    },
}

EMPTY_SECTION = {"active": "deep", "overrides": {}}
# Store schema version. Phase 2 wrote no version (reads as 1); phase 4c adds
# the Chain and drone rows and seeds their per-preset overrides from the old
# settings once, then writes the current version (2 added the Chain and Drones
# rows, 3 added drones.pause_below_floor, 4 replaces drones.suit /
# drones.plenty_suit / drones.chain_restore with drones.protocol and its pair
# rows, 5 adds the combo rows, their previous values and the saved combos:
# `rows`, `rows_previous` and `saved_combos`; 6 adds the card's own settings
# `combo_defaults` and takes the clicks each row repeated out of the stored
# rows where they match it; 7 adds the prestige limits `prestige.after_minutes`
# and `prestige.at_floor` and drops `prestige.mode_level`, see RETIRED_FIELDS).
# The old keys stay in the settings file until phase 6.
STORE_VERSION = 7


def preset(name):
    """The full field dict of one preset, with its parents merged in."""
    if name not in PRESETS:
        raise KeyError(name)
    entry = PRESETS[name]
    fields = dict(preset(entry["extends"])) if entry.get("extends") else {}
    fields.update(entry["fields"])
    return fields


def preset_meta(name):
    entry = PRESETS[name]
    return {"name": name, "label": entry["label"], "note": entry["note"],
            "prestiges": preset(name)["prestige.rule"] != "never",
            "at_level": preset(name)["prestige.at_level"]}


def presets():
    return [preset_meta(name) for name in PRESET_NAMES]


def resolve(name, overrides=None):
    """One preset's field dict with its saved overrides on top (raw values:
    `floor_mode` may still be the "setting" sentinel)."""
    fields = preset(name)
    for key, value in (overrides or {}).items():
        if key in FIELD_BY_KEY:
            fields[key] = value
    if (overrides or {}).get(ARMED_KEY) is True:
        # The owner armed Auto-Prestige on a never preset: level at the
        # preset's own level, or the XP rule at level 0 (decision C).
        at_level = fields.get("prestige.at_level")
        at_level = at_level if isinstance(at_level, int) and not isinstance(at_level, bool) else 0
        fields["prestige.rule"] = "level" if at_level > 0 else "xp"
    if (overrides or {}).get("prestige.rule") == "never":
        # An explicit disarm wins over the marker: a contradictory hand-edited
        # pair reads as never, the safe answer.
        fields["prestige.rule"] = "never"
    # Internal bomb data (bombs.order/park/exp) travels through bomb_data(),
    # not here: resolve() answers exactly the stored field set.
    return {key: fields[key] for key in FIELD_BY_KEY if key in fields}


def bomb_data(name, overrides=None):
    """A preset's internal bomb data (order, park, exp) with any internal
    overrides on top. Separate from `resolve`/`field_names` on purpose: these
    are not stored fields yet, so the dashboard must not offer them (phase 6
    adds an order editor)."""
    data = preset(name)
    for key in INTERNAL_FIELD_KEYS:
        if overrides and key in overrides:
            data[key] = overrides[key]
    return {key: data.get(key) for key in INTERNAL_FIELD_KEYS}


def bomb_entries(value):
    """Normalize a preset's bomb order to ((bomb, stock), ...). Accepts the
    tuples of the presets and the lists a JSON round trip produces."""
    out = []
    for item in value or ():
        if isinstance(item, str):
            bomb, stock = item, None
        elif isinstance(item, dict):
            bomb, stock = item.get("bomb"), item.get("stock")
        elif isinstance(item, (tuple, list)) and item:
            bomb = item[0]
            stock = item[1] if len(item) > 1 else None
        else:
            continue
        if bomb in BOMB_ENTRIES:
            out.append((bomb, stock if stock in STOCK_LEVELS else None))
    return tuple(out)


def suit_protocol(name):
    """The named protocol's entry (label, rows) or None for an unknown name."""
    entry = SUIT_PROTOCOLS.get(str(name or "").strip().lower())
    return dict(entry) if entry else None


def suit_rows(name):
    """A protocol's validated rows: ((condition, (suit, ...)), ...). A row with
    an unknown condition or without two to MAX_SUITS different known suits is
    dropped (the strategy loader warns); an unknown protocol has no rows."""
    entry = suit_protocol(name)
    if entry is None:
        return ()
    out = []
    for row in entry.get("rows") or ():
        if not isinstance(row, (tuple, list)) or len(row) != 2:
            continue
        condition, suits = row[0], row[1]
        if condition not in SUIT_CONDITIONS:
            continue
        if not isinstance(suits, (tuple, list)) or not 2 <= len(suits) <= MAX_SUITS:
            continue
        suits = tuple(str(name) for name in suits)
        if len(set(suits)) != len(suits) or any(name not in SUITS for name in suits):
            continue
        out.append((condition, suits))
    return tuple(out)


def map_retired_suit_rows(fields, preset_name, warnings=None):
    """Phase 4d: a preset's 4c suit rows collapse into `drones.protocol`.

    `drones.suit` "off" means no suit management (protocol "off"), any other
    stored suit means the owner managed the suits and stars_gold is the
    protocol (owner 2026-12-12). `drones.plenty_suit` and
    `drones.chain_restore` are retired: the pair names both suits and the
    Plenty row restores it after a clear. Returns a new dict; the store is
    rewritten at the current STORE_VERSION by the next migration commit."""
    out = dict(fields)
    announce = warnings if isinstance(warnings, list) else None
    for gone in ("drones.plenty_suit", "drones.chain_restore"):
        if gone in out:
            out.pop(gone)
            if announce is not None:
                announce.append(f"strategy.overrides.{preset_name}: {gone} retired in 4d (dropped)")
    if "drones.suit" in out:
        value = out.pop("drones.suit")
        protocol = "off" if str(value).strip().lower() == "off" else "stars_gold"
        out.setdefault("drones.protocol", protocol)
        if announce is not None:
            announce.append(f"strategy.overrides.{preset_name}: drones.suit {value!r} -> "
                            f"drones.protocol {out['drones.protocol']!r}")
    return out


def field_names():
    return [field.key for field in FIELDS]


def _bad(field, value):
    if field.kind == "int":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{field.key}: expected a whole number")
        if isinstance(value, float) and not math.isfinite(value):
            # JSON "-Infinity"/"Infinity"/"NaN" parse to floats; int() would raise
            # OverflowError (a 500) instead of this 400 (review follow-up 3, CR F6).
            raise ValueError(f"{field.key}: expected a whole number")
        if value != int(value):
            raise ValueError(f"{field.key}: expected a whole number")
        value = int(value)
        if (field.min is not None and value < field.min) or (field.max is not None and value > field.max):
            raise ValueError(f"{field.key}: expected {field.min} to {field.max}")
        return value
    if field.kind == "bool":
        if not isinstance(value, bool):
            raise ValueError(f"{field.key}: expected true or false")
        return value
    if field.kind == "choice":
        if not isinstance(value, str) or value not in field.choices:
            raise ValueError(f"{field.key}: expected one of {', '.join(field.choices)}")
        return value
    raise ValueError(f"{field.key}: unknown kind {field.kind!r}")


def check_field(key, value):
    """Validate one dotted field; returns the coerced value or raises ValueError."""
    field = FIELD_BY_KEY.get(key)
    if field is None:
        raise ValueError(f"{key}: unknown strategy field")
    return _bad(field, value)


def _combo_model():
    """The combo rows model, imported late so the policy table can import this
    module at load time without a cycle."""
    from features.policy import combos
    return combos


def _validated_combo_rows(value, key, warnings, strict):
    """One `rows` or `rows_previous` map: {preset: {row: value}}.

    A value that is not an object reads as absent (None). An object keeps
    its key even when every entry is dropped: a broken row inside counts as
    the rows having been set up (docs/COMBO_ROWS_PLAN.md section 11.2)."""
    path = f"strategy.{key}"
    model = _combo_model()
    if not isinstance(value, dict):
        message = f"{path}: expected an object"
        if strict:
            raise ValueError(message)
        warnings.append(message + "; dropped")
        return None
    clean = {}
    for preset_name, row_map in value.items():
        preset_path = f"{path}.{preset_name}"
        if preset_name not in PRESETS:
            if strict:
                raise ValueError(f"{preset_path}: unknown preset")
            warnings.append(f"{preset_path}: unknown preset dropped")
            continue
        if not isinstance(row_map, dict):
            message = f"{preset_path}: expected an object"
            if strict:
                raise ValueError(message)
            warnings.append(message + "; dropped")
            continue
        kept = {}
        for row_id, item in row_map.items():
            row_path = f"{preset_path}.{row_id}"
            if row_id not in model.ROWS:
                if strict:
                    raise ValueError(f"{row_path}: unknown row")
                warnings.append(f"{row_path}: unknown row dropped")
                continue
            try:
                kept[row_id] = model.validate_row(item)
            except ValueError as exc:
                if strict:
                    raise ValueError(f"{row_path}: {exc}") from exc
                warnings.append(f"{row_path}: {exc} (dropped)")
        if kept:
            clean[preset_name] = kept
    return clean


def _validated_combo_defaults(value, warnings, strict):
    """The card's own settings (`combo_defaults`, store version 6).

    Lenient: anything invalid is dropped with a warning and reads as absent,
    which is the repo defaults, so a hand-edited file never leaves the card
    without clicks."""
    model = _combo_model()
    try:
        return model.validate_defaults(value)
    except ValueError as exc:
        message = f"strategy.combo_defaults: {exc}"
        if strict:
            raise ValueError(message) from exc
        warnings.append(message + "; the defaults apply")
        return None


def _validated_saved_combos(value, warnings, strict):
    """The saved combos: [{name, value}] in their display order."""
    path = "strategy.saved_combos"
    model = _combo_model()
    if not isinstance(value, list):
        message = f"{path}: expected a list"
        if strict:
            raise ValueError(message)
        warnings.append(message + "; dropped")
        return None
    clean = []
    seen = set()
    full_warned = False
    for index, item in enumerate(value):
        item_path = f"{path}[{index}]"
        if not isinstance(item, dict):
            message = f"{item_path}: expected an object"
            if strict:
                raise ValueError(message)
            warnings.append(message + "; dropped")
            continue
        extra = set(item) - {"name", "value"}
        if extra:
            message = f"{item_path}: unknown field {sorted(extra)[0]}"
            if strict:
                raise ValueError(message)
            warnings.append(message + "; dropped")
            continue
        try:
            name = model.clean_name(item.get("name"))
        except ValueError as exc:
            message = f"{item_path}.name: {exc}"
            if strict:
                raise ValueError(message)
            warnings.append(message + "; dropped")
            continue
        if name in seen:
            message = f"{item_path}.name: duplicate name {name!r}"
            if strict:
                raise ValueError(message)
            warnings.append(message + "; dropped")
            continue
        try:
            value_row = model.validate_row(item.get("value"))
        except ValueError as exc:
            if strict:
                raise ValueError(f"{item_path}.value: {exc}") from exc
            warnings.append(f"{item_path}: {exc} (dropped)")
            continue
        if len(clean) >= model.MAX_SAVED:
            message = f"{path}: at most {model.MAX_SAVED} saved combos"
            if strict:
                raise ValueError(message)
            if not full_warned:
                warnings.append(message + "; the rest dropped")
                full_warned = True
            continue
        seen.add(name)
        clean.append({"name": name, "value": value_row})
    return clean or None


def validate_section(value):
    """Strict validation for the API: returns the cleaned section or raises."""
    if not isinstance(value, dict):
        raise ValueError("strategy: expected object")
    unknown = set(value) - {"active", "overrides", "version",
                            "rows", "rows_previous", "saved_combos",
                            "combo_defaults"}
    if unknown:
        raise ValueError(f"strategy: unknown field {sorted(unknown)[0]}")
    active = value.get("active")
    if not isinstance(active, str) or active not in PRESETS:
        raise ValueError(f"strategy.active: expected one of {', '.join(PRESET_NAMES)}")
    overrides = value.get("overrides", {})
    if not isinstance(overrides, dict):
        raise ValueError("strategy.overrides: expected object")
    clean = {"active": active, "overrides": {}}
    version = value.get("version")
    if version is not None:
        if isinstance(version, bool) or not isinstance(version, int) \
                or not 1 <= version <= STORE_VERSION:
            raise ValueError(f"strategy.version: expected 1 to {STORE_VERSION}")
        clean["version"] = version
    for preset_name, fields in overrides.items():
        if preset_name not in PRESETS:
            raise ValueError(f"strategy.overrides.{preset_name}: unknown preset")
        if not isinstance(fields, dict):
            raise ValueError(f"strategy.overrides.{preset_name}: expected object")
        kept = {}
        for key, item in fields.items():
            if key == ARMED_KEY:
                if not isinstance(item, bool):
                    raise ValueError(f"{ARMED_KEY}: expected true or false")
                kept[key] = item
            elif key == "prestige.rule":
                # Only the Auto-Prestige switch may write a non-never rule,
                # and it does so through the armed marker.
                if item != "never":
                    raise ValueError("prestige.rule: set it with the Auto-Prestige switch")
                kept[key] = "never"
            else:
                kept[key] = check_field(key, item)
        clean["overrides"][preset_name] = kept
    for key in ("rows", "rows_previous"):
        if key in value:
            rows_clean = _validated_combo_rows(value[key], key, [], strict=True)
            if rows_clean is not None and (key == "rows" or rows_clean):
                clean[key] = rows_clean
    if "saved_combos" in value:
        saved_clean = _validated_saved_combos(value["saved_combos"], [], strict=True)
        if saved_clean:
            clean["saved_combos"] = saved_clean
    if "combo_defaults" in value:
        clean["combo_defaults"] = _validated_combo_defaults(
            value["combo_defaults"], [], strict=True)
    return clean


def normalize_section(value):
    """Lenient validation for loading a hand-edited file: (clean_section,
    warnings). Anything unknown or invalid is dropped and named in a warning;
    a broken section reads as deep with prestige never (plan section 2.2
    item 4: missing or unreadable means never)."""
    warnings = []
    if not isinstance(value, dict):
        return dict(EMPTY_SECTION), ["strategy: expected an object; using deep with prestige never"]
    unknown = set(value) - {"active", "overrides", "version",
                            "rows", "rows_previous", "saved_combos",
                            "combo_defaults"}
    for key in sorted(unknown):
        warnings.append(f"strategy.{key}: unknown field dropped")
    version = value.get("version")
    if version is not None and (isinstance(version, bool) or not isinstance(version, int)
                                or not 1 <= version <= STORE_VERSION):
        warnings.append(f"strategy.version: {version!r} is not 1 to {STORE_VERSION}; dropped")
        version = None
    active = value.get("active")
    force_never = False
    bad_active = False
    if not isinstance(active, str) or active not in PRESETS:
        if active in RETIRED_PRESETS:
            warnings.append(f"strategy.active: preset {active!r} was removed "
                            f"(PR 1, docs/COMBO_ROWS_PLAN.md); using deep")
        else:
            warnings.append(f"strategy.active: unknown preset {active!r}; using deep")
        active = "deep"
        # The fallback must not inherit deep's arming (review follow-up 4,
        # CR F7): an unknown active means an unknown intent.
        force_never = bad_active = True
    clean = {"active": active, "overrides": {}}
    if version is not None:
        clean["version"] = version
    invalid_threshold = set()
    overrides = value.get("overrides", {})
    if not isinstance(overrides, dict):
        warnings.append("strategy.overrides: expected an object; dropped")
        overrides = {}
        # Nothing readable is left about the active preset: never, not the
        # preset's own default (CR F6).
        force_never = True
    for preset_name, fields in overrides.items():
        if preset_name not in PRESETS:
            warnings.append(f"strategy.overrides.{preset_name}: unknown preset dropped")
            continue
        if not isinstance(fields, dict):
            warnings.append(f"strategy.overrides.{preset_name}: expected an object; dropped")
            if preset_name == active:
                force_never = True
            continue
        fields = map_retired_suit_rows(fields, preset_name, warnings)
        kept = {}
        for key, item in fields.items():
            if key in RETIRED_FIELDS:
                # Read and forgotten, whatever the value: nothing reads it, so
                # it can neither arm nor move a prestige. The store upgrade
                # rewrites the section without it.
                warnings.append(f"strategy.overrides.{preset_name}.{key}: retired in store "
                                f"version 7 (prestige.at_level is the one level); dropped")
                continue
            if key == "prestige.rule":
                # A file may only disarm; arming is the owner's dashboard
                # switch. An unreadable value still reads as never, so the
                # preset's own default cannot come back as a surprise.
                if item == "never":
                    kept[key] = "never"
                elif item in PRESTIGE_RULES:
                    warnings.append(
                        f"strategy.overrides.{preset_name}.prestige.rule: "
                        f"{item!r} needs the Auto-Prestige switch (dropped)")
                else:
                    warnings.append(
                        f"strategy.overrides.{preset_name}.prestige.rule: "
                        f"unknown rule {item!r}; using never")
                    kept[key] = "never"
                continue
            if key == ARMED_KEY:
                if isinstance(item, bool):
                    kept[key] = item
                else:
                    warnings.append(
                        f"strategy.overrides.{preset_name}.{ARMED_KEY}: "
                        f"expected true or false (dropped)")
                continue
            try:
                kept[key] = check_field(key, item)
            except ValueError as exc:
                warnings.append(f"strategy.overrides.{preset_name}: {exc} (dropped)")
                if key in THRESHOLD_KEYS:
                    # A present but invalid threshold means an unreadable
                    # value: never, not the preset's own (higher) default, or
                    # prestige could run at the default level (review
                    # follow-up 5, CR F2). An absent key still inherits.
                    invalid_threshold.add(preset_name)
        if kept:
            clean["overrides"][preset_name] = kept
    for preset_name in sorted(invalid_threshold):
        clean["overrides"].setdefault(preset_name, {})["prestige.rule"] = "never"
    for key in ("rows", "rows_previous"):
        if key in value:
            rows_clean = _validated_combo_rows(value[key], key, warnings, strict=False)
            if rows_clean is not None and (key == "rows" or rows_clean):
                clean[key] = rows_clean
    if "saved_combos" in value:
        saved_clean = _validated_saved_combos(value["saved_combos"], warnings, strict=False)
        if saved_clean:
            clean["saved_combos"] = saved_clean
    if "combo_defaults" in value:
        defaults_clean = _validated_combo_defaults(
            value["combo_defaults"], warnings, strict=False)
        if defaults_clean is not None:
            clean["combo_defaults"] = defaults_clean
    if force_never:
        # An explicit never wins over any marker (resolve() applies the same
        # order), so the fallback and a malformed store cannot arm prestige
        # through the preset's own default rule.
        fields = clean["overrides"].setdefault(active, {})
        if bad_active:
            # deep's own marker is not what the unknown name asked for either;
            # a normalized file must not keep a permission nobody granted.
            fields.pop(ARMED_KEY, None)
        fields["prestige.rule"] = "never"
    return clean, warnings


def is_prestiging(section):
    """True when the section's active preset resolves to a prestige rule other
    than never. Used for the switch confirmation; a broken section is never."""
    try:
        fields = resolve(section["active"], section.get("overrides", {}).get(section["active"]))
        return fields["prestige.rule"] != "never"
    except Exception:
        return False
