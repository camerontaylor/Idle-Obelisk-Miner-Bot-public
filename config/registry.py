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
from dataclasses import dataclass

KINDS = ("int", "float", "bool", "choice")


@dataclass(frozen=True)
class Setting:
    key: str                      # name in config.settings and in user_settings.json
    section: str                  # user_settings.json section (and dashboard card)
    default: object
    kind: str                     # int | float | bool | choice
    min: float | None = None      # inclusive lower bound (int/float)
    max: float | None = None      # inclusive upper bound (int/float)
    choices: tuple = ()           # allowed strings (choice)
    hint: str = ""                # dashboard tooltip / help text
    unit: str = ""                # dashboard unit suffix
    restart_required: bool = True  # general settings need a process restart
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
              'excess minus the range. Settings require a bot restart.')

_ARBITER_NOTE = ('<b>Arbiter</b> (experiment, features/arbiter.py): "on" lets the auto-fire slot follow the '
                 'arbiter\'s decision; the legacy rules still run beside it and are journaled when they would '
                 'differ (<code>temp/decisions.jsonl</code>). Rollback: "off". Settings require a bot restart.')

_STAR_STREAM_NOTE = ('<b>Star stream</b> (experiment, features/star_stream.py): a rolling star and rainbow '
                     'tracker on one frame every ~0.43 s, compared over the last three frames. "shadow" runs it '
                     'beside the Stars worker without tapping and journals both to <code>temp/shadow/</code> '
                     '(compare with tools/shadow_compare.py); "on" replaces the Stars worker\'s 2 s bursts. '
                     'Rollback: "off". Settings require a bot restart.')

_FLOORS_NOTE = ('<b>Floor priority</b> (owner 2026-12-05): who decides the floor. '
                '<code>contracts</code>: park on a star floor only while the Auto-catch buff runs, otherwise '
                'Contracts: Deep Delve (when switched on) jumps to the contract floor; '
                '<code>stars</code>: always follow the star floors; '
                '<code>leveling</code>: no star floors, no contract jumps, floor Auto climbs; '
                '<code>progression</code> (after a prestige): climb to the climb floor (star parking only with the '
                'buff), then follow the star floors. <b>Mine holds</b>: background holds on the deep floors '
                '(features/mine_holds.py). Settings require a bot restart.')

SECTIONS = (
    Section("floors", "Floor priority", _FLOORS_NOTE),
    Section("bombs", "Bomb Stock", _BOMB_NOTE),
    Section("arbiter", "Arbiter", _ARBITER_NOTE),
    Section("star_stream", "Star stream", _STAR_STREAM_NOTE),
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
    # Cutover step 2 of the arbiter plan (2026-12-05, experiment branch): off = legacy
    # decides the auto-fire slot and the arbiter is the shadow; on = the arbiter decides
    # and legacy is the reverse shadow. Chain, drone mode and the floor stay legacy.
    Setting("ARBITER_AUTOFIRE", "arbiter", "off", "choice",
            hint='off (default): the legacy rules pick the auto-fire bomb, the arbiter only shadows them; '
                 'on: the arbiter picks it (same screen reads and taps), legacy is journaled when it would '
                 'differ. Rollback: off',
            choices=("off", "on")),
    # Owner 2026-12-05: the floor priority was a code change per run goal
    # (star_floor mode in config_workflows.py); now one setting.
    Setting("FLOOR_PRIORITY", "floors", "contracts", "choice",
            hint='contracts: star floor only with the Auto-catch buff, else contract jumps (Deep Delve); '
                 'stars: always follow star floors; leveling: floor Auto climbs (no star floors, no contract jumps); '
                 'progression: climb to the climb floor, then follow star floors; '
                 'veinmorph: stars while the Veinmorpher Bomb is in excess (BOMB_EXCESS), else contracts '
                 '(delving floors with Deep Delve)',
            choices=("contracts", "stars", "leveling", "progression", "veinmorph")),
    # Owner 2026-12-08: prestige at a level picked offline (tools/prestige_target.py: the hold
    # floor's XP rate with/without Exp, Exp supply, arrival time), so interruptions do not move it.
    Setting("PRESTIGE_TARGET_LEVEL", "floors", 0, "int",
            hint='0: prestige by the XP-bar rule (auto_prestige rule "xp"). Otherwise prestige once this '
                 'level is reached (30 min without a level-up still prestiges). Pick it with '
                 'tools/prestige_target.py',
            min=0, max=999),
    # Owner 2026-12-09 21:40: a buffer above the target, ended by the Exp Bomb running out.
    Setting("PRESTIGE_MAX_LEVEL", "floors", 0, "int",
            hint='0: off. Above PRESTIGE_TARGET_LEVEL: from the target up to this level the prestige waits '
                 'while the Exp Bomb has charges (prestige once it is out, under 60), and prestiges at this '
                 'level regardless, keeping a large stockpile for the next runs',
            min=0, max=999),
    Setting("CRAFT_BUY_UPGRADES", "floors", True, "bool",
            hint='on (default): "Craft All + Buy All" also opens the Upgrades page and buys (Buy All, or the '
                 'pickaxe while a target farms World 2). Off: it only crafts (owner 2026-12-08: off for a '
                 'challenge run)'),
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
            min=0, max=1000),
    # Owner 2026-12-09: "Implement the sell surplus system" (features/econ.py).
    Setting("SELL_SURPLUS", "floors", False, "bool",
            hint='on: each Craft + Buy pass first sells (Sell page: lock all, unlock, Sell All) the World 2 '
                 'ores an earlier pass of this run already crafted; Sandcasium is kept until EXP_GAIN_TARGET '
                 'is reached and World 1 ores stay locked (contract bars). The prestige unlocks every row '
                 'before its Sell All. Off: the game\'s row locks are left alone'),
    # Owner 2026-12-09: contract floor jumps off; the Transmuter before prestige covers early contract bars.
    Setting("CONTRACT_FLOOR_FOLLOW", "floors", True, "bool",
            hint='on (default): the Contracts workflow taps the contract\'s floor button (the miner goes to '
                 'the floor whose bars the contract needs). Off: no floor jumps'),
    Setting("PRESTIGE_TRANSMUTER", "floors", False, "bool",
            hint='on: the prestige puts the Transmuter on auto-fire right before prestiging and keeps it on '
                 'World 1 floors wherever the policy would pick Plenty / Transmuter or nothing (bars for the '
                 'early contracts); the Veinmorpher and other rules still take the slot where they apply'),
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
    # Owner 2026-12-05 20:40: star chasing with one vein zone's star floors first.
    Setting("STAR_PREFER_ZONE", "floors", "auto", "choice",
            hint='star floors of this vein zone first (deepest inside it; virtual+cloud: inside either), else the deepest; auto: the '
                 'workflow default (Virtual 19-24) or the zone a waiting gild is short of',
            choices=("auto", "virtual", "space", "cloud", "atomic", "deepsea", "beach", "valley",
                     "virtual+cloud")),
    # Owner 2026-12-06: Chain Bomber suit (fuel effect +100% Golden Floor Multiplier)
    # for golden rainbow clears only, features/drone_suits.py.
    Setting("GRAINBOW_CHAIN_SUIT", "floors", "off", "choice",
            hint='Grainbow run on a golden (paused) rainbow floor: equip the Chain Bomber suit before Plenty '
                 'fires, in place of this suit, and put it back after the clear (fuel burns only while '
                 'equipped). off: no suit swap',
            choices=("off", "frogger", "midas", "bombbear", "veinseeker")),
    Setting("GRAINBOW_CHAIN_SUIT_RESTORE", "floors", "on", "choice",
            hint='on: put the replaced suit back after each golden clear; off: unequip only the Chain Bomber '
                 'and leave the slot free, so the next golden clear equips it at once',
            choices=("on", "off")),
    # Owner 2026-12-05: background mine holds on the deep (Megabomb) floors,
    # features/mine_holds.py.
    Setting("MINE_HOLDS", "floors", "off", "choice",
            hint='on: hold the mine field in the background on floors past the Grainbow range and from the '
                 'destruct floor, whenever nothing else needs the game; a resource bomb replaces Mega / '
                 'Infinity there while its stock lasts',
            choices=("off", "on")),
    # Owner 2026-12-10: holds on the slow floors from 55 up to the floor-60 hold.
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
    # Owner 2026-12-05: rolling star/rainbow tracker, first as a shadow dry run
    # compared against the Stars worker's bursts (docs/DEVELOPMENT_NOTES.md).
    Setting("STAR_STREAM_MODE", "star_stream", "off", "choice",
            hint='off (default): the Stars worker checks in bursts of three frames every 2 s; '
                 'shadow: the stream also runs and logs what it would tap (no taps, screenshots in temp/shadow); '
                 'on: the stream replaces the bursts and taps. Rollback: off',
            choices=("off", "shadow", "on")),
)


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


def schema():
    """JSON-serialisable description for /api/config/schema and the dashboard form."""
    out = {}
    for section in SECTIONS:
        fields = []
        for s in for_section(section.name):
            field = {"key": s.key, "kind": s.kind, "default": s.default, "hint": s.hint,
                     "unit": s.unit, "restart_required": s.restart_required}
            if s.kind in ("int", "float"):
                field["min"], field["max"] = s.min, s.max
            if s.kind == "choice":
                field["choices"] = list(s.choices)
            fields.append(field)
        out[section.name] = {"label": section.label, "note": section.note,
                             "restart_required": any(f["restart_required"] for f in fields),
                             "fields": fields}
    return out
