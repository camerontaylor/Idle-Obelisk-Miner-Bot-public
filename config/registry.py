"""Declarative settings registry (experiment): one row per setting.

A migrated section is declared here once and everything else is generated:

* the module-level default in ``config.settings`` (``install_defaults``),
* the validation rule in ``config.validation.SETTINGS`` (``validation.rule_for``),
* the override application in ``config.user_overrides`` (``apply_overrides``),
* the ``/api/config/settings`` defaults (``web.config_api.settings_defaults``),
* ``/api/config/schema`` (``schema``) and with it the dashboard form
  (``web/static/js/dashboard-settings.js``: label, note, hint, unit, select).

This module is pure data: it imports nothing from the project, so settings,
validation, the API and the tests can all import it without cycles or side
effects. Sections not listed here still use the hand-written path; see
"Adding a setting" in docs/DEVELOPMENT_NOTES.md.
"""
from dataclasses import dataclass, replace

KINDS = ("int", "float", "bool", "choice", "text")


@dataclass(frozen=True)
class Setting:
    key: str                      # name in config.settings and in user_settings.json
    section: str                  # user_settings.json section (and dashboard card)
    default: object
    kind: str                     # int | float | bool | choice | text
    min: float | None = None      # inclusive lower bound (int/float)
    max: float | None = None      # inclusive upper bound (int/float)
    choices: tuple = ()           # allowed strings (choice)
    hint: str = ""                # dashboard tooltip / help text
    unit: str = ""                # dashboard unit suffix
    restart_required: bool = True  # general settings need a process restart (False: LIVE_KEYS below)
    quick: bool = False           # shown on the dashboard Home card "Run settings" (QUICK_KEYS below)
    retired: bool = False         # phase 2: still saved and validated, but set on the Strategy card
                                  # (the bot no longer reads it; phase 6 removes the key)
    attr: str = ""                # name in config.settings when it differs from `key`
                                  # (e.g. JSON "screenshot_visible" -> SCREENSHOT_VISIBLE_DEFAULT)

    @property
    def name(self):
        """Attribute name in the settings module."""
        return self.attr or self.key

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError(f"{self.key}: unknown kind {self.kind!r}")
        if self.kind == "choice" and (not self.choices or self.default not in self.choices):
            raise ValueError(f"{self.key}: choice default must be one of choices")
        if self.kind in ("int", "float") and (self.min is None):
            raise ValueError(f"{self.key}: numeric settings need an explicit min (use 0 for non-negative)")
        if self.kind == "text" and not isinstance(self.default, str):
            raise ValueError(f"{self.key}: text default must be a str")
        if self.kind == "bool" and not isinstance(self.default, bool):
            raise ValueError(f"{self.key}: bool default must be a bool")
        if self.kind == "int" and (isinstance(self.default, bool) or not isinstance(self.default, int)):
            raise ValueError(f"{self.key}: int default must be an int")


@dataclass(frozen=True)
class Section:
    name: str
    label: str
    note: str = ""                # HTML shown under the section title
    tier: str = "Tuning"          # Account | Strategy | Tuning | System (design section 4)


_ACCOUNT_NOTE = ('<b>Account</b>: what the account has unlocked. These values change when the account '
                 'progresses, not when a plan changes. <code>veins_unlocked_to</code> is the last floor of '
                 'the deepest vein zone unlocked (0: none known, no limit); the star-floor cap and the '
                 'Veinmorpher limit both derive from it. Saved changes apply at once.')

_STOCKS_NOTE = ('<b>Stock levels</b> (Tuning, design 4): the owner\'s "we have excess" charge count and '
                'the two thresholds around it. <code>stocks.excess</code>: the rotation fires Basic / Infinity / '
                'Chain above it, Plenty / Transmuter go on auto-fire from it and the Exp Bomb fires on any floor '
                'from it. <code>stocks.start</code>: the <i>available</i> threshold (a bomb with charges starts '
                'from here). Once firing, a bomb keeps going down to <code>excess - stocks.band</code> (excess) or '
                '0 (available). <code>stocks.excess_overrides</code> optionally gives one bomb its own excess '
                'count (e.g. <code>veinmorph=2500,plenty=1500</code>); empty uses the general count. '
                'Saved changes apply at once.')

_BOMB_NOTE = ('<b>Bombs</b> (Tuning): the bomb rotation and the destructive / deep-run rules. '
              'The "we have excess" count and its thresholds are under <b>Bomb stock levels</b>. '
              'Saved changes apply at once.')


_STAR_STREAM_NOTE = ('<b>Star stream</b> (features/stars.py): the rolling star and rainbow tracker on the '
                     'shared frame loop (one frame every ~0.43 s, compared over the last three). The catch lead '
                     'aims a moving star ahead for the capture and tap latency. Saved changes apply at once.')

_STARS_NOTE = ('<b>Star chasing</b> (Strategy tier): which star floor to follow, how deep to chase and '
               'when the Veinmorpher may take a star floor. Since phase 4b the activities and the floor '
               'actuator own the move; these are the inputs they read. The account\'s deepest unlocked vein '
               'zone caps the star floors under <b>Account</b>. Saved changes apply at once.')

_PRESTIGE_NOTE = ('<b>Prestige and experience</b> (Strategy tier): when an Exp Bomb is worth firing and how '
                  'long a due prestige may hold for a buff or the XP bar. The prestige rule and its target '
                  'levels are fields of the Home <b>Strategy</b> card; these are the remaining knobs the '
                  'prestige code reads. Saved changes apply at once.')

_CONTRACTS_NOTE = ('<b>Contracts</b> (Strategy tier): the Contracts workflow\'s floor behaviour. The buy '
                   'order is the Home Strategy card\'s contract plan. Saved changes apply at once.')

_MINE_HOLDS_NOTE = ('<b>Mine holds</b> (Tuning, features/mine_holds.py): background holds on the deep '
                    'floors while nothing else needs the game. Saved changes apply at once.')

_TRANSMUTE_HOLD_NOTE = ('<b>Transmute hold</b> (Tuning, features/transmute_hold.py): the slow-mode '
                        'experiment (docs/INVERTED_HOLD.md). The master switch is <code>TRANSMUTE_HOLD</code>; '
                        'the floor bands pick the mode per floor. Saved changes apply at once.')

_OPERATION_NOTE = ('<b>Operation</b> (System tier): how a running bot behaves on this device or host. '
                   'Saved changes apply at once where marked live; the rest needs a restart.')

_BUFF_ZONE_NOTE = ('<b>Buff zone</b> (owner 2026-12-10, features/buff_zone.py): watchers on the frame loop / '
                   'star stream frames that read the left buff column. "act": the star buff start queues the floor '
                   'manager at once, the star buff end is noticed faster, and a Bomb Recharge buff (Elixir, lootbug) '
                   'queues one Chaos Totem use (works with Items off; needs <code>images/workflows/hud/'
                   'bomb_recharge_buff_tpl.png</code>, inert until it exists). "observe": detect, log and save '
                   'fixtures under <code>temp/buffzone/</code>, react to nothing. Saved changes apply at once.')

_RESOURCE_PANEL_NOTE = ('<b>Resource panel</b> (features/resource_panel.py): reads the collected-resources panel '
                        '(top right of the mine: gain, stock and icon per row) on the star stream frames and appends '
                        'the rows to <code>temp/resource_panel.csv</code> (floor, auto-fire bomb and transmute-hold '
                        'strategy per line, rotated at 5 MB). Read only, no taps. Compare strategies with '
                        '<code>tools/resource_rates.py --by strategy</code>. Saved changes apply at once.')

_SELLING_NOTE = ('<b>Selling</b> (Strategy tier, features/econ.py): how Craft + Buy picks the World 2 ores it '
                  'sells when the Strategy card\'s <i>Sell surplus ore</i> is on. World 1 ores are never sold. '
                  '<code>SELL_MODE</code> pass: every World 2 ore an earlier pass of this run crafted; targets: '
                  'the same ores, but an ore listed in <code>SELL_BAR_TARGETS</code> is kept until its bars '
                  '(Currencies panel, read by the pass itself) reach the target. In both modes an ore an '
                  'unfinished upgrade target needs is kept (in targets mode only up to its listed number), and '
                  'a list entry no unfinished target needs is ignored. Saved changes apply at once.')

# Owner 2026-12-18: the first bar targets are the World 2 bars of the remaining Platinize
# Statues, from the wiki's "Complete Resource Checklist"
# (https://shminer.miraheze.org/wiki/Guides/Platinize_Statues, read 2026-12-18). Statue 7:
# Lapis, Quartz, Glacialite, Twinklestone; 8: Sandcasium, Clamite, Thunderstone, Crabrock;
# 9: Frostbite, Icebloom, Pinguinus (its Tin bars are World 1).
# Owner 2026-12-19: the list respects the known targets: an entry only holds while an
# unfinished build target needs that bar (econ.active_bar_targets), so the
# Platinize 7 and 8 entries (both built) no longer keep their ore. Added: the Volcano
# unlock's Infernite and Blood-Onyx (8.55e9 each, Research row seen 2026-12-12).
SELL_BAR_TARGETS_PLATINIZE = (
    "lapis=3.6e12, quartz=3.19e12, glacialite=2.85e12, twinklestone=2.58e12, "
    "sandcasium=3.18e12, clamite=2.92e12, thunderstone=2.66e12, crabrock=2.48e12, "
    "frostbite=3.47e12, icebloom=3.33e12, pinguinus=3.08e12, "
    "infernite=8.55e9, blood_onyx=8.55e9")

_LOOTBUG_REWARDS_NOTE = ('<b>Lootbug rewards</b> (Strategy tier, features/lootbug.py): which gem rewards the '
                         'lootbug\'s <i>Buy Checked</i> button buys. <code>ignore</code>: leave the game\'s '
                         'checkbox as it is; <code>check</code> / <code>uncheck</code>: set the checkbox before '
                         'buying, the next time the reward is offered. The game remembers its checkboxes, so '
                         'going back to <code>ignore</code> keeps the last state. Saved changes apply at once.')

_TUNING_NOTE = ('<b>Tuning</b>: how the bot does things whatever the strategy is, for example timings '
                'that keep a menu navigation from repeating every tick, and the drone-suit shadow switch. '
                'Saved changes apply at once where marked live; the rest needs a restart.')

SECTIONS = (
    Section("account", "Account", _ACCOUNT_NOTE, "Account"),
    Section("stocks", "Bomb stock levels", _STOCKS_NOTE, "Tuning"),
    Section("bombs", "Bombs", _BOMB_NOTE, "Tuning"),
    Section("mine_holds", "Mine holds", _MINE_HOLDS_NOTE, "Tuning"),
    Section("transmute_hold", "Transmute hold", _TRANSMUTE_HOLD_NOTE, "Tuning"),
    Section("stars", "Star chasing", _STARS_NOTE, "Strategy"),
    Section("prestige", "Prestige and experience", _PRESTIGE_NOTE, "Strategy"),
    Section("contracts", "Contracts", _CONTRACTS_NOTE, "Strategy"),
    Section("selling", "Selling", _SELLING_NOTE, "Strategy"),
    Section("lootbug_rewards", "Lootbug rewards", _LOOTBUG_REWARDS_NOTE, "Strategy"),
    Section("tuning", "Tuning", _TUNING_NOTE, "Tuning"),
    Section("operation", "Operation", _OPERATION_NOTE, "System"),
    Section("star_stream", "Star stream", _STAR_STREAM_NOTE, "Tuning"),
    Section("buff_zone", "Buff zone", _BUFF_ZONE_NOTE, "Tuning"),
    Section("resource_panel", "Resource panel", _RESOURCE_PANEL_NOTE, "Tuning"),
)

# Per-section cross-field checks (hook point). Register `section -> callable(values, path)`;
# config.validation.validate_settings calls it with the section's validated dict after the
# per-key rules pass, and the callable raises ValueError (use validation._error) on a
# violation. Empty today: no migrated section needs one (scroll's padding check is still
# hand-written in validate_settings). Example: CROSS_CHECKS["scroll"] = check_scroll.
CROSS_CHECKS = {}


def _b(key, default, kind, hint, **kw):
    return Setting(key, "bombs", default, kind, hint=hint, **kw)


# Gem rewards of the lootbug popup (owner 2026-12-24): (key, name in the game). The reader
# derives the icon template from the key: LOOTBUG_REWARD_STAR_SPAWN ->
# images/Lootbug/rewards/star_spawn.png. Fishing Ticks +19 was seen live 2026-12-27
# (frame tests/data/lootbug/popup_fishing_ticks.png: icon matched 1.00, best other icon
# 0.33). Not listed because never seen here: Highest Stage (wiki, Lootbugs page).
LOOTBUG_REWARD_PREFIX = "LOOTBUG_REWARD_"
LOOTBUG_REWARDS = (
    ("LOOTBUG_REWARD_GAME_SPEED", "Game Speed 2x"),
    ("LOOTBUG_REWARD_STAR_SPAWN", "Star Spawn Rate 2x (telescope)"),
    ("LOOTBUG_REWARD_AUTO_CATCH", "Auto-Catch +100% (star)"),
    ("LOOTBUG_REWARD_VEIN_SPAWN", "Vein Spawn Rate 3x"),
    ("LOOTBUG_REWARD_ORE_INCOME", "Ore Income 2x"),
    ("LOOTBUG_REWARD_BOMB_RECHARGE", "Bomb Recharge 10x"),
    ("LOOTBUG_REWARD_CHERRY_CHARGES", "Cherry Charges"),
    ("LOOTBUG_REWARD_ITEM_CHEST", "Item Chest"),
    ("LOOTBUG_REWARD_RELIC_CHEST", "Relic Chest"),
    ("LOOTBUG_REWARD_ARCH_SECONDS", "Arch Banked Seconds"),
    ("LOOTBUG_REWARD_FISHING_TICKS", "Fishing Ticks"),
)


# Owner rationale (moved here from config/settings.py when the section was migrated):
# - BOMB_EXCESS / BOMB_EXCESS_RANGE (owner 2026-12-04): one "we have excess" charge
#   count for every rule that spends a stock down: the bomb rotation fires
#   Basic/Infinity/Chain above it (bomb_count_gt without a value), Plenty/Transmuter go
#   on auto-fire for contracts from it (exp_autofire resource_min "excess"), the Exp
#   Bomb fires on any floor from it (tier "excess:1"). Auto-fire stays on until
#   BOMB_EXCESS - RANGE.
# - BOMB_EXCESS_CLEAR (owner 2026-12-04: off): a bomb_count_gt condition without a
#   value needs it on. The built-in rotation no longer uses it: Chain (2026-12-06),
#   Infinity (2026-12-11) and Basic and Mega (2026-12-15) all pass value "excess"
#   and fire above BOMB_EXCESS regardless (owner: on deep clears their damage
#   matters more spread out than dumped at once, was why it was off).
# - BOMB_DESTRUCT_FLOOR / BOMB_DESTRUCT_MIN (owner 2026-12-04): from this floor resource
#   bombs are slow and wasteful, so Mega or Infinity (more charges) goes on auto-fire,
#   and the Founders bomb when both are below BOMB_DESTRUCT_MIN. Owner 2026-12-27:
#   raised 60 -> 90, with BOMB_DESTRUCT_ON as the switch that turns the depth rule off
#   entirely. Both are on the Home card "Run settings" (QUICK), the toggle and the
#   floor together; `features.floors.destruct_floor()` is the one place that resolves
#   them, and returns DESTRUCT_OFF while the switch is off.
# Order is the dashboard order and the API key order (same as the old hand-written dicts).
SETTINGS = (
    # Account tier: the one progress fact the bot must be told.
    Setting("veins_unlocked_to", "account", 0, "int",
            hint='the last floor of the deepest vein zone the account has unlocked (60: Valley, 66: Jungle; '
                 '0: none known, no limit). The star-floor cap and the Veinmorpher limit both derive from it',
            min=0, max=1000, attr="STAR_MAX_FLOOR"),
    # Tuning tier: stock levels (design 4). Attrs keep the old module names for
    # one release so every reader and test keeps its name; the JSON key and the
    # dashboard show the tier name.
    Setting("stocks.excess", "stocks", 1050, "int",
            hint='"we have excess" charge count: the bomb rotation fires Basic/Chain/Infinity/Mega above it, '
                 'Plenty/Transmuter go on auto-fire for contracts from it, the Exp Bomb fires on any floor from it',
            min=1, max=100000, attr="BOMB_EXCESS"),
    Setting("stocks.start", "stocks", 100, "int",
            hint='the "available" threshold: a bomb that fires while it has charges starts only from this many. '
                 'Once firing it keeps going down to 0',
            min=0, max=100000, attr="BOMB_EXCESS_START"),
    Setting("stocks.band", "stocks", 100, "int",
            hint='hysteresis below the excess count: auto-fire (Plenty/Transmuter, Exp on any floor) stays on '
                 'until the stock is this far below stocks.excess',
            min=0, max=100000, attr="BOMB_EXCESS_RANGE"),
    Setting("stocks.excess_overrides", "stocks", "", "text",
            hint='optional per-bomb excess counts, e.g. "veinmorph=2500,plenty=1500"; empty uses stocks.excess '
                 'for every bomb',
            attr="BOMB_EXCESS_OVERRIDES"),
    _b("BOMB_EXCESS_CLEAR", False, "bool",
       'on: a bomb_count_gt condition with no value uses the excess count; off (default): it does not fire. '
       'The built-in bomb rotation passes value "excess" for Chain, Infinity, Basic and Mega and ignores this switch'),
    _b("BOMB_DESTRUCT_ON", True, "bool",
       'on (default): from BOMB_DESTRUCT_FLOOR Mega / Infinity replace the resource bombs on auto-fire; '
       'off: depth never switches away from the Exp Bomb or Plenty/Transmuter, however deep the run goes'),
    _b("BOMB_DESTRUCT_FLOOR", 90, "int",
       'from this floor the floor manager puts Mega or Infinity (more charges) on auto-fire instead of '
       'the Exp Bomb or Plenty/Transmuter (raised 60 -> 90, owner 2026-12-27); ignored while '
       'BOMB_DESTRUCT_ON is off',
       min=1, max=100000),
    _b("BOMB_DESTRUCT_MIN", 50, "int",
       'Mega/Infinity count as empty below this many charges; when both are, the Founders bomb goes on '
       'auto-fire (back to Mega/Infinity from 3x this)',
       min=0, max=100000),
    # Owner 2026-12-11: a forgotten pause (61 min) cost a run; resume after this long.
    Setting("AUTO_RESUME_PAUSE_MIN", "operation", 15, "int",
            hint='"Pause after current" ends by itself after this many minutes (0: never)',
            unit="min", min=0, max=1440),
    Setting("HAPPYBOT_EXP_FLOOR", "prestige", 30, "int",
            hint='FLOOR_PRIORITY happybot: the Exp Bomb fires from this floor (with the stocks.start buffer)',
            min=1, max=200),
    Setting("HAPPYBOT_EXP_EXCESS_FLOOR", "prestige", 22, "int",
            hint='FLOOR_PRIORITY happybot: the Exp Bomb fires from this floor while its stock is in excess '
                 '(stocks.excess, down to stocks.excess - stocks.band)',
            min=1, max=200),
    # Owner 2026-12-11: "Hold back a prestige" while a valuable buff runs (Elixir 3x
    # Experience, the star buffs) or the XP bar is past half way to the next level.
    Setting("PRESTIGE_HOLD_MAX_MIN", "prestige", 8, "int",
            hint='0: off. Otherwise a due prestige waits while the 3x Experience buff or a star buff (telescope '
                 '2x, 3x Super Star) shows, or while the XP bar is past PRESTIGE_HOLD_XP_FRACTION of the level, '
                 'for at most this many minutes per run in total; then it prestiges anyway. Not at '
                 'PRESTIGE_MAX_LEVEL',
            unit="min", min=0, max=60),
    Setting("PRESTIGE_HOLD_XP_FRACTION", "prestige", 0.5, "float",
            hint='0: off. A due prestige waits while the XP bar (the latest HUD reading, at most 2.5 min old) is '
                 'more than this fraction of the way to the next level (counts against PRESTIGE_HOLD_MAX_MIN)',
            min=0, max=0.99),
    # Owner 2026-12-11: the Elixir drone's 3x Experience buff -> Exp Bomb on auto-fire.
    Setting("EXP_BUFF_AUTOFIRE", "prestige", True, "bool",
            hint='on (default): while the 3x Experience buff shows, the Exp Bomb goes on auto-fire whenever it '
                 'has charges, over every other choice, except a target farming its floor and floors from '
                 'BOMB_DESTRUCT_FLOOR outside prestige runs unless Exp is in excess'),
    # Owner 2026-12-09: Exp Gain (World 2 row, x(1 + 0.15 L) on all XP) first; 24 is the owner value.
    Setting("EXP_GAIN_TARGET", "prestige", 0, "int",
            hint='0: off. Otherwise, from the first World 2 floor until the Experience Gain upgrade reaches '
                 'this level, Craft + Buy buys only the pickaxe and Exp Gain (then Buy All again), and the '
                 'Exp Bomb never goes on auto-fire before that (overrides the floor tiers and excess rules)',
            min=0, max=100),
    # Owner 2026-12-18: sell by bar targets (features/policy/sell_targets.py).
    Setting("SELL_MODE", "selling", "pass", "choice",
            hint='pass (default): Craft + Buy sells the World 2 ores an earlier pass of this run crafted '
                 '(Sandcasium kept below EXP_GAIN_TARGET). targets: the same ores, but one listed in '
                 'SELL_BAR_TARGETS is sold only once its bars reach the target; the pass reads the World 2 '
                 'tab of the Currencies panel first, and an ore whose bars could not be read is kept. Needs '
                 'Sell surplus ore on (Strategy card)',
            choices=("pass", "targets")),
    Setting("SELL_BAR_TARGETS", "selling", SELL_BAR_TARGETS_PLATINIZE, "text",
            hint='SELL_MODE targets: World 2 bar targets as ore=bars,... (e.g. lapis=3.6e12, blood_onyx=1e12). '
                 'An entry counts only while an unfinished upgrade target needs that bar: the ore is kept until '
                 'its bars reach the number, then the excess is sold. A target\'s bar without an entry is always '
                 'kept; an entry no unfinished target needs is ignored (sold like any ore). World 1 ores are '
                 'not accepted (never sold). Default: the World 2 bars of Platinize Statues 7 to 9 and the '
                 'Volcano unlock'),
    # Owner 2026-12-09: contract floor jumps off; the Transmuter before prestige covers early contract bars.
    Setting("CONTRACT_FLOOR_FOLLOW", "contracts", True, "bool",
            hint='on (default): the Contracts workflow taps the contract\'s floor button (the miner goes to '
                 'the floor whose bars the contract needs). Off: no floor jumps'),
    # Owner 2026-12-09 21:50: no active "max depth" check for now.
    Setting("FLOOR_PANEL_READ", "operation", False, "bool",
            hint='on: the floor manager opens Floor Select every 1-2 min (until World 1 is cleared or the '
                 'progression climb floor is reached) to read the deepest floor. Off (default): the deepest '
                 'floor follows the exact floors seen passively (floor banners, floor taps)'),
    Setting("STAR_CHASE_FROM_FLOOR", "stars", 48, "int",
            hint='progression: follow the star floors once this floor is reached (48: the first World 2 range; '
                 'was 42, the end of World 1)',
            min=1, max=1000),
    Setting("VEINMORPH_MIN_FLOOR", "stars", 0, "int",
            hint='0: no minimum. Otherwise the Veinmorpher Bomb goes on auto-fire below this floor only '
                 'while in excess (stocks.excess); 31: Cloud, 37: Atomic. A target farming its veins is not limited',
            min=0, max=1000),
    # Owner 2026-12-06: Exp charges in excess may fire while star hunting from
    # this floor; raise it as deeper floors become the norm.
    Setting("STAR_EXP_MIN_FLOOR", "stars", 25, "int",
            hint='not in use: the bomb choice does not read this value; on a star floor the Exp Bomb is '
                 'chosen like any other bomb, from the park order and the excess count',
            min=0, max=1000),
    # Owner 2026-12-12 ~20:05: interim drone suit switching by the bomb in use.
    # LIVE: with SUIT_PROTOCOL_ACTUATE (Tuning) off this is the only suit
    # actuator; with it on the protocol's settle() acts and this path is skipped.
    Setting("SUIT_SWITCH", "tuning", "off", "choice",
            hint='on: swap the drone suits to those of the bomb in auto-fire (Plenty: Chain Bomber + '
                 'Midas + Elixir; other bombs: Elixir + Void + Veinseeker; with two slots the first '
                 'two) and queue the floor manager when a failed visit may be retried. The live actuator until the Tuning SUIT_PROTOCOL_ACTUATE '
                 'switch takes over; the two never act together',
            choices=("off", "on")),
    # Owner 2026-12-12: "we want to collect super stars and gold ... confirm
    # that Veinmorpher or BoP will be used".
    Setting("DEEP_RESOURCE_BOMBS", "bombs", "transmuter+plenty", "choice",
            hint='deep runs (no prestige): the resource bombs after the Veinmorpher and their rank, '
                 'in excess first, else available. transmuter+plenty: as before (bars first); '
                 'plenty+transmuter: Plenty first (ore, gold); plenty: Plenty only, never the Transmuter',
            choices=("transmuter+plenty", "plenty+transmuter", "plenty")),
    # Owner 2026-12-13: "Repriorioritise bop over veinmorpher. Make simple way to switch."
    Setting("PLENTY_FIRST", "bombs", "off", "choice",
            hint='deep runs (no prestige): on = the Bomb of Plenty goes before the Veinmorpher at each stock '
                 'level (Plenty in excess before the Veinmorpher in excess, Plenty available before the '
                 'Veinmorpher available), and the Veinmorpher\'s own rows (star floor preference, vein '
                 'spending) give way while Plenty can fire; off (default) = the Veinmorpher first',
            choices=("off", "on")),
    # Owner 2026-12-12: "For now, disable exp bomb use below floor 60."
    Setting("EXP_MIN_FLOOR", "bombs", 0, "int",
            hint='the Exp Bomb never goes on auto-fire below this floor, whatever rule picks it '
                 '(tiers, star floors, 3x Experience buff, Exp over Veinmorpher); the next choice '
                 'takes the slot. A guessed floor counts. The prestige forced bomb is exempt. 0 = no limit',
            min=0, max=1000),
    # Owner 2026-12-05 20:40: star chasing with one vein zone's star floors first.
    Setting("STAR_PREFER_ZONE", "stars", "auto", "choice",
            hint='star floors of this vein zone first (deepest inside it; virtual+cloud, valley+stone: the deepest inside either, so the deeper zone first), else the deepest; auto: the '
                 'zone a waiting target is short of, else the deepest; deepest: no zone, the '
                 'deepest star floor up to veins_unlocked_to; stone_lowest: the LOWEST Stone floor (1-8); '
                 'stone_2_7: the deepest star floor 2-7 first, else the deepest (as any zone); '
                 'most_left: the star floor whose sign has the most levels still to gain (cap minus level); '
                 'least_level: the star floor whose sign is at the lowest level. Those two ignore the zone '
                 'and rank by the stats export instead; the deepest floor breaks a tie. A floor whose glyph '
                 'is unread is skipped by the ranking, and only when no usable floor can be ranked do the '
                 'zone and deepest rules pick instead. roman_or_w2w1: the deepest star floor 79 or deeper '
                 'first, then the deepest 66 or shallower, and floors 67-78 last; the Veinmorpher saves '
                 'charges as with deepest',
            # most_left / least_level rank by star level, not by floor range:
            # features/floors.py star_rank_mode() and pick_sign() (owner 2026-12-25).
            choices=("auto", "deepest", "most_left", "least_level", "roman_or_w2w1",
                     "stone", "stone_lowest", "stone_2_7", "magma", "virtual", "space", "cloud", "atomic",
                     "deepsea", "beach", "valley", "jungle", "volcano", "virtual+cloud", "valley+stone")),
    # Owner 2026-12-13: "Change star chasing to a new mode that chases a
    # particular star. In this case scorpio." features/zodiac.py reads the sign.
    Setting("STAR_SIGN", "stars", "any", "choice",
            hint='star chasing goes to the star floor with this zodiac sign (the deepest one with it, '
                 'up to veins_unlocked_to), before the zone rule above; when no star floor shows it, '
                 'STAR_PREFER_ZONE picks as before. any: no sign preference. A sign whose glyph is not '
                 'labelled yet (images/floors/signs) is never found; unread glyphs are kept in '
                 'temp/zodiac_unknown. Star floors whose sign is at its level cap (stats export) are skipped '
                 'unless they carry this sign',
            # Keep in step with features/zodiac.py SIGNS (Ophiuchus discovered 2026-12-24, Orion 2026-12-25,
            # Hercules 2026-12-28).
            choices=("any", "aries", "taurus", "gemini", "cancer", "leo", "virgo", "libra", "scorpio",
                     "sagittarius", "capricorn", "aquarius", "pisces", "ophiuchus",
                     "orion", "hercules")),
    # Owner 2026-12-27: super stars also come from maxed stars, so hunt on.
    Setting("STAR_CHASE_MAXED", "stars", False, "bool",
            hint='on: when every known star floor is at its level cap, star chasing still goes to the best of '
                 'them (for super stars) by the sign and zone rules above; a star with levels left always comes '
                 'first. With a star buff at any depth, without one only once the run has reached '
                 'veins_unlocked_to, so the climb can still find a star with levels left. off: maxed stars '
                 'are never chased'),
    # Owner 2026-12-30: "avoid bomb penalty when star chasing, default on".
    Setting("STAR_AVOID_BOMB_PENALTY", "stars", True, "bool",
            hint='on: star chasing ignores a star on a floor that slows the bomb recharge rate (Infernite '
                 '0.40x on floors 67-68, Arcusite 0.30x on 79-82), whatever the sign and zone rules above say; '
                 'when only such star floors are known there is no star floor. off: those floors count like '
                 'any other'),
    # Owner 2026-12-05: background mine holds on the deep (Megabomb) floors,
    # features/mine_holds.py.
    Setting("MINE_HOLDS", "mine_holds", "off", "choice",
            hint='on: hold the mine field in the background from the destruct floor, whenever nothing else '
                 'needs the game; a resource bomb replaces Mega / Infinity there while its stock lasts',
            choices=("off", "on")),
    Setting("DEEP_HOLD_FLOOR", "mine_holds", 0, "int",
            hint='runs without prestige: hold this floor (farming its bars) instead of delving / climbing; star '
                 'parks and the Veinmorpher star follow still leave it and come back; the Veinmorpher never '
                 'fires on it. 0 (default): off (owner 2026-12-11: 65 for the triple contract upgrade)',
            min=0, max=1000),
    Setting("MINE_HOLDS_MIN_FLOOR", "mine_holds", 0, "int",
            hint='0: mine holds from the destruct floor (BOMB_DESTRUCT_FLOOR). Otherwise from this floor on '
                 '(55: the "Ultra crit+ only" floors)',
            min=0, max=1000),
    Setting("MINE_HOLDS_MS", "mine_holds", 500, "int",
            hint='length of one hold; another feature waits at most this long for the screen',
            unit="ms", min=100, max=2000),
    Setting("MINE_HOLDS_BOMB_MIN", "mine_holds", 300, "int",
            hint='mine holds: the resource bomb fires on the deep floors from this many charges '
                 '(down to half once firing), Mega / Infinity below',
            min=0, max=100000),
    # Owner 2026-12-11: slow-fire the Transmuter (bomb panel fire mode "slow") while
    # Bomb of Plenty runs on auto-fire, features/transmute_hold.py. An experiment:
    # three variants, measured with the resource panel log.
    Setting("TRANSMUTE_HOLD", "transmute_hold", "off", "choice",
            hint='master switch (off: no hold anywhere). With TRANSMUTE_HOLD_BANDS set, any other value only '
                 'means "on" and the bands pick the mode per floor; with no bands this mode applies from '
                 'TRANSMUTE_HOLD_MIN_FLOOR. Where the bomb policy picks either resource bomb (both stocked): '
                 'pulse / alternate = Bomb of Plenty on auto-fire and the '
                 'Transmuter fired in the panel\'s slow mode (pulse = tap Fire every TRANSMUTE_HOLD_TAP_EVERY_MS; '
                 'alternate = tap Fire, then hold '
                 'the mine field TRANSMUTE_HOLD_MINE_MS, once per TRANSMUTE_HOLD_CYCLE_MS); transmute+pulse '
                 '(was "inverted") = the Transmuter on auto-fire and TRANSMUTE_HOLD_HAND_BOMB pulsed in slow '
                 'mode every TRANSMUTE_HOLD_HAND_EVERY_MS (low floors; drones and Chain stay paused there); '
                 'when the Transmuter runs out the pulsed bomb goes on auto-fire at once. Leave MINE_HOLDS off '
                 'with it',
            # Owner 2026-12-26: "Remove long as a mechanism, for simplicity. Just pulse
            # now." A saved "long" is dropped by salvage_user_settings (back to the
            # default) and reads as "pulse" in a band text (hold_bands.RETIRED).
            choices=("off", "pulse", "alternate", "transmute+pulse")),
    # Coordinator 2026-12-12 (docs/INVERTED_HOLD.md section 4): the floor picks the mode.
    Setting("TRANSMUTE_HOLD_BANDS", "transmute_hold", "", "text",
            hint='per-floor hold modes as from:mode,... e.g. 60:pulse,1:transmute+pulse: on a read floor the '
                 'band with the highest from-floor at or below it wins; below every band: off. Modes: '
                 'pulse, alternate, transmute+pulse; from-floors 1-999, each once. Empty (default): TRANSMUTE_HOLD from '
                 'TRANSMUTE_HOLD_MIN_FLOOR. TRANSMUTE_HOLD off still turns every band off'),
    Setting("TRANSMUTE_HOLD_HAND_BOMB", "transmute_hold", "plenty", "choice",
            hint='transmute+pulse: the bomb pulsed by hand while the Transmuter auto-fires. plenty: Plenty wherever '
                 'a resource bomb is picked (a Veinmorpher pick stays on auto-fire); veinmorph: the Veinmorpher '
                 'for resource and Veinmorpher picks; auto: the Veinmorpher where its row picks it, else Plenty',
            choices=("auto", "plenty", "veinmorph")),
    # Coordinator 2026-12-12 (docs/INVERTED_HOLD.md 10): pressing on the
    # Transmuter mark gave every set its mark; fixed gaps under ~1 s did not.
    Setting("TRANSMUTE_HOLD_HAND_TIMING", "transmute_hold", "mark", "choice",
            hint='transmute+pulse: when the hand bomb is pressed. mark (default): as soon as the press frame shows the '
                 'rock set Transmuter-marked (features/transmute_marks.py), or once TRANSMUTE_HOLD_HAND_EVERY_MS '
                 'has passed since the last press without a mark (fallback); interval: one press every '
                 'TRANSMUTE_HOLD_HAND_EVERY_MS, marked or not; phase: timed from the auto-fire timer bar so the '
                 'hand bomb lands TRANSMUTE_HOLD_PHASE_OFFSET_MS after the Transmuter, on every auto tick whose '
                 'rock set is back (features/hold_phase.py; an unreadable bar falls back to '
                 'TRANSMUTE_HOLD_HAND_EVERY_MS)',
            choices=("mark", "interval", "phase")),
    Setting("TRANSMUTE_HOLD_HAND_EVERY_MS", "transmute_hold", 1200, "int",
            hint='inverted: with TRANSMUTE_HOLD_HAND_TIMING mark, the fallback timeout (press without a mark '
                 'once this long has passed since the last press); with interval, the fixed gap between two '
                 'presses, measured from the start of the step',
            unit="ms", min=300, max=60000),
    Setting("TRANSMUTE_HOLD_HAND_PRESS_MS", "transmute_hold", 100, "int",
            hint='inverted: length of one hand press on Fire; 0 or anything shorter than the minimum '
                 'press for the input backend (core/tapper.min_press_ms: adb 100, gRPC 20) sends that minimum',
            unit="ms", min=0, max=3000),
    # Owner 2026-12-12 (docs/INVERTED_HOLD.md 12): the hand press phase-locked to
    # the auto-fire timer bar. Measured window on floor 2: the hand bomb must land
    # after the Transmuter and within ~0.13 s of it for one clear per auto tick.
    Setting("TRANSMUTE_HOLD_PHASE_OFFSET_MS", "transmute_hold", 60, "int",
            hint='inverted, timing phase: when the hand bomb should land after the auto-fire Transmuter '
                 '(floor 2: 0-130 ms gives one clear per auto tick; later loses rate, earlier clears unmarked '
                 'sets)',
            unit="ms", min=0, max=1500),
    Setting("TRANSMUTE_HOLD_PHASE_LATENCY_MS", "transmute_hold", 235, "int",
            hint='inverted, timing phase: the time from the tap call to the hand bomb '
                 'landing, on the clock that stamps frames at their arrival (so the screenshot age is '
                 'included). Measured from the swipe call: live trials 226 / 239 ms, v3 257; a harness or anything '
                 'between the press call and the swipe adds to it. Fixed: a seen clear (fresh then cleared frames, Stone) '
                 'is logged against it (OBELISK_PHASE_TRACE) but does not change it',
            unit="ms", min=0, max=2000),
    # Owner 2026-12-16: the game speed replaces TRANSMUTE_HOLD_PHASE_PERIOD_MS;
    # the auto-fire period is 1250 ms / speed (hold_phase.auto_fire_period_s).
    # Fixed, not fitted live; the period the frames imply is only logged.
    Setting("GAME_SPEED", "transmute_hold", 2.08, "float",
            hint='inverted and pulse, timing phase: the overall game speed, as shown in game on a World 1 or 2 '
                 'floor (e.g. 3.29). World 3 (0.70x) and floors with "Game speed -25%" (0.75x) are worked out from '
                 'the floor. The auto-fire period the taps are planned on is 1250 ms / the speed on the floor. '
                 'Change it when the overall speed changes (contracts, skins, speed upgrades)',
            unit="x", min=1.0, max=10.0),
    # Owner 2026-12-17: after each stats export, GAME_SPEED is set from the measured auto-fire period.
    Setting("STATS_EXPORT_GAME_SPEED", "transmute_hold", True, "bool",
            hint='Stats export (workflow "Stats: export JSON"): after each export, watch ~12 s of auto-fire '
                 'ticks on the mine (read only) and set GAME_SPEED to the overall speed they show, without the floor\'s modifiers '
                 '(saved and applied at once). The export\'s own game_speed_multi is logged beside it but '
                 'not used: it can lag (2026-12-17: 1.6% low at 13:43, matched at 18:18). Off: GAME_SPEED stays as set by hand'),
    # Owner 2026-12-12 ("add hardening"): features/overlay_guard.py.
    Setting("OVERLAY_GUARD", "tuning", "on", "choice",
            hint='on: when the game has looked "not running" for a minute, clear what covers it: an Android '
                 'sheet (e.g. a Google Play dialog) with the Back key only, a game menu left open with its '
                 'close button; anything else is left alone and reported after 5 min',
            choices=("on", "off")),
    # Owner 2026-12-11 trial: "force on hold floor only".
    Setting("TRANSMUTE_HOLD_FORCE", "transmute_hold", "off", "choice",
            hint='hold_floor: while TRANSMUTE_HOLD is on, Plenty + the hold replace any auto-fire pick '
                 '(Exp, Veinmorpher, Mega ...) on DEEP_HOLD_FLOOR in runs without prestige (not while parked '
                 'on a star floor or farming a target); off: only where a resource bomb is picked',
            choices=("off", "hold_floor")),
    Setting("TRANSMUTE_HOLD_MIN_FLOOR", "transmute_hold", 0, "int",
            hint='deprecated (use TRANSMUTE_HOLD_BANDS): with no bands, TRANSMUTE_HOLD applies only from this '
                 'floor on; 0 = any known floor. Ignored while TRANSMUTE_HOLD_BANDS is set',
            min=0, max=1000),
    Setting("TRANSMUTE_HOLD_MAX_S", "transmute_hold", 20.0, "float",
            hint='long: lift and re-check the screen after this long even when nothing else wants it',
            unit="s", min=1.0, max=600.0),
    Setting("TRANSMUTE_HOLD_TAP_EVERY_MS", "transmute_hold", 1250, "int",
            hint='pulse: one Fire tap (one charge) this often; 1250 = the slow fire and auto-fire rate. '
                 'With TRANSMUTE_HOLD_PULSE_TIMING phase, rounded to whole auto-fire ticks (1250: every '
                 'other tick; 600: every tick)',
            unit="ms", min=200, max=60000),
    # Owner 2026-12-16: the pulsed Transmuter timed from the auto-fire timer bar
    # (the clock calibrated for transmute+pulse, docs/INVERTED_HOLD.md 12) so it
    # marks the set just before the auto-fire Plenty clears it.
    Setting("TRANSMUTE_HOLD_PULSE_TIMING", "transmute_hold", "interval", "choice",
            hint='pulse: when the Transmuter is tapped. interval (default): every TRANSMUTE_HOLD_TAP_EVERY_MS, '
                 'blind to the auto-fire cycle; phase: timed from the auto-fire timer bar so the Transmuter '
                 'lands TRANSMUTE_HOLD_PULSE_OFFSET_MS against the auto-fire Plenty (an unreadable bar falls '
                 'back to the interval). Uses GAME_SPEED, TRANSMUTE_HOLD_PHASE_LATENCY_MS and '
                 '_HAND_PRESS_MS; react: from the frames the emulator pushes (gRPC input only, from '
                 'TRANSMUTE_REACT_FROM on): Fire when the set comes back, mine clicks from Plenty\'s '
                 'landing on, until it is dead (docs/TRANSMUTE_REACT_PLAN.md); phase wherever that cannot run',
            choices=("interval", "phase", "react")),
    # Owner 2026-12-29 (docs/TRANSMUTE_REACT_PLAN.md).
    Setting("TRANSMUTE_REACT_FROM", "transmute_hold", 73, "int",
            hint='pulse timing react: from this read floor on; below it the pulse is timed as with phase',
            min=0, max=1000),
    Setting("TRANSMUTE_REACT_PREDICT", "transmute_hold", "off", "choice",
            hint='pulse timing react: on = send the first Fire tap ahead of the refill, for when the next set '
                 'is due (only once the touch delay has been measured); off (default) = when it is seen',
            choices=("off", "on")),
    Setting("TRANSMUTE_REACT_AIM_MS", "transmute_hold", 15, "int",
            hint='pulse timing react with TRANSMUTE_REACT_PREDICT: the tap should take effect this long after '
                 'the predicted refill (before it, it marks nothing)',
            unit="ms", min=-50, max=200),
    Setting("TRANSMUTE_REACT_CLICK_AIM_MS", "transmute_hold", 15, "int",
            hint='pulse timing react: the first mine click should take effect this long after the predicted '
                 'auto-fire landing; clicks go on from there until the set is dead',
            unit="ms", min=-50, max=200),
    Setting("TRANSMUTE_HOLD_PULSE_OFFSET_MS", "transmute_hold", -60, "int",
            hint='pulse, timing phase: when the Transmuter should land against the auto-fire Plenty landing; '
                 'negative = before it. -60: it marks the fresh set 60 ms before Plenty clears it (the set '
                 'is back ~480 ms after a clear at the 600 ms period, so -120 to 0 lands on a fresh set)',
            unit="ms", min=-1500, max=1500),
    # Owner 2026-12-20 (docs/PULSE_CLICKS.md): rapid manual mine presses after
    # each phase pulse's auto landing, gRPC input only, off by default.
    Setting("TRANSMUTE_HOLD_CLICKS", "transmute_hold", 0, "int",
            hint='transmute+pulse with pulse timing phase: manual mine presses after each auto landing '
                 '(0 = off). gRPC input only; presses stop before the set respawns and never delay the '
                 'next Transmuter pulse (docs/PULSE_CLICKS.md)',
            min=0, max=12),
    Setting("TRANSMUTE_HOLD_CLICKS_MIN_FLOOR", "transmute_hold", 73, "int",
            hint='pulse clicks: lowest read floor that clicks (the deep floors where a set needs several '
                 'auto ticks)',
            min=0, max=1000),
    Setting("TRANSMUTE_HOLD_CLICKS_DELAY_MS", "transmute_hold", 40, "int",
            hint='pulse clicks: first press starts this long after the predicted auto landing',
            unit="ms", min=0, max=400),
    Setting("TRANSMUTE_HOLD_CLICKS_WINDOW_MS", "transmute_hold", 360, "int",
            hint='pulse clicks: the last press ends by landing + this; clamped to the next Transmuter tap '
                 'less INPUT_MIN_GAP_MS',
            unit="ms", min=40, max=1000),
    Setting("TRANSMUTE_HOLD_CLICKS_PRESS_MS", "transmute_hold", 0, "int",
            hint='pulse clicks: press duration; 0 = TAP_HOLD_MS (the tapper minimum still applies)',
            unit="ms", min=0, max=3000),
    Setting("TRANSMUTE_HOLD_CLICKS_GAP_MS", "transmute_hold", 0, "int",
            hint='pulse clicks: gap before each press; 0 = INPUT_MIN_GAP_MS (gRPC registers 100 % '
                 'from about 25 ms)',
            unit="ms", min=0, max=500),
    Setting("TRANSMUTE_HOLD_CLICKS_RESERVE_MS", "transmute_hold", 0, "int",
            hint='pulse clicks: the burst ends this long before the next Transmuter tap, for the next '
                 'pulse step\'s capture and checks; 0 = frame capture + 150 ms',
            unit="ms", min=0, max=500),
    Setting("TRANSMUTE_HOLD_CLICKS_STYLE", "transmute_hold", "taps", "choice",
            hint='pulse clicks: taps = TRANSMUTE_HOLD_CLICKS presses; hold = one press held over the '
                 'window (comparison, owner 2026-12-20)',
            choices=("taps", "hold")),
    Setting("TRANSMUTE_HOLD_CLICKS_GATE", "transmute_hold", "off", "choice",
            hint='pulse clicks (phase): off = click after every phase pulse; marks = click only when a fresh '
                 'frame shows the set Transmuter-marked (count_icons)',
            choices=("off", "marks")),
    Setting("TRANSMUTE_HOLD_CYCLE_MS", "transmute_hold", 1250, "int",
            hint='alternate: total time of one Fire tap + mine-field hold cycle',
            unit="ms", min=300, max=60000),
    Setting("TRANSMUTE_HOLD_MINE_MS", "transmute_hold", 700, "int",
            hint='alternate: length of the mine-field hold after each Fire tap',
            unit="ms", min=100, max=5000),
    # Automator 2026-12-13: the aim-ahead was a constant fitted to adb taps
    # (~0.2 s from the tap call to the touch); gRPC input lands ~0.2 s sooner.
    Setting("STAR_CATCH_LEAD_MS", "star_stream", 200, "int",
            hint='how far ahead of a moving star (and an event flake) a catch tap aims, for the capture and '
                 'tap latency; the time since the last frame is added on top. 200 (default) fits adb input; '
                 'gRPC input lands about 200 ms sooner. features/stars.py logs a catch summary every 5 minutes '
                 '([STREAM] catches) to tune it',
            unit="ms", min=0, max=1000),
    # Owner 2026-12-10: react to the left buff column (star buff start/end, Bomb Recharge buff).
    Setting("BUFF_ZONE_MODE", "buff_zone", "act", "choice",
            hint='act (default): star buff start queues the floor manager, the star buff end is noticed '
                 'faster, a Bomb Recharge buff queues one Chaos Totem use; observe: detect, log ([BUFFZONE]) and '
                 'save buff column fixtures to temp/buffzone/, no reaction; off: nothing '
                 '(the star buff end watcher keeps its old 4 s cadence)',
            choices=("off", "observe", "act")),
    # Resource income measurement (features/resource_panel.py, tools/resource_rates.py).
    Setting("RESOURCE_PANEL_LOG", "resource_panel", "on", "choice",
            hint='on (default): read the collected-resources panel on the star stream frames and log every '
                 'readable row to temp/resource_panel.csv (about 2-4 ms per read); off: nothing',
            choices=("off", "on")),
    Setting("RESOURCE_PANEL_INTERVAL_S", "resource_panel", 1.0, "float",
            hint='seconds between two panel reads (the star stream frames come every ~0.43 s)',
            unit="s", min=0.5, max=60.0),
    # Do the Transmuter pulses land? (features/transmute_stats.py, docs/TRANSMUTE_STATS.md)
    Setting("TRANSMUTE_STATS", "resource_panel", "off", "choice",
            hint='on: watch every frame the emulator draws and count which Transmuter pulses mark the rocks, '
                 'and why the others do not, to temp/transmute_stats.jsonl and every 5 minutes to the log '
                 '(gRPC only, about 25 % of one core, no taps); read it with tools/transmute_stats.py report. '
                 'off (default): nothing',
            choices=("off", "on")),
    # Phase 4d (docs/DRONE_SUIT_PROTOCOL.md): the whole-grid read makes the
    # actuator safe, but shadow before control (ARCHITECTURE_IMPLEMENTATION_PLAN
    # section 1) keeps the live bot's interim pair switcher authoritative until
    # the coordinator has watched this one journal the same pairs.
    Setting("SUIT_PROTOCOL_ACTUATE", "tuning", False, "bool",
           hint='off (default): the suit protocol decides and is journaled (suit_table / suit_urgent / '
                'suit_because / suit_status) but the Drones menu is never opened; on: the actuator '
                'wears the protocol pair (75 s hold, 120 s between attempts, 30 min back-off). '
                'Rollback: off'),
    # PR 3 of docs/COMBO_ROWS_PLAN.md (11.4): the combo rows decide the bomb,
    # hand, hold and suits only when this is on; off, the old rules decide and
    # the Bombs & drones card is read-only.
    Setting("COMBO_ROWS_ACTUATE", "tuning", False, "bool",
            hint='on: the Bombs & drones card decides; off: the old rules decide and the card is '
                 'read-only'),
) + tuple(
    Setting(key, "lootbug_rewards", "ignore", "choice", hint=name,
            choices=("ignore", "check", "uncheck"))
    for key, name in LOOTBUG_REWARDS
)


# Applied by the dashboard without a restart (owner 2026-12-10). A key belongs here only
# when every use reads it from the settings module at call time (`getattr(s, KEY)` inside a
# function), never at import time or once when a worker starts. Checked for each key below on
# 2026-12-10. A setting that is not listed stays restart_required, which is always safe.
LIVE_KEYS = frozenset({
    "veins_unlocked_to",
    "stocks.excess", "stocks.start", "stocks.band", "stocks.excess_overrides",
    "BOMB_EXCESS_CLEAR",
    "BOMB_DESTRUCT_ON", "BOMB_DESTRUCT_FLOOR", "BOMB_DESTRUCT_MIN",
    "HAPPYBOT_EXP_FLOOR", "HAPPYBOT_EXP_EXCESS_FLOOR", "AUTO_RESUME_PAUSE_MIN",
    "EXP_GAIN_TARGET", "CONTRACT_FLOOR_FOLLOW",
    "FLOOR_PANEL_READ", "STAR_CHASE_FROM_FLOOR",
    "VEINMORPH_MIN_FLOOR", "STAR_EXP_MIN_FLOOR", "EXP_MIN_FLOOR", "DEEP_RESOURCE_BOMBS", "PLENTY_FIRST", "SUIT_SWITCH",
    "STAR_PREFER_ZONE", "STAR_SIGN", "STAR_CHASE_MAXED", "STAR_AVOID_BOMB_PENALTY", "MINE_HOLDS", "MINE_HOLDS_MIN_FLOOR", "MINE_HOLDS_MS",
    "MINE_HOLDS_BOMB_MIN", "DEEP_HOLD_FLOOR", "BUFF_ZONE_MODE", "PRESTIGE_HOLD_MAX_MIN", "PRESTIGE_HOLD_XP_FRACTION",
    "EXP_BUFF_AUTOFIRE", "OVERLAY_GUARD", "TRANSMUTE_HOLD", "TRANSMUTE_HOLD_FORCE", "TRANSMUTE_HOLD_MIN_FLOOR", "TRANSMUTE_HOLD_MAX_S",
    "TRANSMUTE_HOLD_TAP_EVERY_MS", "TRANSMUTE_HOLD_CYCLE_MS", "TRANSMUTE_HOLD_MINE_MS",
    "TRANSMUTE_HOLD_BANDS", "TRANSMUTE_HOLD_HAND_BOMB", "TRANSMUTE_HOLD_HAND_EVERY_MS",
    "TRANSMUTE_HOLD_HAND_PRESS_MS", "TRANSMUTE_HOLD_HAND_TIMING",
    "TRANSMUTE_HOLD_PHASE_OFFSET_MS", "TRANSMUTE_HOLD_PHASE_LATENCY_MS", "GAME_SPEED", "STATS_EXPORT_GAME_SPEED",
    "TRANSMUTE_HOLD_PULSE_TIMING", "TRANSMUTE_HOLD_PULSE_OFFSET_MS",
    "TRANSMUTE_REACT_FROM", "TRANSMUTE_REACT_PREDICT", "TRANSMUTE_REACT_AIM_MS",
    "TRANSMUTE_REACT_CLICK_AIM_MS",
    "TRANSMUTE_HOLD_CLICKS", "TRANSMUTE_HOLD_CLICKS_MIN_FLOOR", "TRANSMUTE_HOLD_CLICKS_DELAY_MS",
    "TRANSMUTE_HOLD_CLICKS_WINDOW_MS", "TRANSMUTE_HOLD_CLICKS_PRESS_MS", "TRANSMUTE_HOLD_CLICKS_GATE",
    "TRANSMUTE_HOLD_CLICKS_GAP_MS", "TRANSMUTE_HOLD_CLICKS_RESERVE_MS", "TRANSMUTE_HOLD_CLICKS_STYLE",
    "RESOURCE_PANEL_LOG", "RESOURCE_PANEL_INTERVAL_S", "TRANSMUTE_STATS", "STAR_CATCH_LEAD_MS",
    "SUIT_PROTOCOL_ACTUATE", "COMBO_ROWS_ACTUATE", "SELL_MODE", "SELL_BAR_TARGETS",
}) | {key for key, _name in LOOTBUG_REWARDS}

# The targets, modes and priorities changed most often: (key, label), in the order of the
# Home card "Run settings". Each must be in LIVE_KEYS: the card applies a change at once.
QUICK = (
    ("STAR_PREFER_ZONE", "Star zone"),
    ("STAR_SIGN", "Star sign"),          # owner 2026-12-13: which zodiac star is chased
    ("STAR_CHASE_MAXED", "Chase maxed stars"),   # owner 2026-12-27: for super stars
    ("STAR_AVOID_BOMB_PENALTY", "Stars avoid bomb penalty"),   # owner 2026-12-30
    ("EXP_GAIN_TARGET", "Exp Gain target"),
    ("veins_unlocked_to", "Veins unlocked to"),
    ("stocks.excess", "Bomb excess count"),
    ("MINE_HOLDS", "Mine holds"),
    ("TRANSMUTE_HOLD", "Transmute hold"),
    ("PLENTY_FIRST", "Plenty before Veinmorpher"),   # owner 2026-12-13: "Make simple way to switch"
    # owner 2026-12-27: "make that accessible on the UI as both a toggle and a variable"
    ("BOMB_DESTRUCT_ON", "Megabomb by depth"),
    ("BOMB_DESTRUCT_FLOOR", "Megabomb from floor"),
)
QUICK_KEYS = tuple(key for key, _label in QUICK)

SETTINGS = tuple(replace(_s, restart_required=_s.key not in LIVE_KEYS, quick=_s.key in QUICK_KEYS)
                 for _s in SETTINGS)


def check_unique(settings=SETTINGS):
    seen = set()
    for setting in settings:
        if setting.key in seen:
            raise ValueError(f"duplicate setting {setting.key}")
        seen.add(setting.key)
    sections = {section.name for section in SECTIONS}
    for setting in settings:
        if setting.section not in sections:
            raise ValueError(f"{setting.key}: section {setting.section!r} not declared in SECTIONS")
    unknown = (LIVE_KEYS | set(QUICK_KEYS)) - seen
    if unknown:
        raise ValueError(f"LIVE_KEYS / QUICK_KEYS name unknown settings: {sorted(unknown)}")
    if set(QUICK_KEYS) - LIVE_KEYS:
        raise ValueError(f"QUICK_KEYS must be live: {sorted(set(QUICK_KEYS) - LIVE_KEYS)}")


check_unique()


def section_names():
    return [section.name for section in SECTIONS]


def for_section(name):
    return [s for s in SETTINGS if s.section == name]


def install_defaults(namespace, section=None):
    """Define each registered default in `namespace` (config.settings globals)."""
    for setting in SETTINGS:
        if section is None or setting.section == section:
            namespace[setting.name] = setting.default


def apply_overrides(overrides, namespace):
    """Copy validated override values of registered sections into `namespace`."""
    for name in section_names():
        attrs = {s.key: s.name for s in for_section(name)}
        for key, value in overrides.get(name, {}).items():
            if key in attrs:
                namespace[attrs[key]] = value


def api_defaults(settings_module):
    """{section: {key: current value}} read from the settings module."""
    return {name: {s.key: getattr(settings_module, s.name) for s in for_section(name)}
            for name in section_names()}


def by_key(key):
    """The registered Setting named `key`, or None."""
    return next((s for s in SETTINGS if s.key == key), None)


def field(s):
    """JSON-serialisable description of one Setting (schema and quick-settings rows)."""
    out = {"key": s.key, "kind": s.kind, "default": s.default, "hint": s.hint,
           "unit": s.unit, "restart_required": s.restart_required}
    if s.kind in ("int", "float"):
        out["min"], out["max"] = s.min, s.max
    if s.kind == "choice":
        out["choices"] = list(s.choices)
    return out


def quick(settings_module):
    """Home card rows: the QUICK_KEYS fields with section and the value in use right now."""
    rows = []
    hidden = ({"PLENTY_FIRST", "BOMB_DESTRUCT_ON", "BOMB_DESTRUCT_FLOOR", "TRANSMUTE_HOLD"}
              if getattr(settings_module, "COMBO_ROWS_ACTUATE", False) else set())
    for key, label in QUICK:
        if key in hidden:
            # The replaced Run settings entries: hidden while the combo rows
            # actuate (PR 3), shown again when the switch is off. The patch
            # endpoint still accepts them, so no server refusal.
            continue
        s = by_key(key)
        rows.append({**field(s), "label": label, "section": s.section,
                     "value": getattr(settings_module, s.name)})
    return rows


def schema():
    """JSON-serialisable description for /api/config/schema and the dashboard form.
    Retired settings (phase 2: set on the Strategy card) are not shown."""
    out = {}
    for section in SECTIONS:
        fields = [field(s) for s in for_section(section.name) if not s.retired]
        out[section.name] = {"label": section.label, "note": section.note,
                             "tier": section.tier,
                             "restart_required": any(f["restart_required"] for f in fields),
                             "fields": fields}
    return out


# Settings tab, default view (docs/SIMPLIFY_PLAN.md S4, owner 2026-12-30: "Advanced
# fold enough"): Account, the Strategy sections and this short list are shown; every
# other setting sits under one closed "Advanced" fold. The list is what the owner
# changed in practice (the local-configuration tables of docs/CHANGELOG.md), as
# (section, key, label). A key may come from a hand-written section, so the pairs are
# checked against the API's defaults in tests/test_settings_layout.py, not here.
TUNING = (
    ("transmute_hold", "GAME_SPEED", "Game speed"),
    ("stocks", "stocks.excess", "Bomb excess count"),
    ("stocks", "stocks.start", "Bomb start count"),
    ("stocks", "stocks.band", "Bomb excess band"),
    ("mine_holds", "MINE_HOLDS", "Mine holds"),
    ("mine_holds", "DEEP_HOLD_FLOOR", "Deep hold floor"),
    ("tapping", "TAP_HOLD_MS", "Tap press time"),
    ("tapping", "INPUT_MIN_GAP_MS", "Gap between taps"),
    ("star_stream", "STAR_CATCH_LEAD_MS", "Star catch lead"),
    ("operation", "AUTO_RESUME_PAUSE_MIN", "Auto-resume after a pause"),
)

# Tiers of the default view; a section of any other tier (and every hand-written
# section) is under the Advanced fold.
DEFAULT_TIERS = ("Account", "Strategy")


def layout():
    """JSON-serialisable layout of the Settings tab for /api/config/layout."""
    return {"default_tiers": list(DEFAULT_TIERS),
            "tuning": [{"section": section, "key": key, "label": label}
                       for section, key, label in TUNING]}
