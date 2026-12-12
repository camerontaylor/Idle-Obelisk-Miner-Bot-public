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


_BOMB_NOTE = ('<b>Bomb Stock</b>: one "we have excess" charge count used by the bomb rotation '
              '(bomb_count_gt without a value), the Plenty/Transmuter contract auto-fire '
              '(resource_min "excess") and the Exp Bomb tier "excess:1"; auto-fire stops at '
              'excess minus the range. Saved changes apply at once, no restart.')


_STAR_STREAM_NOTE = ('<b>Star stream</b> (experiment, features/star_stream.py): a rolling star and rainbow '
                     'tracker on one frame every ~0.43 s, compared over the last three frames. "shadow" runs it '
                     'beside the Stars worker without tapping and journals both to <code>temp/shadow/</code> '
                     '(compare with tools/shadow_compare.py); "on" replaces the Stars worker\'s 2 s bursts. '
                     'Rollback: "off". Settings require a bot restart.')

_FLOORS_NOTE = ('<b>Floor priority</b> (owner 2026-12-05): who decides the floor. Since phase 2 the '
                'floor mode and the prestige levels are fields of the Home <b>Strategy</b> card; the controls '
                'here are retired (kept for a rollback). '
                '<code>contracts</code>: park on a star floor only while the Auto-catch buff runs, otherwise '
                'Contracts: Deep Delve (when switched on) jumps to the contract floor; '
                '<code>stars</code>: always follow the star floors; '
                '<code>leveling</code>: no star floors, no contract jumps, floor Auto climbs; '
                '<code>progression</code> (after a prestige): climb to the climb floor (star parking only with the '
                'buff), then follow the star floors. <b>Mine holds</b>: background holds on the deep floors '
                '(features/mine_holds.py). Saved changes apply at once, no restart.')

_BUFF_ZONE_NOTE = ('<b>Buff zone</b> (owner 2026-12-10, features/buff_zone.py): watchers on the Stars worker / '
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

_TUNING_NOTE = ('<b>Tuning</b>: how the bot does things whatever the strategy is, for example timings '
                'that keep a menu navigation from repeating every tick. Phase 6 moves the rest of the '
                'timing and stock thresholds here.')

SECTIONS = (
    Section("floors", "Floor priority", _FLOORS_NOTE),
    Section("bombs", "Bomb Stock", _BOMB_NOTE),
    Section("star_stream", "Star stream", _STAR_STREAM_NOTE),
    Section("buff_zone", "Buff zone", _BUFF_ZONE_NOTE),
    Section("resource_panel", "Resource panel", _RESOURCE_PANEL_NOTE),
    Section("tuning", "Tuning", _TUNING_NOTE),
)

# Per-section cross-field checks (hook point). Register `section -> callable(values, path)`;
# config.validation.validate_settings calls it with the section's validated dict after the
# per-key rules pass, and the callable raises ValueError (use validation._error) on a
# violation. Empty today: no migrated section needs one (scroll's padding check is still
# hand-written in validate_settings). Example: CROSS_CHECKS["scroll"] = check_scroll.
CROSS_CHECKS = {}


def _b(key, default, kind, hint, **kw):
    return Setting(key, "bombs", default, kind, hint=hint, **kw)


# Owner rationale (moved here from config/settings.py when the section was migrated):
# - BOMB_EXCESS / BOMB_EXCESS_RANGE (owner 2026-12-04): one "we have excess" charge
#   count for every rule that spends a stock down: the bomb rotation fires
#   Basic/Infinity/Chain above it (bomb_count_gt without a value), Plenty/Transmuter go
#   on auto-fire for contracts from it (exp_autofire resource_min "excess"), the Exp
#   Bomb fires on any floor from it (tier "excess:1"). Auto-fire stays on until
#   BOMB_EXCESS - RANGE.
# - BOMB_EXCESS_CLEAR (owner 2026-12-04: off): the rotation's extra Fire All of
#   Basic / Mega / Infinity above BOMB_EXCESS (Chain always, owner 2026-12-06). Off because on deep clears their
#   damage matters more spread out than dumped at once.
# - BOMB_DESTRUCT_FLOOR / BOMB_DESTRUCT_MIN (owner 2026-12-04): from this floor resource
#   bombs are slow and wasteful, so Mega or Infinity (more charges) goes on auto-fire,
#   and the Founders bomb when both are below BOMB_DESTRUCT_MIN.
# - BOMB_GRAINBOW_* (owner 2026-12-04), active while the "Grainbow" workflow is on: up
#   to MAX_FLOOR auto-fire stays off (it cannot stop in time for a Golden Rainbow floor)
#   and the drone pause mode is set to PAUSE_MODE; a frozen rainbow floor (at most
#   FROZEN_PX changed px between frames) gets one Transmuter + one Plenty. Deeper, or
#   with the workflow off: pause mode off.
# - BOMB_FARM_PULSE (owner 2026-12-04: off): while a target farms, True = the farm pulse
#   (auto-fire on 0.6 s per bomb, one charge each, every 50 s); False = the Transmuter
#   (else Plenty) on plain auto-fire. A pulse belongs in a Grainbow workflow if anywhere,
#   and should then use the single Fire button.
# Order is the dashboard order and the API key order (same as the old hand-written dicts).
SETTINGS = (
    _b("BOMB_EXCESS", 1050, "int",
       '"we have excess" charge count: the bomb rotation fires Basic/Infinity/Chain above it, '
       'Plenty/Transmuter go on auto-fire for contracts from it, the Exp Bomb fires on any floor from it',
       min=1, max=100000),
    _b("BOMB_EXCESS_RANGE", 100, "int",
       'auto-fire (Plenty/Transmuter, Exp on any floor) stays on until the stock is this far below the excess count',
       min=0, max=100000),
    _b("BOMB_EXCESS_CLEAR", False, "bool",
       'on: the bomb rotation also Fire-Alls Basic, Mega and Infinity when above the excess count '
       '(Chain fires above it regardless, owner 2026-12-06); '
       'off (default): they are left to the drones (damage spread over deep floors)'),
    _b("BOMB_FARM_PULSE", False, "bool",
       'while a targeted upgrade farms: on = fire one Transmuter and one Plenty about every 50 s '
       '(auto-fire on for 0.6 s each); off (default) = Transmuter (else Plenty) on plain auto-fire'),
    _b("BOMB_DESTRUCT_FLOOR", 60, "int",
       'from this floor the floor manager puts Mega or Infinity (more charges) on auto-fire instead of '
       'the Exp Bomb or Plenty/Transmuter',
       min=1, max=100000),
    _b("BOMB_DESTRUCT_MIN", 50, "int",
       'Mega/Infinity count as empty below this many charges; when both are, the Founders bomb goes on '
       'auto-fire (back to Mega/Infinity from 3x this)',
       min=0, max=100000),
    _b("BOMB_GRAINBOW_MAX_FLOOR", 30, "int",
       'Grainbow hunting (workflow "Grainbow" on): up to this floor auto-fire stays off and the drone '
       'pause mode is on, so Golden Rainbow floors wait for one Transmuter + one Plenty',
       min=1, max=100000),
    _b("BOMB_GRAINBOW_PAUSE_MODE", "grainbow", "choice",
       'drone pause mode while hunting: grainbow (Golden Rainbow floors), rainbow (every Rainbow floor) or golden',
       choices=("grainbow", "rainbow", "golden")),
    _b("BOMB_GRAINBOW_FROZEN_PX", 150, "int",
       'a rainbow floor counts as paused when at most this many pixels change between frames '
       '(paused: 0-150, drones running: 443+)',
       min=0, max=1000000),
    # Owner 2026-12-05: the floor priority was a code change per run goal
    # (star_floor mode in config_workflows.py); now one setting.
    Setting("FLOOR_PRIORITY", "floors", "contracts", "choice",
            hint='contracts: star floor only with the Auto-catch buff, else contract jumps (Deep Delve); '
                 'stars: always follow star floors; leveling: floor Auto climbs (no star floors, no contract jumps); '
                 'progression: climb to the climb floor, then follow star floors; '
                 'veinmorph: stars while the Veinmorpher Bomb is in excess (BOMB_EXCESS), else contracts '
                 '(delving floors with Deep Delve); '
                 'pets: progression floors with short runs for the Happy-Bot pet (level-ups at 100+) and the '
                 'Dwarf quest (World 2 upgrade buys): prestige at PETS_PRESTIGE_LEVEL, Buy All without the '
                 'BUY_ALL_PASSES limit and once more right before the prestige; '
                 'happybot: pets with shorter runs for Happy-Bot: prestige at HAPPYBOT_PRESTIGE_LEVEL, the Exp '
                 'Bomb from HAPPYBOT_EXP_FLOOR (HAPPYBOT_EXP_EXCESS_FLOOR while in excess) instead of after Exp Gain; '
                 'delve_stars: Deep Delve contract jumps while Plenty / the Transmuter is in excess (workflow '
                 'Contracts: Deep Delve on), else follow star floors (STAR_PREFER_ZONE auto: the zone a waiting '
                 'target is short of); platinize: permanent star tracking on the lowest Stone floor (1-8), no '
                 'contract jumps, no Exp',
            choices=("contracts", "stars", "leveling", "progression", "veinmorph", "pets", "happybot", "delve_stars",
                     "platinize"),
            retired=True),
    # Owner 2026-12-10: the pets mode's faster cycle. Level-ups at 100+ per minute peak at a
    # prestige around 120-130, but World 2 upgrade rows (the Dwarf quest) only come from ~30 min
    # into a run. 160 (owner 2026-12-10, from the ore timing: ~49 min, through Crabrock on 53 and
    # arriving at Hailstone/Frostbite on 55; 150 at ~40 min ended on floor 51; temp/metrics.csv, 11 runs).
    Setting("PETS_PRESTIGE_LEVEL", "floors", 160, "int",
            hint='FLOOR_PRIORITY pets: prestige at this level (no PRESTIGE_MAX_LEVEL buffer; 30 min without a '
                 'level-up still prestiges). 0: PRESTIGE_TARGET_LEVEL / PRESTIGE_MAX_LEVEL as in the other modes',
            min=0, max=999, retired=True),
    # Owner 2026-12-11, floor mode happybot: tools/happybot_model.py puts the most level-ups at
    # 100+ per minute at a prestige around 130-140 with the Exp Bomb on World 1 floors (~2.3-3.2
    # per minute against ~1.2 in pets runs); tuned per run from the prestige reviews.
    Setting("HAPPYBOT_PRESTIGE_LEVEL", "floors", 135, "int",
            hint='FLOOR_PRIORITY happybot: prestige at this level (no PRESTIGE_MAX_LEVEL buffer; 30 min without '
                 'a level-up still prestiges). 0: PRESTIGE_TARGET_LEVEL / PRESTIGE_MAX_LEVEL',
            min=0, max=999, retired=True),
    # A charge adds XP in proportion to the floor's own XP, so a short stock waits for deeper
    # floors and a surplus starts earlier (floor 30 ~ level 120 at ~9 min, 22 ~ level 100).
    # Owner 2026-12-11: a forgotten pause (61 min) cost a run; resume after this long.
    Setting("AUTO_RESUME_PAUSE_MIN", "floors", 15, "int",
            hint='"Pause after current" ends by itself after this many minutes (0: never)',
            unit="min", min=0, max=1440),
    Setting("HAPPYBOT_EXP_FLOOR", "floors", 30, "int",
            hint='FLOOR_PRIORITY happybot: the Exp Bomb fires from this floor (with the BOMB_EXCESS_RANGE buffer)',
            min=1, max=200),
    Setting("HAPPYBOT_EXP_EXCESS_FLOOR", "floors", 22, "int",
            hint='FLOOR_PRIORITY happybot: the Exp Bomb fires from this floor while its stock is in excess '
                 '(BOMB_EXCESS, down to BOMB_EXCESS - BOMB_EXCESS_RANGE)',
            min=1, max=200),
    # Owner 2026-12-08: prestige at a level picked offline (tools/prestige_target.py: the hold
    # floor's XP rate with/without Exp, Exp supply, arrival time), so interruptions do not move it.
    Setting("PRESTIGE_TARGET_LEVEL", "floors", 0, "int",
            hint='0: prestige by the XP-bar rule (auto_prestige rule "xp"). Otherwise prestige once this '
                 'level is reached (30 min without a level-up still prestiges). Pick it with '
                 'tools/prestige_target.py',
            min=0, max=999, retired=True),
    # Owner 2026-12-09 21:40: a buffer above the target, ended by the Exp Bomb running out.
    Setting("PRESTIGE_MAX_LEVEL", "floors", 0, "int",
            hint='0: off. Above PRESTIGE_TARGET_LEVEL: from the target up to this level the prestige waits '
                 'while the Exp Bomb has charges (prestige once it is out, under 60), and prestiges at this '
                 'level regardless, keeping a large stockpile for the next runs',
            min=0, max=999, retired=True),
    # Owner 2026-12-11: "Hold back a prestige" while a valuable buff runs (Elixir 3x
    # Experience, the star buffs) or the XP bar is past half way to the next level.
    Setting("PRESTIGE_HOLD_MAX_MIN", "floors", 8, "int",
            hint='0: off. Otherwise a due prestige waits while the 3x Experience buff or a star buff (telescope '
                 '2x, 3x Super Star) shows, or while the XP bar is past PRESTIGE_HOLD_XP_FRACTION of the level, '
                 'for at most this many minutes per run in total; then it prestiges anyway. Not at '
                 'PRESTIGE_MAX_LEVEL',
            unit="min", min=0, max=60),
    Setting("PRESTIGE_HOLD_XP_FRACTION", "floors", 0.5, "float",
            hint='0: off. A due prestige waits while the XP bar (the latest HUD reading, at most 2.5 min old) is '
                 'more than this fraction of the way to the next level (counts against PRESTIGE_HOLD_MAX_MIN)',
            min=0, max=0.99),
    # Owner 2026-12-11: the Elixir drone's 3x Experience buff -> Exp Bomb on auto-fire.
    Setting("EXP_BUFF_AUTOFIRE", "floors", True, "bool",
            hint='on (default): while the 3x Experience buff shows, the Exp Bomb goes on auto-fire whenever it '
                 'has charges, over every other choice, except a target farming its floor, Grainbow hunting, '
                 'and floors from BOMB_DESTRUCT_FLOOR outside prestige runs unless Exp is in excess'),
    Setting("CRAFT_BUY_UPGRADES", "floors", True, "bool",
            hint='on (default): "Craft All + Buy All" also opens the Upgrades page and buys (Buy All, or the '
                 'pickaxe while a target farms World 2). Off: it only crafts (owner 2026-12-08: off for a '
                 'challenge run)', retired=True),
    # Owner 2026-12-09: Exp Gain (World 2 row, x(1 + 0.15 L) on all XP) first; 24 is the owner value.
    Setting("EXP_GAIN_TARGET", "floors", 0, "int",
            hint='0: off. Otherwise, from the first World 2 floor until the Experience Gain upgrade reaches '
                 'this level, Craft + Buy buys only the pickaxe and Exp Gain (then Buy All again), and the '
                 'Exp Bomb never goes on auto-fire before that (overrides the floor tiers and excess rules)',
            min=0, max=100),
    # Owner 2026-12-09 21:15: "Set the buy all to 2 passes".
    Setting("BUY_ALL_PASSES", "floors", 0, "int",
            hint='0: no limit. Otherwise Craft + Buy runs Buy All this many passes per run on World 2 floors '
                 '(after the Exp Gain gate), then buys only the pickaxe and Exp Gain. The HUD gold is read '
                 'around each Buy All (metrics gold_spent_buy_all)',
            min=0, max=1000, retired=True),
    # Owner 2026-12-09: "Implement the sell surplus system" (features/econ.py).
    Setting("SELL_SURPLUS", "floors", False, "bool",
            hint='on: each Craft + Buy pass first sells (Sell page: lock all, unlock, Sell All) the World 2 '
                 'ores an earlier pass of this run already crafted; Sandcasium is kept until EXP_GAIN_TARGET '
                 'is reached and World 1 ores stay locked (contract bars). The prestige unlocks every row '
                 'before its Sell All. Off: the game\'s row locks are left alone', retired=True),
    # Owner 2026-12-09: contract floor jumps off; the Transmuter before prestige covers early contract bars.
    Setting("CONTRACT_FLOOR_FOLLOW", "floors", True, "bool",
            hint='on (default): the Contracts workflow taps the contract\'s floor button (the miner goes to '
                 'the floor whose bars the contract needs). Off: no floor jumps'),
    # Owner 2026-12-11: "Start with deep-farm" (docs/CONTRACTS.md, Build 2 and Respec 2).
    Setting("CONTRACT_PLAN", "floors", "prestige", "choice",
            hint='buy order of the Contracts workflow. prestige (default): Exp Gain, Prestige Point Gain and '
                 'Base Game Speed bought up, then the vein rows. deep: the deep-farm build (crafting, bombs, '
                 'cheap damage, veins, Pickaxe Damage Per Contract, Base Game Speed, Rainbow Floor Multi and '
                 'Golden Floor), Exp Gain and Prestige Point Gain only as gates. fight: damage first (no '
                 'prestige rows beyond the gates), then the deep order. A respec stays manual',
            choices=("prestige", "deep", "fight"), retired=True),
    Setting("PRESTIGE_TRANSMUTER", "floors", False, "bool",
            hint='on: the prestige puts the Transmuter on auto-fire right before prestiging and keeps it on '
                 'World 1 floors wherever the policy would pick Plenty / Transmuter or nothing (bars for the '
                 'early contracts); the Veinmorpher and other rules still take the slot where they apply', retired=True),
    # Owner 2026-12-09 21:50: no active "max depth" check for now.
    Setting("FLOOR_PANEL_READ", "floors", False, "bool",
            hint='on: the floor manager opens Floor Select every 1-2 min (until World 1 is cleared or the '
                 'progression climb floor is reached) to read the deepest floor. Off (default): the deepest '
                 'floor follows the exact floors seen passively (floor banners, floor taps)'),
    Setting("STAR_CHASE_FROM_FLOOR", "floors", 48, "int",
            hint='progression: follow the star floors once this floor is reached (48: the first World 2 range; '
                 'was 42, the end of World 1)',
            min=1, max=1000),
    # Owner 2026-12-06: star floors only up to the last zone with unlocked veins.
    Setting("STAR_MAX_FLOOR", "floors", 0, "int",
            hint='0: no limit. Otherwise star floors deeper than this are ignored when picking a star floor '
                 '(48: Deepsea, 54: Beach, 60: Valley (owner 2026-12-07))',
            min=0, max=1000),
    # Owner 2026-12-07: back to prestige runs, the Veinmorpher only from the Cloud zone on
    # (Cloud veins are short); shallower veins are plentiful.
    Setting("VEINMORPH_MIN_FLOOR", "floors", 0, "int",
            hint='0: no minimum. Otherwise the Veinmorpher Bomb goes on auto-fire below this floor only '
                 'while in excess (BOMB_EXCESS); 31: Cloud, 37: Atomic. A target farming its veins is not limited',
            min=0, max=1000),
    # Owner 2026-12-06: Exp charges in excess may fire while star hunting (Grainbow
    # hunting or not) from this floor; raise it as deeper floors become the norm.
    Setting("STAR_EXP_MIN_FLOOR", "floors", 25, "int",
            hint='parked on a star floor from this floor: the Exp Bomb goes on auto-fire while its stock is '
                 'at the excess count (BOMB_EXCESS, down to excess - range), also while Grainbow hunting '
                 '(instead of the Transmuter). 0 = never',
            min=0, max=1000),
    # Owner 2026-12-12 ~20:05: interim drone suit switching by the bomb in use.
    # LIVE: with SUIT_PROTOCOL_ACTUATE (Tuning) off this is the only suit
    # actuator; with it on the protocol's settle() acts and this path is skipped.
    Setting("SUIT_SWITCH", "floors", "off", "choice",
            hint='on: swap the drone suits to the pair of the bomb in auto-fire (Plenty: Chain Bomber + '
                 '+ Midas, Veinmorpher: Void + Elixir; other bombs leave them) and queue the floor '
                 'manager when the hold ends. The live actuator until the Tuning SUIT_PROTOCOL_ACTUATE '
                 'switch takes over; the two never act together',
            choices=("off", "on")),
    # Owner 2026-12-12: "we want to collect super stars and gold ... confirm
    # that Veinmorpher or BoP will be used".
    Setting("DEEP_RESOURCE_BOMBS", "floors", "transmuter+plenty", "choice",
            hint='deep runs (no prestige): the resource bombs after the Veinmorpher and their rank, '
                 'in excess first, else available. transmuter+plenty: as before (bars first); '
                 'plenty+transmuter: Plenty first (ore, gold); plenty: Plenty only, never the Transmuter',
            choices=("transmuter+plenty", "plenty+transmuter", "plenty")),
    # Owner 2026-12-12: "For now, disable exp bomb use below floor 60."
    Setting("EXP_MIN_FLOOR", "floors", 0, "int",
            hint='the Exp Bomb never goes on auto-fire below this floor, whatever rule picks it '
                 '(tiers, star floors, 3x Experience buff, Exp over Veinmorpher); the next choice '
                 'takes the slot. A guessed floor counts. The prestige forced bomb is exempt. 0 = no limit',
            min=0, max=1000),
    # Owner 2026-12-05 20:40: star chasing with one vein zone's star floors first.
    Setting("STAR_PREFER_ZONE", "floors", "auto", "choice",
            hint='star floors of this vein zone first (deepest inside it; virtual+cloud, valley+stone: the deepest inside either, so the deeper zone first), else the deepest; auto: the '
                 'zone a waiting target is short of, else the deepest; deepest: no zone, the '
                 'deepest star floor up to STAR_MAX_FLOOR; stone_lowest: the LOWEST Stone floor (1-8)',
            choices=("auto", "deepest", "stone", "stone_lowest", "magma", "virtual", "space", "cloud", "atomic",
                     "deepsea", "beach", "valley", "jungle", "volcano", "virtual+cloud", "valley+stone")),
    # Owner 2026-12-13: "Change star chasing to a new mode that chases a
    # particular star. In this case scorpio." features/zodiac.py reads the sign.
    Setting("STAR_SIGN", "floors", "any", "choice",
            hint='star chasing goes to the star floor with this zodiac sign (the deepest one with it, '
                 'up to STAR_MAX_FLOOR), before the zone rule above; when no star floor shows it, '
                 'STAR_PREFER_ZONE picks as before. any: no sign preference. A sign whose glyph is not '
                 'labelled yet (images/floors/signs) is never found; unread glyphs are kept in '
                 'temp/zodiac_unknown',
            choices=("any", "aries", "taurus", "gemini", "cancer", "leo", "virgo", "libra", "scorpio",
                     "sagittarius", "capricorn", "aquarius", "pisces")),
    # Owner 2026-12-06: Chain Bomber suit (fuel effect +100% Golden Floor Multiplier)
    # for golden rainbow clears only, features/drone_suits.py.
    Setting("GRAINBOW_CHAIN_SUIT", "floors", "off", "choice",
            hint='Retired in phase 4c: the golden-clear row and the normal suits are the Strategy card\'s '
                 'Chain / Drones fields. Kept in the file until phase 6 (the migration seeds the rows).',
            choices=("off", "frogger", "midas", "bombbear", "veinseeker"), retired=True),
    Setting("GRAINBOW_CHAIN_SUIT_RESTORE", "floors", "on", "choice",
            hint='Retired in phase 4c: the Strategy card\'s "Put the suit back" field. Kept in the file '
                 'until phase 6 (the migration seeds the row).',
            choices=("on", "off"), retired=True),
    # Owner 2026-12-05: background mine holds on the deep (Megabomb) floors,
    # features/mine_holds.py.
    Setting("MINE_HOLDS", "floors", "off", "choice",
            hint='on: hold the mine field in the background on floors past the Grainbow range and from the '
                 'destruct floor, whenever nothing else needs the game; a resource bomb replaces Mega / '
                 'Infinity there while its stock lasts',
            choices=("off", "on")),
    # Owner 2026-12-10: holds on the slow floors from 55 up to the floor-60 hold.
    # Owner 2026-12-11: "make it activate from floor 55 down".
    Setting("CHAIN_RUN_FLOOR", "floors", 0, "int",
            hint='Retired in phase 4c: the Strategy card\'s "Chain from floor" field. Kept in the file '
                 'until phase 6 (the migration seeds the row, with the old paused default).',
            min=0, max=1000, retired=True),
    Setting("DEEP_HOLD_FLOOR", "floors", 0, "int",
            hint='runs without prestige: hold this floor (farming its bars) instead of delving / climbing; star '
                 'parks and the Veinmorpher star follow still leave it and come back; the Veinmorpher never '
                 'fires on it. 0 (default): off (owner 2026-12-11: 65 for the triple contract upgrade)',
            min=0, max=1000),
    # Owner 2026-12-12: "Below that level [where a bomb no longer one-shots the
    # ores] drones are to be paused unless grainbow activity is on. Note that
    # drones do interfere with auto bomb."
    Setting("DRONE_PAUSE_BELOW_FLOOR", "floors", 0, "int",
            hint='Retired in phase 4c: the Strategy card\'s "Pause all drones below" field. Kept in the file '
                 'until phase 6 (the migration seeds the row). 0: off.',
            min=0, max=1000, retired=True),
    Setting("MINE_HOLDS_MIN_FLOOR", "floors", 0, "int",
            hint='0: mine holds past the Grainbow range and from the destruct floor (as before). Otherwise '
                 'from this floor on (55: the "Ultra crit+ only" floors); the Grainbow range then only '
                 'blocks while Grainbow hunts',
            min=0, max=1000),
    Setting("MINE_HOLDS_MS", "floors", 500, "int",
            hint='length of one hold; another feature waits at most this long for the screen',
            unit="ms", min=100, max=2000),
    Setting("MINE_HOLDS_BOMB_MIN", "floors", 300, "int",
            hint='mine holds: the resource bomb fires on the deep floors from this many charges '
                 '(down to half once firing), Mega / Infinity below',
            min=0, max=100000),
    # Owner 2026-12-11: slow-fire the Transmuter (bomb panel fire mode "slow") while
    # Bomb of Plenty runs on auto-fire, features/transmute_hold.py. An experiment:
    # three variants, measured with the resource panel log.
    Setting("TRANSMUTE_HOLD", "floors", "off", "choice",
            hint='master switch (off: no hold anywhere). With TRANSMUTE_HOLD_BANDS set, any other value only '
                 'means "on" and the bands pick the mode per floor; with no bands this mode applies from '
                 'TRANSMUTE_HOLD_MIN_FLOOR. Where the bomb policy picks either resource bomb (both stocked, '
                 'not Grainbow hunting): long / pulse / alternate = Bomb of Plenty on auto-fire and the '
                 'Transmuter fired in the panel\'s slow mode (long = hold Fire until anything else needs the '
                 'screen; pulse = tap Fire every TRANSMUTE_HOLD_TAP_EVERY_MS; alternate = tap Fire, then hold '
                 'the mine field TRANSMUTE_HOLD_MINE_MS, once per TRANSMUTE_HOLD_CYCLE_MS); inverted = the '
                 'Transmuter on auto-fire and TRANSMUTE_HOLD_HAND_BOMB pressed in slow mode every '
                 'TRANSMUTE_HOLD_HAND_EVERY_MS '
                 '(low floors; drones and Chain stay paused there). Leave MINE_HOLDS off with it',
            choices=("off", "long", "pulse", "alternate", "inverted")),
    # Coordinator 2026-12-12 (docs/INVERTED_HOLD.md section 4): the floor picks the mode.
    Setting("TRANSMUTE_HOLD_BANDS", "floors", "", "text",
            hint='per-floor hold modes as from:mode,... e.g. 60:long,1:inverted: on a read floor the band '
                 'with the highest from-floor at or below it wins; below every band: off. Modes: long, pulse, '
                 'alternate, inverted; from-floors 1-999, each once. Empty (default): TRANSMUTE_HOLD from '
                 'TRANSMUTE_HOLD_MIN_FLOOR. TRANSMUTE_HOLD off still turns every band off'),
    Setting("TRANSMUTE_HOLD_HAND_BOMB", "floors", "plenty", "choice",
            hint='inverted: the bomb pressed by hand while the Transmuter auto-fires. plenty: Plenty wherever '
                 'a resource bomb is picked (a Veinmorpher pick stays on auto-fire); veinmorph: the Veinmorpher '
                 'for resource and Veinmorpher picks; auto: the Veinmorpher where its row picks it, else Plenty',
            choices=("auto", "plenty", "veinmorph")),
    # Coordinator 2026-12-12 (docs/INVERTED_HOLD.md 10): pressing on the
    # Transmuter mark gave every set its mark; fixed gaps under ~1 s did not.
    Setting("TRANSMUTE_HOLD_HAND_TIMING", "floors", "mark", "choice",
            hint='inverted: when the hand bomb is pressed. mark (default): as soon as the press frame shows the '
                 'rock set Transmuter-marked (features/transmute_marks.py), or once TRANSMUTE_HOLD_HAND_EVERY_MS '
                 'has passed since the last press without a mark (fallback); interval: one press every '
                 'TRANSMUTE_HOLD_HAND_EVERY_MS, marked or not; phase: timed from the auto-fire timer bar so the '
                 'hand bomb lands TRANSMUTE_HOLD_PHASE_OFFSET_MS after the Transmuter, on every auto tick whose '
                 'rock set is back (features/hold_phase.py; an unreadable bar falls back to '
                 'TRANSMUTE_HOLD_HAND_EVERY_MS)',
            choices=("mark", "interval", "phase")),
    Setting("TRANSMUTE_HOLD_HAND_EVERY_MS", "floors", 1200, "int",
            hint='inverted: with TRANSMUTE_HOLD_HAND_TIMING mark, the fallback timeout (press without a mark '
                 'once this long has passed since the last press); with interval, the fixed gap between two '
                 'presses, measured from the start of the step',
            unit="ms", min=300, max=60000),
    Setting("TRANSMUTE_HOLD_HAND_PRESS_MS", "floors", 100, "int",
            hint='inverted: length of one hand press on Fire; 0 or anything shorter than the minimum '
                 'effective press (core/tapper.MIN_EFFECTIVE_PRESS_MS) sends that minimum',
            unit="ms", min=0, max=3000),
    # Owner 2026-12-12 (docs/INVERTED_HOLD.md 12): the hand press phase-locked to
    # the auto-fire timer bar. Measured window on floor 2: the hand bomb must land
    # after the Transmuter and within ~0.13 s of it for one clear per auto tick.
    Setting("TRANSMUTE_HOLD_PHASE_OFFSET_MS", "floors", 60, "int",
            hint='inverted, timing phase: when the hand bomb should land after the auto-fire Transmuter '
                 '(floor 2: 0-130 ms gives one clear per auto tick; later loses rate, earlier clears unmarked '
                 'sets)',
            unit="ms", min=0, max=1500),
    Setting("TRANSMUTE_HOLD_PHASE_LATENCY_MS", "floors", 235, "int",
            hint='inverted, timing phase: the time from the tap call to the hand bomb '
                 'landing, on the clock that stamps frames at their arrival (so the screenshot age is '
                 'included). Measured from the swipe call: live trials 226 / 239 ms, v3 257; a harness or anything '
                 'between the press call and the swipe adds to it. Fixed: a seen clear (fresh then cleared frames, Stone) '
                 'is logged against it (OBELISK_PHASE_TRACE) but does not change it',
            unit="ms", min=0, max=2000),
    # Owner 2026-12-13: the auto-fire period is fixed, not fitted live; the period
    # the frames imply is only logged (OBELISK_PHASE_TRACE, the 5-minute summary).
    Setting("TRANSMUTE_HOLD_PHASE_PERIOD_MS", "floors", 600, "int",
            hint='inverted, timing phase: the auto-fire period the presses are planned on (measured live '
                 '600 ms; the early clips 582). Fixed: the period the timer bar frames imply is logged, not '
                 'used. Change it when the game speed changes',
            unit="ms", min=200, max=4000),
    # Owner 2026-12-12 ("add hardening"): features/overlay_guard.py.
    Setting("OVERLAY_GUARD", "floors", "on", "choice",
            hint='on: when the game has looked "not running" for a minute, clear what covers it: an Android '
                 'sheet (e.g. a Google Play dialog) with the Back key only, a game menu left open with its '
                 'close button; anything else is left alone and reported after 5 min',
            choices=("on", "off")),
    # Owner 2026-12-11 trial: "force on hold floor only".
    Setting("TRANSMUTE_HOLD_FORCE", "floors", "off", "choice",
            hint='hold_floor: while TRANSMUTE_HOLD is on, Plenty + the hold replace any auto-fire pick '
                 '(Exp, Veinmorpher, Mega ...) on DEEP_HOLD_FLOOR in runs without prestige (not while parked '
                 'on a star floor or farming a target); off: only where a resource bomb is picked',
            choices=("off", "hold_floor")),
    Setting("TRANSMUTE_HOLD_MIN_FLOOR", "floors", 0, "int",
            hint='deprecated (use TRANSMUTE_HOLD_BANDS): with no bands, TRANSMUTE_HOLD applies only from this '
                 'floor on; 0 = any known floor. Ignored while TRANSMUTE_HOLD_BANDS is set',
            min=0, max=1000),
    Setting("TRANSMUTE_HOLD_MAX_S", "floors", 20.0, "float",
            hint='long: lift and re-check the screen after this long even when nothing else wants it',
            unit="s", min=1.0, max=600.0),
    Setting("TRANSMUTE_HOLD_TAP_EVERY_MS", "floors", 1250, "int",
            hint='pulse: one Fire tap (one charge) this often; 1250 = the slow fire and auto-fire rate',
            unit="ms", min=200, max=60000),
    Setting("TRANSMUTE_HOLD_CYCLE_MS", "floors", 1250, "int",
            hint='alternate: total time of one Fire tap + mine-field hold cycle',
            unit="ms", min=300, max=60000),
    Setting("TRANSMUTE_HOLD_MINE_MS", "floors", 700, "int",
            hint='alternate: length of the mine-field hold after each Fire tap',
            unit="ms", min=100, max=5000),
    # Owner 2026-12-05: rolling star/rainbow tracker, first as a shadow dry run
    # compared against the Stars worker's bursts (docs/DEVELOPMENT_NOTES.md).
    Setting("STAR_STREAM_MODE", "star_stream", "off", "choice",
            hint='off (default): the Stars worker checks in bursts of three frames every 2 s; '
                 'shadow: the stream also runs and logs what it would tap (no taps, screenshots in temp/shadow); '
                 'on: the stream replaces the bursts and taps. Rollback: off',
            choices=("off", "shadow", "on")),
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
    # Owner 2026-12-11 (decision j): a suit change is a menu visit and fuel
    # burns only while a suit is equipped, so a bomb that alternates every
    # tick must not swap suits every tick. 0: no limit.
    Setting("SUIT_SWAP_MIN_INTERVAL_S", "tuning", 120.0, "float",
            hint='Retired in phase 4d: the suit protocol actuator owns its interval (120 s between '
                 'attempts, 30 min back-off); a new pair must hold 75 s. Kept in the file until '
                 'phase 6.',
            unit="s", min=0.0, max=3600.0, retired=True),
    # Phase 4d (docs/DRONE_SUIT_PROTOCOL.md): the whole-grid read makes the
    # actuator safe, but shadow before control (ARCHITECTURE_IMPLEMENTATION_PLAN
    # section 1) keeps the live bot's interim pair switcher authoritative until
    # the coordinator has watched this one journal the same pairs.
    Setting("SUIT_PROTOCOL_ACTUATE", "tuning", False, "bool",
            hint='off (default): the suit protocol decides and is journaled (suit_table / suit_urgent / '
                 'suit_because / suit_status) but the Drones menu is never opened, golden clear '
                 'included; on: the actuator wears the protocol pair (75 s hold, 120 s between '
                 'attempts, 30 min back-off). Rollback: off'),
)


# Applied by the dashboard without a restart (owner 2026-12-10). A key belongs here only
# when every use reads it from the settings module at call time (`getattr(s, KEY)` inside a
# function), never at import time or once when a worker starts. Checked for each key below on
# 2026-12-10. Not live: STAR_STREAM_MODE (features/star_catcher.start picks the worker once).
# A setting that is not listed stays restart_required, which is always safe.
LIVE_KEYS = frozenset({
    "BOMB_EXCESS", "BOMB_EXCESS_RANGE", "BOMB_EXCESS_CLEAR", "BOMB_FARM_PULSE",
    "BOMB_DESTRUCT_FLOOR", "BOMB_DESTRUCT_MIN", "BOMB_GRAINBOW_MAX_FLOOR",
    "BOMB_GRAINBOW_PAUSE_MODE", "BOMB_GRAINBOW_FROZEN_PX",
    "FLOOR_PRIORITY", "PRESTIGE_TARGET_LEVEL", "PRESTIGE_MAX_LEVEL", "PETS_PRESTIGE_LEVEL", "CRAFT_BUY_UPGRADES",
    "HAPPYBOT_PRESTIGE_LEVEL", "HAPPYBOT_EXP_FLOOR", "HAPPYBOT_EXP_EXCESS_FLOOR", "AUTO_RESUME_PAUSE_MIN",
    "EXP_GAIN_TARGET", "BUY_ALL_PASSES", "SELL_SURPLUS", "CONTRACT_FLOOR_FOLLOW", "CONTRACT_PLAN",
    "PRESTIGE_TRANSMUTER", "FLOOR_PANEL_READ", "STAR_CHASE_FROM_FLOOR", "STAR_MAX_FLOOR",
    "VEINMORPH_MIN_FLOOR", "STAR_EXP_MIN_FLOOR", "EXP_MIN_FLOOR", "DEEP_RESOURCE_BOMBS", "SUIT_SWITCH", "STAR_PREFER_ZONE", "STAR_SIGN", "GRAINBOW_CHAIN_SUIT",
    "GRAINBOW_CHAIN_SUIT_RESTORE", "CHAIN_RUN_FLOOR", "DRONE_PAUSE_BELOW_FLOOR", "MINE_HOLDS", "MINE_HOLDS_MIN_FLOOR", "MINE_HOLDS_MS",
    "MINE_HOLDS_BOMB_MIN", "DEEP_HOLD_FLOOR", "BUFF_ZONE_MODE", "PRESTIGE_HOLD_MAX_MIN", "PRESTIGE_HOLD_XP_FRACTION",
    "EXP_BUFF_AUTOFIRE", "OVERLAY_GUARD", "TRANSMUTE_HOLD", "TRANSMUTE_HOLD_FORCE", "TRANSMUTE_HOLD_MIN_FLOOR", "TRANSMUTE_HOLD_MAX_S",
    "TRANSMUTE_HOLD_TAP_EVERY_MS", "TRANSMUTE_HOLD_CYCLE_MS", "TRANSMUTE_HOLD_MINE_MS",
    "TRANSMUTE_HOLD_BANDS", "TRANSMUTE_HOLD_HAND_BOMB", "TRANSMUTE_HOLD_HAND_EVERY_MS",
    "TRANSMUTE_HOLD_HAND_PRESS_MS", "TRANSMUTE_HOLD_HAND_TIMING",
    "TRANSMUTE_HOLD_PHASE_OFFSET_MS", "TRANSMUTE_HOLD_PHASE_LATENCY_MS", "TRANSMUTE_HOLD_PHASE_PERIOD_MS",
    "RESOURCE_PANEL_LOG", "RESOURCE_PANEL_INTERVAL_S", "SUIT_SWAP_MIN_INTERVAL_S",
    "SUIT_PROTOCOL_ACTUATE",
})

# The targets, modes and priorities changed most often: (key, label), in the order of the
# Home card "Run settings". Each must be in LIVE_KEYS: the card applies a change at once.
QUICK = (
    ("STAR_PREFER_ZONE", "Star zone"),
    ("STAR_SIGN", "Star sign"),          # owner 2026-12-13: which zodiac star is chased
    ("EXP_GAIN_TARGET", "Exp Gain target"),
    ("STAR_MAX_FLOOR", "Deepest star floor"),
    ("BOMB_EXCESS", "Bomb excess count"),
    ("MINE_HOLDS", "Mine holds"),
    ("TRANSMUTE_HOLD", "Transmute hold"),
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
    for key, label in QUICK:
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
                             "restart_required": any(f["restart_required"] for f in fields),
                             "fields": fields}
    return out
