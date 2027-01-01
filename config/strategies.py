# config/strategies.py - the strategy presets and the declared store schema
"""Strategy presets and the schema of the `strategy` section in
`config/user_settings.json` (docs/archive/ARCHITECTURE_IMPLEMENTATION_PLAN.md section 5,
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
entry: `prestige.source` (from the floor mode), `chain.always_running`
(buy.upgrades), `buy.buy_all_unlimited` / `buy.craft_buy_before_prestige`
(the pets and happybot floor modes) and `buy.before_prestige` (from
`buy.prestige_transmuter` and `buy.prestige_bomb`).

`buy.buy_all_unlimited` (Buy All runs every pass, pets and Happy-Bot) is
not the stored `buy.buy_all_passes` limit: that limit applies elsewhere,
and there 0 also means no limit.

Store version 10 (owner 2027-01-01) makes `activities.star_park` the one
switch for following stars ("Follow stars"). What it follows them for are three
settings of it, any of which is enough: `activities.star_park.super_star`,
`activities.star_park.spawn_rate` and `activities.star_follow` ("Always").
`activities.order` is new: the order of the main activities, which is their
priority (`stars_one_switch` translates an older store).

Store version 8 (simplification plan S2, 2026-12-30) adds the prestige limits
`prestige.after_minutes` and `prestige.at_floor` (both 0: off) and retires
`prestige.mode_level`: one level, `prestige.at_level`, is what the check
prestiges at and what the level watcher asks an earlier check for.

Store version 3 adds `drones.pause_below_floor` (the retired settings key
`DRONE_PAUSE_BELOW_FLOOR`, owner 2026-12-12); version 2 added the Chain and
Drones rows. The migration carries explicit old values as per-preset
overrides and leaves the old keys in the file until phase 6.

Which bomb fires and which suits are worn is not a field here: the combo rows
(`COMBO_ROWS`, `COMBO_DEFAULTS`; features/policy/combos.py) decide both, one
row per situation. The bomb order, the star-park order, the Exp tiers, the
suit protocols and the `vein_spend` activity went with the old rules (PR 5 of
docs/COMBO_ROWS_PLAN.md); `RETIRED_FIELD_KEYS` names the stored keys that
load quietly and are written no more.
"""
from dataclasses import dataclass
import math

from game.zones import ULTRA_CRIT_FIRST_FLOOR

# ---- The dissolved floor modes (docs/SIMPLIFY_PLAN.md S3b, old phase R6) ----
#
# Until store version 9 a preset carried a `floor_mode` (the old setting
# FLOOR_PRIORITY), and the floor code branched on its name. Each branch is a
# stored parameter now (the fields below); these tables are only what a store
# written before version 9 is translated with (`dissolve_floor_mode`). Nothing
# at runtime reads a mode.
LEGACY_FLOOR_MODES = ("progression", "stars", "contracts", "leveling",
                      "veinmorph", "pets", "happybot", "delve_stars", "platinize")
# "setting" kept the old FLOOR_PRIORITY value; that key left the settings
# module in phase 6, so it has read as "contracts" ever since.
LEGACY_FLOOR_MODE_DEFAULT = "contracts"
# The activity switches a saved mode supplied when no switch was saved.
_STAR = {"star_park": True, "star_follow": True, "hold": False}
_CLIMB_HOLD = {"star_park": True, "star_follow": True, "hold": True}
LEGACY_FLOOR_MODE_ACTIVITIES = {
    "progression": _CLIMB_HOLD,
    "pets": _CLIMB_HOLD,
    "happybot": _CLIMB_HOLD,
    "stars": _STAR,
    "veinmorph": _STAR,
    "delve_stars": _STAR,
    "contracts": {"star_park": True, "star_follow": False, "hold": False},
    "leveling": {"star_park": False, "star_follow": False, "hold": False},
    "platinize": _STAR,
}
# The branches, as sets of modes.
LEGACY_CLIMB_FIRST = ("progression", "pets", "happybot")        # stars and the hold only after the climb
LEGACY_PARK_FOLLOWS = ("stars", "platinize", "veinmorph", "delve_stars")   # a buff follows the deepest star
LEGACY_NO_STAR_FOLLOW = ("contracts", "leveling")              # star following vetoed
LEGACY_DELVE = ("contracts", "delve_stars", "veinmorph")       # Deep Delve allowed
LEGACY_EVERY_PASS = ("pets", "happybot")                       # Buy All on every pass
# The mode and the switches each preset had before version 9.
LEGACY_PRESET_FLOOR_MODE = {"prestige": "contracts", "pets": "pets", "happybot": "happybot",
                            "deep": "veinmorph", "platinize": "platinize", "leveling": "leveling"}
LEGACY_PRESET_ACTIVITIES = {
    "prestige": {"star_park": True, "star_follow": True, "hold": True, "delve": False},
    "pets": {"star_park": True, "star_follow": True, "hold": True, "delve": False},
    "happybot": {"star_park": True, "star_follow": True, "hold": True, "delve": False},
    "deep": {"star_park": True, "star_follow": True, "hold": False, "delve": True},
    "platinize": {"star_park": True, "star_follow": True, "hold": False, "delve": False},
    "leveling": {"star_park": False, "star_follow": False, "hold": False, "delve": False},
}
ACTIVITY_FIELDS = (("activities.star_park", "star_park"),
                   ("activities.star_follow", "star_follow"),
                   ("activities.hold", "hold"))
# The star buffs the HUD shows, and the field that says whether stars are
# followed for it (owner 2027-01-01). features/floor_buffs.py reads the icons.
STAR_BUFF_FIELDS = (("activities.star_park.super_star", "super"),
                    ("activities.star_park.spawn_rate", "spawn"))
STAR_BUFFS = tuple(buff for _key, buff in STAR_BUFF_FIELDS)
# The main activities: what the miner can be taken for, one at a time. The
# field `activities.order` holds these keys, first = gets the miner first. The
# names are the ones features/policy/activities.py uses; "star_park" stands for
# both star activities there (buff and always).
MAIN_ACTIVITIES = (("activities.star_park", "star_park"),
                   ("activities.target_farm", "target_farm"),
                   ("activities.delve", "delve"),
                   ("activities.hold", "hold"))
ORDER_FIELD = "activities.order"
DEFAULT_ORDER = tuple(key for key, _activity in MAIN_ACTIVITIES)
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

# Stored override keys an older store may carry and this one no longer has.
# They load without a warning and are not written back (store version 7):
# `drones.protocol` and the 4c suit rows before it (the combo row's `drones`
# decide the suits), and `activities.vein_spend` (the activity is gone).
# Store version 8 adds `prestige.mode_level` (the floor mode's own level,
# pets and Happy-Bot): it merged into `prestige.at_level`. The check always
# prestiged at `at_level`, so the saved `at_level` stays and the second number
# is dropped on the read, whatever its value; nothing reads it, so it can
# neither arm nor move a prestige.
# Store version 9 dissolves `floor_mode` into the parameters it stood for
# (`dissolve_floor_mode`); the key itself is dropped after the translation.
RETIRED_FIELD_KEYS = ("drones.protocol", "drones.suit", "drones.plenty_suit",
                      "drones.chain_restore", "activities.vein_spend",
                      "prestige.mode_level", "floor_mode",
                      # S3c: the Exp Gain rush has no switch of its own; an Exp
                      # Gain target above 0 (setting EXP_GAIN_TARGET) is the switch.
                      "buy.exp_gain_rush")
CHAIN_STATES = ("running", "paused")
# Owner 2026-12-12: the first floor where a bomb no longer one-shots the ore
# ("Ultra crit+ only"), so all drones pause below it.
# The preset default and the value an absent old DRONE_PAUSE_BELOW_FLOOR
# adopts; an explicit 0 keeps the old always-running rule.
DRONE_PAUSE_BELOW_DEFAULT = ULTRA_CRIT_FIRST_FLOOR

PRESTIGE_AFTER_MINUTES_MAX = 10080   # one week


@dataclass(frozen=True)
class Field:
    """One stored strategy field (the dashboard form is generated from these)."""
    key: str                      # dotted name in the store
    label: str
    kind: str                     # int | bool | choice | order
    hint: str
    group: str
    min: int | None = None
    max: int | None = None
    choices: tuple = ()
    editable: bool = True         # False: only the Auto-Prestige switch writes it
    of: str = ""                  # the row a short label belongs to ("Always" of "Follow stars")

    def field_dict(self):
        """JSON-safe description (same shape as registry.field)."""
        out = {"key": self.key, "label": self.label, "kind": self.kind, "hint": self.hint,
               "group": self.group, "editable": self.editable}
        if self.kind == "int":
            out["min"], out["max"] = self.min, self.max
        if self.kind == "choice":
            out["choices"] = list(self.choices)
        if self.kind == "order":
            out["tag_names"] = {key: FIELD_BY_KEY[key].label for key in self.choices}
        if self.of:
            out["of"] = self.of
        return out


# Names and descriptions are the dashboard's (docs/SIMPLIFY_PLAN.md section 3,
# owner decision 5): what the owner reads, not how it is built. `group` is the
# section the field belongs to; `LAYOUT` below says where each is shown.
FIELDS = (
    # The rule is not editable as a field: only the Prestige switch (or the
    # preset itself) sets it (plan section 5 task 5, coordinator decision C).
    Field("prestige.rule", "Prestige rule", "choice", "never, level or xp", "Prestige",
          choices=PRESTIGE_RULES, editable=False),
    Field("prestige.at_level", "At level", "int",
          "Prestige at this level. 0: by the XP bar instead of a level.", "Prestige",
          min=0, max=999),
    Field("prestige.latest_level", "At the latest, level", "int",
          "Above its level the prestige waits while the Exp Bomb has charges, but no longer than "
          "to this level. 0: off.", "Prestige", min=0, max=999),
    Field("prestige.after_minutes", "After minutes", "int",
          "Prestige once the run is this many minutes old, whatever the level. 0: off.",
          "Prestige", min=0, max=PRESTIGE_AFTER_MINUTES_MAX),
    Field("prestige.at_floor", "At floor", "int",
          "Prestige once this run has reached this floor, whatever the level. 0: off.", "Prestige", min=0, max=999),
    Field("activities.target_farm", "Build targets", "bool",
          "Farm what the next target costs, then buy it.", "Activities"),
    Field("activities.delve", "Contract farming", "bool",
          "Jump to contract floors and clear them.", "Contracts"),
    Field(ORDER_FIELD, "Order of the activities", "order",
          "Which one gets the miner when more than one wants it.", "Activities",
          choices=DEFAULT_ORDER),
    # Following stars is one switch with three rules, any of which is enough
    # (owner 2027-01-01). The record turns them into the two star activities:
    # star_park (for a buff) and star_follow (always).
    Field("activities.star_park", "Follow stars", "bool",
          "Move to the best star floor while at least one rule below applies.", "Stars"),
    Field("activities.star_park.super_star", "Super star buff", "bool",
          "While the 3x Super Star buff runs.", "Stars", of="Follow stars"),
    Field("activities.star_park.spawn_rate", "Star spawn rate buff", "bool",
          "While the 2x star spawn rate buff (the telescope) runs.", "Stars", of="Follow stars"),
    Field("activities.star_follow", "Always", "bool",
          "Also without a buff.", "Stars", of="Follow stars"),
    # The parameters the floor modes stood for (store version 9).
    Field("activities.star_follow.after_climb", "Climb first, then stars", "bool",
          "Always waits until the run has reached the floor under Climb to floor, and does not "
          "apply to a run that prestiges. The buffs do not wait.", "Stars"),
    Field("activities.star_park.follow", "Keep moving during a buff", "bool",
          "While a star buff runs, keep moving to the best star floor. Off: stay on the star "
          "floor parked on (floor 19 or deeper).", "Stars"),
    Field("stars.lowest_stone", "Lowest Stone floor", "bool",
          "Go to the lowest star floor of the Stone zone, whatever the list below says.",
          "Stars"),
    Field("activities.hold", "Hold a floor", "bool",
          "Stay on one floor. A run that prestiges stays on the floor under Climb to floor "
          "(Follow stars) once it is there.",
          "Activities"),
    Field("activities.hold.floor", "Hold floor", "int",
          "The floor to stay on in a run that never prestiges. 0: none.",
          "Activities", min=0, max=1000),
    Field("buy.upgrades", "Buy upgrades", "bool",
          "Buy on the Upgrades page during Craft + Buy. Off: craft only.", "Buying"),
    Field("buy.buy_all_passes", "Buy All passes (0 = no limit)", "int",
          "How many Craft + Buy passes of a run may use Buy All on World 2 floors. 0: no limit.",
          "Buying", min=0, max=1000),
    Field("buy.every_pass", "Buy All every pass", "bool",
          "Use Buy All on every Craft + Buy pass, whatever the limit above, and run Craft + Buy "
          "once more before a prestige.", "Buying"),
    Field("buy.contracts", "Contract plan", "choice",
          "Which contract upgrades are bought first.",
          "Contracts", choices=CONTRACT_PLANS),
    Field("buy.contracts_on", "Contract buys", "bool",
          "Complete contracts and buy the plan's rows.", "Contracts"),
    Field("buy.sell_surplus", "Sell surplus ore", "bool",
          "Sell ore the run has no further use for.", "Buying"),
    Field("buy.prestige_transmuter", "Bomb before prestige", "bool",
          "Put a bomb on auto-fire while the prestige runs.", "Prestige"),
    Field("buy.prestige_bomb", "Bomb before prestige: which", "choice",
          "Which bomb that is.",
          "Prestige", choices=PRESTIGE_BOMBS),
    # The Chain rows (design 7.3). The dashboard shows them as one control,
    # `chain.mode` below; the three stored fields stay.
    Field("chain.run_floor", "Chain from floor", "int",
          "0: no floor row. Otherwise Chain runs from this floor down.",
          "Chain and drones", min=0, max=1000),
    Field("chain.default", "Chain otherwise", "choice",
          "What Chain does when no row applies.",
          "Chain and drones", choices=CHAIN_STATES),
    Field("chain.always_running", "Chain always running", "bool",
          "Run Chain on every exact floor.",
          "Chain and drones"),
    # Owner 2026-12-13: "Suspend suit switching (currently don't have fuel so not
    # optimal to switch). I request a new toggle that turns such switching on
    # and off." Off: no suit changes at all; the combo rows keep their drones
    # for when it is switched back on. Shown on the Bombs page only.
    Field("drones.switching", "Drone swapping", "bool",
          "Change drone suits as the rows on the Bombs page say. Off: no suit changes at all.",
          "Chain and drones"),
    Field("drones.pause_below_floor", "Pause all drones below floor", "int",
          "All drones pause on floors before this one. 0: never.",
          "Chain and drones", min=0, max=1000),
)
FIELD_BY_KEY = {field.key: field for field in FIELDS}


# ---- Where the dashboard shows each field (docs/SIMPLIFY_PLAN.md section 3) ----
#
# One stored value per switch: on the Run page, with the settings of its
# activity under it. The Targets page repeats the Build targets switch.
#
# Three rows are controls over stored fields, not fields of their own:
# - `prestige.on`: the Prestige switch. On is the preset's rule (or the owner's
#   arming of a preset that never prestiges), off is `prestige.rule` never.
# - `sell.mode`: off / surplus / targets over `buy.sell_surplus` and the
#   setting SELL_MODE.
# - `chain.mode`: running / paused / running from a floor over the three
#   `chain.*` fields.
CONTROL_PRESTIGE = "prestige.on"
CONTROL_SELL = "sell.mode"
CONTROL_CHAIN = "chain.mode"
CONTROL_KEYS = (CONTROL_PRESTIGE, CONTROL_SELL, CONTROL_CHAIN)
SELL_MODES = ("off", "surplus", "targets")
CHAIN_MODES = ("running", "paused", "from_floor")
CONTROL_TEXT = {
    CONTROL_PRESTIGE: ("Prestige", "Prestige by itself when the rule below is met."),
    CONTROL_SELL: ("Sell surplus ore",
                   "Sell ore this run no longer needs. Bar goals first: an ore with a goal in "
                   "Settings, Selling is sold only once you have that many bars."),
    CONTROL_CHAIN: ("Chain", "Run the Chain bomb always, never, or from a floor down. "
                             "Floors with a crit requirement always run it."),
}
# The stored fields each control stands for (they have no row of their own).
CONTROL_FIELDS = {
    CONTROL_PRESTIGE: ("prestige.rule",),
    CONTROL_SELL: ("buy.sell_surplus",),
    CONTROL_CHAIN: ("chain.default", "chain.run_floor", "chain.always_running"),
}
# Fields without a row: Drone swapping is on the Bombs page only, and the order
# of the activities is the order of their rows.
SHOWN_ELSEWHERE = ("drones.switching", ORDER_FIELD)

# The Run page: a row, then the settings it opens (field keys). Every row and
# setting is here once. Three groups (owner 2027-01-01):
# - activities: what the miner can be taken for, one at a time. Shown in the
#   order of `activities.order`, which the owner changes by dragging.
# - routines: what the bot does beside the activity it is on.
# - settings: how it plays; they start nothing themselves.
LAYOUT_GROUPS = ("activities", "routines", "settings")
LAYOUT = {
    "activities": (
        ("activities.star_park", ("activities.star_park.super_star", "activities.star_park.spawn_rate",
                                  "activities.star_follow", "activities.star_follow.after_climb",
                                  "activities.star_park.follow", "stars.lowest_stone")),
        ("activities.target_farm", ()),
        ("activities.delve", ()),
        ("activities.hold", ("activities.hold.floor",)),
    ),
    "routines": (
        ("buy.contracts_on", ("buy.contracts",)),
        (CONTROL_PRESTIGE, ("prestige.at_level", "prestige.latest_level", "prestige.after_minutes",
                            "prestige.at_floor", "buy.prestige_transmuter", "buy.prestige_bomb")),
        ("buy.upgrades", ("buy.buy_all_passes", "buy.every_pass")),
        (CONTROL_SELL, ()),
    ),
    "settings": (
        (CONTROL_CHAIN, ()),
        ("drones.pause_below_floor", ()),
    ),
}
# The row that also opens the quick settings of a place (config/registry.py QUICK_PLACE).
LAYOUT_PLACES = {"activities.star_park": "stars", CONTROL_PRESTIGE: "prestige", "buy.upgrades": "buying"}
# What the dashboard calls a choice, where the stored word does not say it.
CHOICE_NAMES = {
    CONTROL_SELL: {"off": "Off", "surplus": "Sell all of it", "targets": "Bar goals first"},
    CONTROL_CHAIN: {"running": "Always", "paused": "Never", "from_floor": "From a floor"},
    "buy.contracts": {"prestige": "Prestige runs", "deep": "Deep runs", "fight": "Damage first"},
    "buy.prestige_bomb": {"transmuter": "Transmuter", "plenty": "Plenty"},
}


def chain_mode(default, run_floor, always_running):
    """The one Chain control's value for the three stored fields, by what the
    Chain table does with them (features/policy/chain.py): a floor row only
    matters under a paused default."""
    if always_running or default != "paused":
        return "running"
    return "from_floor" if int(run_floor or 0) > 0 else "paused"


def chain_fields(mode, floor=0):
    """The three stored fields for a Chain control value."""
    if mode not in CHAIN_MODES:
        raise ValueError(f"chain.mode: expected one of {', '.join(CHAIN_MODES)}")
    if mode == "running":
        return {"chain.default": "running", "chain.run_floor": 0, "chain.always_running": False}
    if mode == "paused":
        return {"chain.default": "paused", "chain.run_floor": 0, "chain.always_running": False}
    floor = check_field("chain.run_floor", floor)
    if floor <= 0:
        raise ValueError("chain.mode: running from a floor needs a floor from 1 to 1000")
    return {"chain.default": "paused", "chain.run_floor": floor, "chain.always_running": False}


# Owner rationale per preset (from docs/archive/DECISION_INVENTORY.md "Conceptual modes the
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
# - farm: removed (PR 1 of docs/COMBO_ROWS_PLAN.md): it was the Grainbow
#   resource farm (12-04 evening to 12-07, star floors, Grainbow hunting and
#   Deep Delve on cheap floors). A store on it loads as deep, never prestiging.
# - platinize: the Platinize Statues resource run (owner 2026-12-12, after
#   contracts hunting): permanent star tracking on Stone floors 1-8 with the
#   LOWEST inside Stone (owner: "more time on 2 and less on 5; far more of
#   those resources are required"), no prestige. Its bombs are its combo rows.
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
            "activities.order": list(DEFAULT_ORDER),
            "activities.target_farm": True,
            "activities.star_park": True,
            "activities.star_park.super_star": True,
            "activities.star_park.spawn_rate": True,
            "activities.star_park.follow": False,
            # Star following was vetoed by the old contracts floor mode.
            "activities.star_follow": False,
            "activities.star_follow.after_climb": False,
            "stars.lowest_stone": False,
            "activities.hold": True,
            "activities.hold.floor": 0,
            "activities.delve": False,
            "buy.upgrades": True,
            "buy.buy_all_passes": 2,
            "buy.every_pass": False,
            "buy.contracts": "prestige",
            "buy.contracts_on": True,
            "buy.sell_surplus": False,
            "buy.prestige_transmuter": True,
            "buy.prestige_bomb": "transmuter",
            "chain.run_floor": 0,
            "chain.default": "running",
            "chain.always_running": False,
            "drones.switching": True,
            "drones.pause_below_floor": DRONE_PAUSE_BELOW_DEFAULT,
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
            # The old pets floor mode: climb first, then stars; Buy All every pass.
            "activities.star_follow": True,
            "activities.star_follow.after_climb": True,
            "buy.every_pass": True,
            "buy.buy_all_passes": 0,
            "buy.prestige_bomb": "plenty",   # owner 2026-12-14: Plenty, not the Transmuter
        },
    },
    "happybot": {
        "label": "Happy-Bot",
        "note": "Rapid prestige runs for the most level-ups per minute: prestige at 135 and the Exp Bomb "
                "from World 1 floors (its Bombs & drones rows).",
        "extends": "pets",
        "fields": {
            "prestige.at_level": 135,
            "prestige.latest_level": 0,
        },
    },
    "deep": {
        "label": "Deep run",
        "note": "No prestige: follow the star floors, Deep Delve for the resource bombs, the deep "
                "contract plan.",
        "extends": None,
        "fields": {
            "prestige.rule": "never",
            "prestige.at_level": 0,
            "prestige.latest_level": 0,
            "prestige.after_minutes": 0,
            "prestige.at_floor": 0,
            "activities.order": list(DEFAULT_ORDER),
            "activities.target_farm": True,
            "activities.star_park": True,
            "activities.star_park.super_star": True,
            "activities.star_park.spawn_rate": True,
            "activities.star_park.follow": True,
            "activities.star_follow": True,
            "activities.star_follow.after_climb": False,
            "stars.lowest_stone": False,
            "activities.hold": False,
            "activities.hold.floor": 0,
            "activities.delve": True,
            "buy.upgrades": True,
            "buy.buy_all_passes": 0,
            "buy.every_pass": False,
            "buy.contracts": "deep",
            "buy.contracts_on": True,
            "buy.sell_surplus": False,
            "buy.prestige_transmuter": False,
            "buy.prestige_bomb": "transmuter",
            "chain.run_floor": 0,
            "chain.default": "running",
            "chain.always_running": False,
            "drones.switching": True,
            "drones.pause_below_floor": DRONE_PAUSE_BELOW_DEFAULT,
        },
    },
    "platinize": {
        "label": "Platinize",
        "note": "Platinized statue resource collection after contracts: permanent Stone star tracking on the "
                "lowest floor, no prestige.",
        "extends": "deep",
        "fields": {
            "stars.lowest_stone": True,
            "activities.target_farm": True,
            "activities.star_park": True,
            "activities.star_follow": True,
            "activities.hold": False,
            "activities.delve": False,
            "buy.contracts_on": False,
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
            "activities.order": list(DEFAULT_ORDER),
            "activities.target_farm": False,
            "activities.star_park": False,
            "activities.star_park.super_star": True,
            "activities.star_park.spawn_rate": True,
            "activities.star_park.follow": False,
            "activities.star_follow": False,
            "activities.star_follow.after_climb": False,
            "stars.lowest_stone": False,
            "activities.hold": False,
            "activities.hold.floor": 0,
            "activities.delve": False,
            "buy.upgrades": True,
            "buy.buy_all_passes": 0,
            "buy.every_pass": False,
            "buy.contracts": "prestige",
            "buy.contracts_on": True,
            "buy.sell_surplus": False,
            "buy.prestige_transmuter": False,
            "buy.prestige_bomb": "transmuter",
            "chain.run_floor": 0,
            "chain.default": "running",
            "chain.always_running": False,
            "drones.switching": True,
            "drones.pause_below_floor": DRONE_PAUSE_BELOW_DEFAULT,
        },
    },
}

# Combo row defaults (docs/COMBO_ROWS_PLAN.md section 4; the model and the
# validation live in features/policy/combos.py). One whole row per activity:
# `star`, `target_ore`, `target_veins` and `other` (everything else, including
# on the way to a star). Every row carries the Transmuter pulse with 0 clicks.
# The drones are the suits the retired `stars_gold` protocol wore (every
# preset used it): its star-parked trio on `star`, its vein-farm trio on
# `target_veins`, its Plenty trio where the row's bomb is Plenty and its
# "always" trio on the rest. A step that changes the bomb to or from Plenty
# also names the drones that go with it.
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
# rows where they match it; 7 drops RETIRED_FIELD_KEYS: the suit protocol and
# the vein_spend activity, PR 5 of docs/COMBO_ROWS_PLAN.md; 8 adds the prestige
# limits `prestige.after_minutes` and `prestige.at_floor` and drops
# `prestige.mode_level`, see RETIRED_FIELD_KEYS; 9 dissolves the floor modes;
# 10 makes `activities.star_park` the one switch for following stars and adds
# its two buff rules and `activities.order`).
STORE_VERSION = 10
# The first store version without floor modes. A section read at an older
# version is translated on the read (`normalize_section`); a write of such a
# section carries this version, so it is never translated twice.
FLOOR_MODE_DISSOLVED_VERSION = 9
# The first store version where `activities.star_park` is the one star switch.
STARS_ONE_SWITCH_VERSION = 10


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
    """One preset's field dict with its saved overrides on top."""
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
    return {key: fields[key] for key in FIELD_BY_KEY if key in fields}


def legacy_floor_mode(value):
    """A stored `floor_mode` value as one of the old modes."""
    value = str(value).strip().lower()
    return value if value in LEGACY_FLOOR_MODES else LEGACY_FLOOR_MODE_DEFAULT


def dissolve_floor_mode(fields, preset_name):
    """One preset's overrides from a store older than version 9, with the
    floor mode written out as the parameters it stood for. Returns a new dict
    without `floor_mode`; pure, and exact for every mode (the parity grid in
    tests/floor_mode_parity.py).

    What the mode-based code did, and where it goes:
    - a saved mode supplied the star and hold switches that were not saved
      themselves; they are written out;
    - `contracts` and `leveling` vetoed star following, every mode but
      `contracts`, `delve_stars` and `veinmorph` vetoed Deep Delve: the
      switch is written off;
    - `progression`, `pets` and `happybot` followed stars and held the climb
      floor only after the climb: `activities.star_follow.after_climb`;
    - `stars`, `platinize`, `veinmorph` and `delve_stars` kept moving to the
      deepest star during a buff: `activities.star_park.follow`;
    - `pets` and `happybot` used Buy All on every pass: `buy.every_pass`;
    - `platinize` took the lowest Stone floor: `stars.lowest_stone`.
    A value that equals the preset's own is not stored."""
    fields = dict(fields)
    overridden = "floor_mode" in fields
    mode = (legacy_floor_mode(fields.pop("floor_mode")) if overridden
            else LEGACY_PRESET_FLOOR_MODE.get(preset_name, LEGACY_FLOOR_MODE_DEFAULT))
    own = LEGACY_PRESET_ACTIVITIES.get(preset_name, LEGACY_PRESET_ACTIVITIES["deep"])
    from_mode = LEGACY_FLOOR_MODE_ACTIVITIES[mode]
    wanted = {}
    for key, activity in ACTIVITY_FIELDS:
        if key in fields:
            wanted[key] = fields[key] is True
        else:
            wanted[key] = bool(from_mode[activity] if overridden else own[activity])
    if mode in LEGACY_NO_STAR_FOLLOW:
        wanted["activities.star_follow"] = False
    delve = fields["activities.delve"] is True if "activities.delve" in fields else own["delve"]
    wanted["activities.delve"] = bool(delve and mode in LEGACY_DELVE)
    wanted["activities.star_follow.after_climb"] = mode in LEGACY_CLIMB_FIRST
    # `leveling` with Star park switched on by hand followed during the buff
    # (its one activity branch); with the park off the flag only sets the
    # park's floor minimum, which the mode kept at 19.
    wanted["activities.star_park.follow"] = (
        mode in LEGACY_PARK_FOLLOWS
        or (mode == "leveling" and wanted["activities.star_park"]))
    wanted["buy.every_pass"] = mode in LEGACY_EVERY_PASS
    wanted["stars.lowest_stone"] = mode == "platinize"
    base = preset(preset_name) if preset_name in PRESETS else preset("deep")
    for key, value in wanted.items():
        if value == base[key]:
            fields.pop(key, None)
        else:
            fields[key] = value
    return fields


def stars_one_switch(fields, preset_name):
    """One preset's overrides from a store older than version 10, where
    "Park on star buffs" and "Follow star floors" were two switches of their
    own. Returns a new dict; pure.

    Only one combination reads differently now: following on with the buff park
    off. It becomes the one switch on with the rule Always and neither buff.
    The order of the activities is not translated: the owner chose stars before
    targets for every strategy (2027-01-01), also with Always."""
    fields = dict(fields)
    base = preset(preset_name) if preset_name in PRESETS else preset("deep")
    park = fields.get("activities.star_park", base["activities.star_park"])
    follow = fields.get("activities.star_follow", base["activities.star_follow"])
    if park is False and follow is True:
        wanted = {"activities.star_park": True, **{key: False for key, _buff in STAR_BUFF_FIELDS}}
        for key, value in wanted.items():
            if value == base[key]:
                fields.pop(key, None)
            else:
                fields[key] = value
    return fields


def drop_retired_fields(fields, preset_name, warnings=None, rows_set_up=True):
    """One preset's overrides without RETIRED_FIELD_KEYS. Returns a new dict.

    The retired keys are dropped quietly: every store written before version
    7 may carry them, and a warning on each start would only be noise. One
    value still means something and is carried over: a suit protocol (or the
    4c suit row before it) of "off" said "never change the suits". On a store
    whose combo rows were never set up (`rows_set_up` False) that becomes
    `drones.switching` false, unless the preset already says. With rows set
    up, the rows' own drones ("leave" included) already carry the owner's
    choice, so nothing is added."""
    out = {key: value for key, value in fields.items() if key not in RETIRED_FIELD_KEYS}
    off = any(str(fields.get(key)).strip().lower() == "off"
              for key in ("drones.protocol", "drones.suit") if key in fields)
    if off and not rows_set_up and "drones.switching" not in out:
        out["drones.switching"] = False
        if isinstance(warnings, list):
            warnings.append(f"strategy.overrides.{preset_name}: the suit protocol was off -> "
                            f"drones.switching false (the rows decide the suits now)")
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
    if field.kind == "order":
        # Every activity exactly once: a list that lost one would rank it nowhere.
        if not isinstance(value, (list, tuple)) or not all(isinstance(item, str) for item in value) \
                or sorted(value) != sorted(field.choices):
            raise ValueError(f"{field.key}: expected each of {', '.join(field.choices)} once")
        return list(value)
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
    # A store older than version 9 still means its floor modes: every preset
    # is read through `dissolve_floor_mode`, also one without a saved mode
    # (its old mode vetoed switches that are plain switches now). The file
    # keeps its version until the store upgrade writes the translation.
    dissolve = (version or 1) < FLOOR_MODE_DISSOLVED_VERSION
    for preset_name, fields in overrides.items():
        if preset_name not in PRESETS:
            warnings.append(f"strategy.overrides.{preset_name}: unknown preset dropped")
            continue
        if not isinstance(fields, dict):
            warnings.append(f"strategy.overrides.{preset_name}: expected an object; dropped")
            if preset_name == active:
                force_never = True
            continue
        if dissolve:
            fields = dissolve_floor_mode(fields, preset_name)
        if (version or 1) < STARS_ONE_SWITCH_VERSION:
            fields = stars_one_switch(fields, preset_name)
        fields = drop_retired_fields(fields, preset_name, warnings,
                                     rows_set_up=isinstance(value.get("rows"), dict))
        kept = {}
        for key, item in fields.items():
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
