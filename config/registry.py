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

KINDS = ("int", "float", "bool", "choice", "text", "tags")


@dataclass(frozen=True)
class Setting:
    key: str                      # name in config.settings and in user_settings.json
    section: str                  # user_settings.json section (and dashboard card)
    default: object
    kind: str                     # int | float | bool | choice | text | tags
    min: float | None = None      # inclusive lower bound (int/float)
    max: float | None = None      # inclusive upper bound (int/float)
    choices: tuple = ()           # allowed strings (choice)
    groups: tuple = ()            # tags: ((group label, (tag, ...)), ...); the value is an ordered
                                  # list of these tags, each at most once (default: a tuple)
    hint: str = ""                # dashboard tooltip / help text
    unit: str = ""                # dashboard unit suffix
    restart_required: bool = True  # general settings need a process restart (False: LIVE_KEYS below)
    quick: bool = False           # shown on the dashboard Home card "Run settings" (QUICK_KEYS below)
    retired: bool = False         # phase 2: still saved and validated, but set on the Strategy card
                                  # (the bot no longer reads it; phase 6 removes the key)

    @property
    def name(self):
        """Attribute name in the settings module: the key itself. A key with a
        dot (`stocks.excess`) is not an identifier, so readers use `read`."""
        return self.key

    @property
    def tags(self):
        """Every tag of a tags setting, in group order."""
        return tuple(tag for _label, tags in self.groups for tag in tags)

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError(f"{self.key}: unknown kind {self.kind!r}")
        if self.kind == "tags":
            known = self.tags
            if not known or len(set(known)) != len(known):
                raise ValueError(f"{self.key}: tags settings need groups of distinct tags")
            if not isinstance(self.default, tuple) or len(set(self.default)) != len(self.default) \
                    or not set(self.default) <= set(known):
                raise ValueError(f"{self.key}: tags default must be a tuple of distinct known tags")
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

_STOCKS_NOTE = ('<b>Stock levels</b> (Tuning): the owner\'s "we have excess" charge count and its band, for '
                'the bomb rotation and Deep Delve. <code>stocks.excess</code>: the rotation fires Basic / '
                'Infinity / Chain / Mega above it, and Deep Delve is live while the larger of Plenty / Transmuter '
                'is at it, down to <code>excess - stocks.band</code>. <code>stocks.start</code>: the Transmuter '
                'pulse begins from this many Transmuter charges and then spends them to 0. Which bomb is on '
                'auto-fire does not depend on these counts: that is the Home card <b>Bombs &amp; drones</b>. '
                'Saved changes apply at once.')

_BOMB_NOTE = ('<b>Bombs</b> (Tuning): the bomb rotation, and when Mega / Infinity count as empty. '
              'The "we have excess" count is under <b>Bomb stock levels</b>; which bomb is on auto-fire is '
              'the Home card <b>Bombs &amp; drones</b>. Saved changes apply at once.')


_STAR_STREAM_NOTE = ('<b>Star stream</b> (features/stars.py): the rolling star and rainbow tracker on the '
                     'shared frame loop (one frame every ~0.43 s, compared over the last three). The catch lead '
                     'aims a moving star ahead for the capture and tap latency. Saved changes apply at once.')

# The tags of STAR_PRIORITY by group (features/star_priority.py reads them by
# name). Keep the zones in step with game/zones.py ZONE_ORDER and the stars
# with features/zodiac.py SIGNS; tests/test_star_priority.py compares them.
STAR_TAG_GROUPS = (
    ("By rule", ("target_veins", "cheapest", "most_left", "least_level", "deepest", "shallowest")),
    ("Vein zones", ("stone", "magma", "virtual", "space", "cloud", "atomic", "deepsea", "beach", "valley",
                    "jungle", "volcano", "jurassic", "roman", "industrial", "warfront", "neon")),
    ("Stars", ("aries", "taurus", "gemini", "cancer", "leo", "virgo", "libra", "scorpio", "sagittarius",
               "capricorn", "aquarius", "pisces", "ophiuchus", "orion", "hercules", "draco")),
    ("Worlds", ("w1", "w2", "w3")),
)

# What the dashboard needs to show the tags: names and icons
# (web/static/images/game/), the orders, and the tag that always comes last.
_STAR_TAG_NAMES = {"target_veins": "Zone a target needs", "cheapest": "Cheapest star",
                   "most_left": "Most levels left", "least_level": "Lowest level", "deepest": "Deepest floor",
                   "shallowest": "Shallowest floor", "w1": "World 1", "w2": "World 2", "w3": "World 3"}
_STAR_TAG_ICONS = {**{zone: f"{zone}_veins" for zone in STAR_TAG_GROUPS[1][1] if zone not in ("warfront", "neon")},
                   **{sign: sign for sign in STAR_TAG_GROUPS[2][1]}}
TAG_DETAILS = {"STAR_PRIORITY": {
    "tag_names": {tag: _STAR_TAG_NAMES.get(tag, tag.capitalize()) for _label, tags in STAR_TAG_GROUPS for tag in tags},
    "tag_icons": _STAR_TAG_ICONS,
    "orders": ["cheapest", "most_left", "least_level", "deepest", "shallowest"],
    "tail": "deepest",
}}

_STARS_NOTE = ('<b>Star chasing</b> (Strategy tier): which star floor to follow and how deep to chase. '
               'Since phase 4b the activities and the floor '
               'actuator own the move; these are the inputs they read. The account\'s deepest unlocked vein '
               'zone caps the star floors under <b>Account</b>. Saved changes apply at once.')

_PRESTIGE_NOTE = ('<b>Prestige and experience</b> (Strategy tier): the Exp Gain buying target and how '
                  'long a due prestige may hold for a buff or the XP bar. The prestige rule and its target '
                  'levels are fields of the Home <b>Strategy</b> card; these are the remaining knobs the '
                  'prestige code reads. Saved changes apply at once.')

_MINE_HOLDS_NOTE = ('<b>Mine holds</b> (Tuning, features/mine_holds.py): background holds on the deep '
                    'floors while nothing else needs the game. They do not choose a bomb. Saved changes '
                    'apply at once.')

_TRANSMUTE_HOLD_NOTE = ('<b>Transmuter pulse</b> (Tuning, features/transmute_hold.py): how the pulse and its '
                        'clicks are timed. Whether a situation pulses at all, and with how many clicks, is its row '
                        'on the Home card <b>Bombs &amp; drones</b>. Saved changes apply at once.')

_OPERATION_NOTE = ('<b>Operation</b> (System tier): how a running bot behaves on this device or host. '
                   'Saved changes apply at once where marked live; the rest needs a restart.')

_BUFF_ZONE_NOTE = ('<b>Buff zone</b> (owner 2026-12-10, features/buff_zone.py): watchers on the frame loop / '
                   'star stream frames that read the left buff column. "act": the star buff start queues the floor '
                   'manager at once and the star buff end is noticed faster. "observe": detect, log and save '
                   'fixtures under <code>temp/buffzone/</code>, react to nothing. The Chaos Totem on a Bomb '
                   'Recharge buff is not set here: its one switch is the workflow <b>Buff zone: Chaos Totem on '
                   'Bomb Recharge</b> (needs <code>images/workflows/hud/bomb_recharge_buff_tpl.png</code>, inert '
                   'until it exists). Saved changes apply at once.')

_RESOURCE_PANEL_NOTE = ('<b>Resource panel</b> (features/resource_panel.py): reads the collected-resources panel '
                        '(top right of the mine: gain, stock and icon per row) on the frame loop, records the stocks '
                        'as balances (Resources tab, targets, star levels) and appends the rows to <code>temp/resource_panel.csv</code> (floor, auto-fire bomb and transmute-hold '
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
                'that keep a menu navigation from repeating every tick. '
                'Saved changes apply at once where marked live; the rest needs a restart.')

SECTIONS = (
    Section("account", "Account", _ACCOUNT_NOTE, "Account"),
    Section("stocks", "Bomb stock levels", _STOCKS_NOTE, "Tuning"),
    Section("bombs", "Bombs", _BOMB_NOTE, "Tuning"),
    Section("mine_holds", "Mine holds", _MINE_HOLDS_NOTE, "Tuning"),
    Section("transmute_hold", "Transmuter pulse", _TRANSMUTE_HOLD_NOTE, "Tuning"),
    Section("stars", "Star chasing", _STARS_NOTE, "Strategy"),
    Section("prestige", "Prestige and experience", _PRESTIGE_NOTE, "Strategy"),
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
# - stocks.excess / stocks.band (owner 2026-12-04, then BOMB_EXCESS and
#   BOMB_EXCESS_RANGE): one "we have excess" charge
#   count: the bomb rotation fires Basic/Infinity/Chain above it (bomb_count_gt
#   without a value) and Deep Delve is live from it, down to excess - band.
#   It no longer picks the auto-fire bomb (the combo rows do).
# - BOMB_EXCESS_CLEAR (owner 2026-12-04: off): a bomb_count_gt condition without a
#   value needs it on. The built-in rotation no longer uses it: Chain (2026-12-06),
#   Infinity (2026-12-11) and Basic and Mega (2026-12-15) all pass value "excess"
#   and fire above stocks.excess regardless (owner: on deep clears their damage
#   matters more spread out than dumped at once, was why it was off).
# - BOMB_DESTRUCT_MIN (owner 2026-12-04): Mega / Infinity count as empty below it, and
#   the Founders bomb fires when both are. The floor from which they replaced the
#   resource bombs (BOMB_DESTRUCT_FLOOR, with its switch BOMB_DESTRUCT_ON) is a floor
#   step on a combo row now (PR 5 of docs/COMBO_ROWS_PLAN.md).
# Order is the dashboard order and the API key order (same as the old hand-written dicts).
SETTINGS = (
    # Account tier: the one progress fact the bot must be told.
    Setting("veins_unlocked_to", "account", 0, "int",
            hint='the last floor of the deepest vein zone the account has unlocked (60: Valley, 66: Jungle; '
                 '0: none known, no limit). The star-floor cap and the Veinmorpher limit both derive from it',
            min=0, max=1000),
    # Tuning tier: stock levels (design 4). The module attribute is the key
    # (old R12, 2026-12-30: the BOMB_EXCESS* and STAR_MAX_FLOOR names are gone).
    Setting("stocks.excess", "stocks", 1050, "int",
            hint='"we have excess" charge count: the bomb rotation fires Basic/Chain/Infinity/Mega above it, '
                 'and Deep Delve is live while the larger of Plenty / Transmuter is at it',
            min=1, max=100000),
    Setting("stocks.start", "stocks", 100, "int",
            hint='the Transmuter pulse begins only from this many Transmuter charges. Once pulsing it keeps '
                 'going down to 0',
            min=0, max=100000),
    Setting("stocks.band", "stocks", 100, "int",
            hint='hysteresis below the excess count: Deep Delve stays live until the larger stock is this '
                 'far below stocks.excess',
            min=0, max=100000),
    _b("BOMB_EXCESS_CLEAR", False, "bool",
       'on: a bomb_count_gt condition with no value uses the excess count; off (default): it does not fire. '
       'The built-in bomb rotation passes value "excess" for Chain, Infinity, Basic and Mega and ignores this switch'),
    _b("BOMB_DESTRUCT_MIN", 50, "int",
       'a Bombs & drones row that names Mega or Infinity: the bomb counts as empty below this many '
       'charges and the other one fires; when both are, the Founders bomb goes on auto-fire (back to '
       'Mega/Infinity from 3x this)',
       min=0, max=100000),
    # Owner 2026-12-11: a forgotten pause (61 min) cost a run; resume after this long.
    Setting("AUTO_RESUME_PAUSE_MIN", "operation", 15, "int",
            hint='"Pause after current" ends by itself after this many minutes (0: never)',
            unit="min", min=0, max=1440),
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
    # Owner 2026-12-09: Exp Gain (World 2 row, x(1 + 0.15 L) on all XP) first; 24 is the owner value.
    Setting("EXP_GAIN_TARGET", "prestige", 0, "int",
            hint='0: off. Otherwise, from the first World 2 floor until the Experience Gain upgrade reaches '
                 'this level, Craft + Buy buys only the pickaxe and Exp Gain (then Buy All again). It gates '
                 'buying only; the bomb on auto-fire is the Bombs & drones row',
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
    # Owner 2026-12-09 21:50: no active "max depth" check for now.
    Setting("FLOOR_PANEL_READ", "operation", False, "bool",
            hint='on: the floor manager opens Floor Select every 1-2 min (until World 1 is cleared or the '
                 'progression climb floor is reached) to read the deepest floor. Off (default): the deepest '
                 'floor follows the exact floors seen passively (floor banners, floor taps)'),
    # The floor Auto guard (features/floor_auto.py). Both lived in the retired
    # crafting worker's settings section (2026-12-30) and moved here.
    Setting("FLOOR_AUTO_GUARD", "operation", True, "bool",
            hint='keep auto-descend on: when the floor Auto toggle (below the floor button) shows dark red, '
                 'take the game, confirm on a fresh screenshot and tap it back to green; never while paused'),
    Setting("FLOOR_AUTO_GUARD_REQUEST", "operation", False, "bool",
            hint='trial (default off): when floor Auto is found off, the guard asks for an urgent floor check '
                 '(floor_manager), which switches it on, instead of tapping itself; it still taps when '
                 'floor_manager is off or Auto is not on after 20 s. Off: the guard taps and only records '
                 'that it would have asked'),
    Setting("FLOOR_AUTO_CHECK_INTERVAL_S", "operation", 5.0, "float",
            hint='seconds between floor Auto checks; a check only reads the latest screenshot unless Auto is off',
            unit="s", min=5, max=3600),
    Setting("STAR_CHASE_FROM_FLOOR", "stars", 48, "int",
            hint='progression: follow the star floors once this floor is reached (48: the first World 2 range; '
                 'was 42, the end of World 1)',
            min=1, max=1000),
    # Owner 2026-12-30: one ordered tag list replaces STAR_PREFER_ZONE (owner
    # 2026-12-05) and STAR_SIGN (owner 2026-12-13). docs/STAR_PRIORITY.md.
    Setting("STAR_PRIORITY", "stars", ("target_veins",), "tags",
            hint='which star floor star chasing goes to: tags in order of priority. A zone, world or star '
                 'keeps its star floors when it has any (else it is skipped); cheapest (the star whose next '
                 'level costs the fewest stars), most_left (most levels still to gain), least_level, deepest '
                 'and shallowest keep the best floor by that order. An earlier tag decides, a later one only '
                 'chooses among the floors the earlier ones left, and deepest is always the last entry. '
                 'target_veins: the vein zone a waiting build target is short of. A star at its level cap is '
                 'skipped even when named here; a floor whose glyph is unread matches no star and cannot be '
                 'ranked by level or cost',
            groups=STAR_TAG_GROUPS),
    # Owner 2026-12-27: super stars also come from maxed stars, so hunt on.
    Setting("STAR_CHASE_MAXED", "stars", False, "bool",
            hint='on: when every known star floor is at its level cap, star chasing still goes to the best of '
                 'them (for super stars) by the star priority above; a star with levels left always comes '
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
            hint='on: hold the mine field in the background from MINE_HOLDS_MIN_FLOOR, whenever nothing '
                 'else needs the game',
            choices=("off", "on")),
    Setting("MINE_HOLDS_MIN_FLOOR", "mine_holds", 90, "int",
            hint='mine holds from this read floor on (55: the "Ultra crit+ only" floors; 90: the deep floors, '
                 'where the old 0 = "from BOMB_DESTRUCT_FLOOR" pointed)',
            min=1, max=1000),
    Setting("MINE_HOLDS_FRAMES", "mine_holds", "own", "choice", choices=("own", "shared"),
            hint='trial (default own): where a round of holds gets its picture of the mine. own: a capture of '
                 'its own before every round, as always. shared: the newest frame of the frame loop (at most '
                 '1 s old), no capture; the holds then follow each other more closely'),
    Setting("MINE_HOLDS_MS", "mine_holds", 500, "int",
            hint='length of one hold; another feature waits at most this long for the screen',
            unit="ms", min=100, max=2000),
    Setting("TRANSMUTE_HOLD_HAND_PRESS_MS", "transmute_hold", 100, "int",
            hint='pulse timing phase and react: length of one Fire press; 0 or anything shorter than the '
                 'minimum press for the input backend (core/tapper.min_press_ms: adb 100, gRPC 20) sends that '
                 'minimum',
            unit="ms", min=0, max=3000),
    Setting("TRANSMUTE_HOLD_PHASE_LATENCY_MS", "transmute_hold", 235, "int",
            hint='pulse timing phase: the time from the tap call to the Transmuter landing, on the clock '
                 'that stamps frames at their arrival (so the screenshot age is included). Measured from the '
                 'swipe call: live trials 226 / 239 ms, v3 257; a harness or anything between the press call '
                 'and the swipe adds to it. Fixed, not fitted live',
            unit="ms", min=0, max=2000),
    # Owner 2026-12-16: the game speed replaces TRANSMUTE_HOLD_PHASE_PERIOD_MS;
    # the auto-fire period is 1250 ms / speed (hold_phase.auto_fire_period_s).
    # Fixed, not fitted live; the period the frames imply is only logged.
    Setting("GAME_SPEED", "transmute_hold", 2.08, "float",
            hint='pulse timing phase and react: the overall game speed, as shown in game on a World 1 or 2 '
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
    # Owner 2026-12-16: the pulsed Transmuter timed from the auto-fire timer bar
    # (features/hold_phase.py) so it marks the set just before the auto-fire
    # bomb clears it.
    Setting("TRANSMUTE_HOLD_PULSE_TIMING", "transmute_hold", "interval", "choice",
            hint='pulse: when the Transmuter is tapped. interval (default): once per auto-fire period '
                 '(GAME_SPEED and the floor), not aligned to it; phase: timed from the auto-fire timer bar so the Transmuter '
                 'lands TRANSMUTE_HOLD_PULSE_OFFSET_MS against the auto-fire Plenty (an unreadable bar falls '
                 'back to the interval). Uses GAME_SPEED, TRANSMUTE_HOLD_PHASE_LATENCY_MS and '
                 'TRANSMUTE_HOLD_HAND_PRESS_MS; react: from the frames the emulator pushes (gRPC input only, from '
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
            hint='pulse clicks: taps = the row\'s number of presses; hold = one press held over the '
                 'window (comparison, owner 2026-12-20)',
            choices=("taps", "hold")),
    Setting("TRANSMUTE_HOLD_CLICKS_GATE", "transmute_hold", "off", "choice",
            hint='pulse clicks (phase): off = click after every phase pulse; marks = click only when a fresh '
                 'frame shows the set Transmuter-marked (count_icons)',
            choices=("off", "marks")),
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
            hint='on (default): log every readable row of the collected-resources panel to '
                 'temp/resource_panel.csv; off: no log. The totals update the recorded balances either way',
            choices=("off", "on")),
    Setting("RESOURCE_PANEL_INTERVAL_S", "resource_panel", 1.0, "float",
            hint='seconds between two panel reads, for the balances and the log (frames come every ~0.43 s)',
            unit="s", min=0.5, max=60.0),
    # Do the Transmuter pulses land? (features/transmute_stats.py, docs/TRANSMUTE_STATS.md)
    Setting("TRANSMUTE_STATS", "resource_panel", "off", "choice",
            hint='on: watch every frame the emulator draws and count which Transmuter pulses mark the rocks, '
                 'and why the others do not, to temp/transmute_stats.jsonl and every 5 minutes to the log '
                 '(gRPC only, about 25 % of one core, no taps); read it with tools/transmute_stats.py report. '
                 'off (default): nothing',
            choices=("off", "on")),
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
    "veins_unlocked_to", "stocks.excess", "stocks.start", "stocks.band", "BOMB_EXCESS_CLEAR",
    "BOMB_DESTRUCT_MIN", "AUTO_RESUME_PAUSE_MIN", "EXP_GAIN_TARGET",
    "FLOOR_PANEL_READ", "FLOOR_AUTO_GUARD_REQUEST", "STAR_CHASE_FROM_FLOOR", "STAR_PRIORITY", "STAR_CHASE_MAXED", "STAR_AVOID_BOMB_PENALTY",
    "MINE_HOLDS", "MINE_HOLDS_MIN_FLOOR", "MINE_HOLDS_MS", "MINE_HOLDS_FRAMES", "BUFF_ZONE_MODE",
    "PRESTIGE_HOLD_MAX_MIN", "PRESTIGE_HOLD_XP_FRACTION", "OVERLAY_GUARD",
    "TRANSMUTE_HOLD_HAND_PRESS_MS", "TRANSMUTE_HOLD_PHASE_LATENCY_MS", "GAME_SPEED",
    "STATS_EXPORT_GAME_SPEED", "TRANSMUTE_HOLD_PULSE_TIMING", "TRANSMUTE_HOLD_PULSE_OFFSET_MS",
    "TRANSMUTE_REACT_FROM", "TRANSMUTE_REACT_PREDICT", "TRANSMUTE_REACT_AIM_MS",
    "TRANSMUTE_REACT_CLICK_AIM_MS", "TRANSMUTE_HOLD_CLICKS_DELAY_MS", "TRANSMUTE_HOLD_CLICKS_WINDOW_MS",
    "TRANSMUTE_HOLD_CLICKS_PRESS_MS", "TRANSMUTE_HOLD_CLICKS_GATE", "TRANSMUTE_HOLD_CLICKS_GAP_MS",
    "TRANSMUTE_HOLD_CLICKS_RESERVE_MS", "TRANSMUTE_HOLD_CLICKS_STYLE", "RESOURCE_PANEL_LOG",
    "RESOURCE_PANEL_INTERVAL_S", "TRANSMUTE_STATS", "STAR_CATCH_LEAD_MS", "SELL_MODE", "SELL_BAR_TARGETS",
}) | {key for key, _name in LOOTBUG_REWARDS}

# The targets, modes and priorities changed most often: (key, name, what it does in plain
# words), in the order of the Run page. Each must be in LIVE_KEYS: the card applies a change at once.
QUICK = (
    ("STAR_PRIORITY", "Which star floor first",
     "The first tag that fits decides; the next ones choose among the floors it left."),   # owner 2026-12-30: zones, worlds, stars and orders in one list
    ("STAR_CHASE_MAXED", "Also stars at their highest level",
     "When no star can gain a level, still go to star floors for super stars."),   # owner 2026-12-27: for super stars
    ("STAR_AVOID_BOMB_PENALTY", "Skip floors that slow bombs",
     "Ignore star floors on which bombs recharge more slowly."),   # owner 2026-12-30
    ("STAR_CHASE_FROM_FLOOR", "Climb to floor",
     "Climb first, then stars goes this deep before it follows stars. In a prestige run, Hold a floor stays here."),
    ("PRESTIGE_HOLD_MAX_MIN", "Wait for buffs, at most",
     "A due prestige waits this long in total while an Exp or star buff runs or the next level is close. 0: no wait."),
    ("EXP_GAIN_TARGET", "Exp Gain target",
     "From World 2, buy only the pickaxe and Exp Gain until Exp Gain has this level. 0: off."),
    ("veins_unlocked_to", "Veins unlocked to",
     "The last floor of the deepest vein zone you have. Star floors and the Veinmorpher stop there. 0: no limit."),
    ("stocks.excess", "Bombs to spare",
     "The bomb rotation and the contract jumps start at this many charges."),
    ("MINE_HOLDS", "Hold the mine",
     "Press and hold the mine on deep floors while nothing else needs the game."),
    # The four entries that chose a bomb (Transmute hold, Plenty before
    # Veinmorpher, Megabomb by depth / from floor) went with the old rules:
    # the Home card "Bombs & drones" has a row per situation instead.
)
QUICK_KEYS = tuple(key for key, _label, _text in QUICK)
# The activity a quick field is shown under (config/strategies.py LAYOUT_PLACES).
# A key not named here is under "Other settings" on the Run page.
QUICK_PLACE = {
    "STAR_PRIORITY": "stars", "STAR_CHASE_MAXED": "stars",
    "STAR_AVOID_BOMB_PENALTY": "stars", "STAR_CHASE_FROM_FLOOR": "stars",
    "PRESTIGE_HOLD_MAX_MIN": "prestige",
    "EXP_GAIN_TARGET": "buying",
}
QUICK_PLACES = ("run", "stars", "prestige", "buying")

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
    if set(QUICK_PLACE) - set(QUICK_KEYS) or set(QUICK_PLACE.values()) - set(QUICK_PLACES):
        raise ValueError("QUICK_PLACE names an unknown quick key or place")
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
            # a tags default is a tuple; the module holds a list, as a saved value is one
            namespace[setting.name] = list(setting.default) if setting.kind == "tags" else setting.default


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


def read(settings_module, key):
    """The value of registered setting `key` in use right now (its default when
    the module does not hold it). The one way to read a key that is not an
    identifier (`stocks.excess`); call it inside a function, never at import
    time, so a live setting applies at once."""
    return getattr(settings_module, key, by_key(key).default)


def field(s):
    """JSON-serialisable description of one Setting (schema and quick-settings rows)."""
    out = {"key": s.key, "kind": s.kind, "default": s.default, "hint": s.hint,
           "unit": s.unit, "restart_required": s.restart_required}
    if s.kind == "tags":
        out["default"] = list(s.default)
        out["groups"] = [{"label": label, "tags": list(tags)} for label, tags in s.groups]
        out.update(TAG_DETAILS.get(s.key, {}))
    if s.kind in ("int", "float"):
        out["min"], out["max"] = s.min, s.max
    if s.kind == "choice":
        out["choices"] = list(s.choices)
    return out


def quick(settings_module):
    """Rows of the Run page: the QUICK_KEYS fields with section and the value in use right now."""
    rows = []
    for key, label, text in QUICK:
        s = by_key(key)
        rows.append({**field(s), "label": label, "text": text, "section": s.section,
                     "place": QUICK_PLACE.get(key, "run"),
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
