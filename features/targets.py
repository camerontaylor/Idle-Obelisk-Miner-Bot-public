# features/targets.py - build targets: farm the costs of one upgrade and buy it
"""Works on one build target at a time. Which one, and in what order, is
features/target_queue.py (the list config/build_targets.json); what an
upgrade costs is game/upgrade_catalog.py. docs/BUILD_TARGETS.md describes
the list; this module gets one resolved target (`cfg`, see
target_queue.resolve) and does the work in game.

Phases (logged as [TARGET]):
  waiting    bomb charges below `min_charges`, or the start floor not
             reached: the normal prestige cycle runs on.
  armed      holds prestige (bars reset on prestige, so they are gathered and
             spent in one run; the owner accepts any duration)
             (`state.target_hold`). Floor Auto keeps climbing, with Buy All,
             until the farm floor is reached.
  farming    the miner stays on the best floor for the last missing resource
             (features/ore_map.py; `state.target_floor` suspends the floor
             Auto guard, star following and contract floor taps) with the
             Transmuter (else Plenty) on auto-fire, and Craft + Buy buys only
             the pickaxe instead of Buy All (condition `target_farming`).
  collected  nothing left to farm: only gems are short, or buying is off
             (`buy` false). Every hold is released, so the next target farms;
             this one only looks every `check_every_s`.

Every `check_every_s` progress is checked. Owner 2026-12-19: from the shared
data first (features/game_data.py): the cost amounts read off the row on its
last visit (NEEDS_KEY) against the Currencies panel balances (bars, veins;
a tab older than check_every_s is re-read, a fresh read by the sale is
shared). While the data shows a cost short the page stays closed. It is
opened to buy (every known cost met), when the data cannot tell (amounts
never read, a stale tab) and at least every PAGE_RECHECK_S. On the page its
crop is saved to temp/targets/, each cost is classified by its text colour
(grey = not enough yet, white = met) and its amount read, and a lit Buy is
tapped.

Progress is a level per upgrade id in temp/targets.json. A permanent upgrade
counts its purchases there, and the stats export raises the level when it
shows more (bought by hand). A run upgrade (page `upgrades`) reads its level
off the page, and a prestige clears it.

Buy only (`farm` false, owner 2026-12-13 for the platinized statues): none of
the phases above. Something else gathers the costs (the star preference,
say); the row is only looked at every `check_every_s` and bought when lit.

`on_done` ({section: {key: value}} of live settings) is applied once per
wanted level, through the dashboard's settings patch, so the next phase of a
plan starts without anyone watching for it.
"""
import copy
import json
import math
import threading
import time
from contextlib import contextmanager
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import cv2
import numpy as np

import config.app_state as state
import config.settings as s
from config import screens
from config.json_store import atomic_write_json
from core import scrollbar
from core.digit_reader import read_gold
from core.poll import poll_frames
from core.scroll import scroll
from features import floors, ore_map, ui_nav
from features import floor_slot
from features import floor_panel
from game import upgrade_catalog as catalog

# None: under settings.TEMP_DIR (temp/targets.json, temp/targets/ live; a
# scratch directory during a replay). Tests set explicit paths.
_PROGRESS = None
_CROPS = None


def _progress_path():
    return _PROGRESS if _PROGRESS is not None else Path(s.TEMP_DIR) / "targets.json"


def _crops_dir():
    return _CROPS if _CROPS is not None else Path(s.TEMP_DIR) / "targets"

_CROPS_KEEP = 30
MISSING_ROW_BACKOFF_S = 1800

CLOSE_TPL = screens.CLOSE_TPL
CLOSE_ROI = screens.CLOSE_ROI
MENU_TPL = "workflows/menu/main_menu_tpl.png"
MENU_ROI = (350, 1470, 550, 1560)
TILES = {"workshop": "workflows/menu/permanent/workshop_tpl.png",
         "construct_research": "workflows/menu/permanent/construct_tpl.png",
         "construct_statues": "workflows/menu/permanent/construct_tpl.png",
         "construct_platinize": "workflows/menu/permanent/construct_tpl.png",
         "construct_monuments": "workflows/menu/permanent/construct_tpl.png",
         "upgrades": "workflows/menu/this_prestige/upgrades_tpl.png",
         "stargazing_upgrades": "workflows/menu/permanent/stargazing_tpl.png",
         "stargazing_stars": "workflows/menu/permanent/stargazing_tpl.png"}   # features/star_levels.py
TABS = {"construct_research": (233, 1405), "construct_statues": (450, 1405),
        "construct_platinize": (450, 1405), "construct_monuments": (666, 1405),
        # Stargazing opens on the tab used last (2026-12-21: Upgrades); the tab
        # bar is Stars / Upgrades / Super Stars / ?????.
        "stargazing_upgrades": (366, 1400), "stargazing_stars": (200, 1400)}
TILE_ROI = (10, 100, 890, 770)
TILE_ROIS = {"upgrades": (10, 769, 890, 1400)}
# The Upgrades page is ready when its Buy All button is shown (the same check
# the read_upgrade_rows scan relies on after the workflow opened the page).
UPGRADES_READY_TPL = "workflows/menu/this_prestige/upgrades/buy_all_tpl.png"
UPGRADES_READY_ROI = (600, 1395, 880, 1470)
ROW_ROI = (40, 150, 860, 1460)
# Offsets from the label template's centre (measured 2026-12-03 frames:
# Workshop "Transmuter Bomb Multi" label y 371, Buy 413, costs' "have/"
# line 400-432; Construct Research "Unlock Deepsea Zone Veins" label y 469,
# Buy 550, three cost lines at 522 / 573 / 623).
LAYOUTS = {
    "workshop": {"buy": (770, 42), "level": (725, -54, 820, -24),
                 "costs": [(200, 29, 335, 61), (385, 29, 520, 61), (568, 29, 692, 61)],
                 "crop": (50, -25, 850, 100), "blur_match": True},
    "construct_research": {"buy": (770, 81), "level": None,
                           "costs": [(365, 37, 520, 69), (365, 88, 520, 120), (365, 138, 520, 170)],
                           "crop": (50, -30, 850, 195)},
    # Statues: anchored on the gem icon of the cost box (1339), which looks
    # the same whether Gild Statue (708,1265) is lit or not; costs veins
    # 1187, bar 1263, gems 1339. Only a button that went dark counts as a
    # purchase (gone_ok False): anything covering the page is a dialog.
    "construct_statues": {"buy": (708, -74), "level": None, "gone_ok": False,
                          "costs": [(328, -167, 462, -137), (328, -89, 472, -59), (328, -14, 462, 16)],
                          "crop": (80, -185, 820, 25)},
    # Statues tab once every gild is done (2026-12-11 19:45, Obelisk 35,
    # tests/data/targets/statues_platinize_1_unmet.png): "Platinize Statue"
    # (708,665); six cost boxes in two columns, anchored on the gem icon
    # (365,739) like the gild. Order here: veins, the four bars (left/right,
    # top row first), gems - veins first so the `veins` farm rule (cost 0)
    # applies. "Build Statue" (World 3) is the same panel further down the list.
    "construct_platinize": {"buy": (708, -74), "level": None, "gone_ok": False,
                            "costs": [(130, -14, 300, 16), (130, -167, 300, -137), (393, -167, 560, -137),
                                      (130, -89, 300, -59), (393, -89, 560, -59), (393, -14, 500, 16)],
                            "crop": (80, -185, 820, 65)},
    # Monuments tab (2026-12-19, tests/data/targets/monuments_world3_unmet.png):
    # the World 3 Monument panel, anchored on its "Build Cost:" label (635,807);
    # four cost lines (Valley, Jungle, Volcano veins, gems) at 856/898/940/981
    # and Build at (650,1081). The page keeps its scroll, so check_page scrolls
    # until the Build button is on screen (MONUMENT_*).
    "construct_monuments": {"buy": (650, 274), "level": None, "gone_ok": False,
                            "costs": [(560, 33, 760, 65), (560, 75, 760, 107), (560, 117, 760, 149),
                                      (560, 158, 760, 190)],
                            "crop": (460, -30, 850, 310)},
    # Stargazing -> Upgrades (owner 2026-12-21, tests/data/targets/
    # stargazing_upgrades_super_star_10x_unmet.png): anchored on the yellow
    # title ("Super Star 10x Chance" at y 736); "Lvl 9/20" box above the right
    # end, and the red cost box (683,864) is the button itself, with the cost
    # on two lines ("740e3/" over "1.00e6", read by _two_line_need). The row
    # stays after a purchase, so only a level change counts (gone_ok False).
    "stargazing_upgrades": {"buy": (683, 128), "level": (612, -72, 756, -42), "gone_ok": False,
                            "costs": [(625, 121, 745, 186)],
                            "crop": (110, -100, 790, 200)},
}
COST_WIDEN_PX = 100         # read_needs tries the cost boxes up to this much wider
MONUMENT_BUY_MAX_Y = 1330   # the tab bar starts at ~1365
MONUMENT_SCROLL_AREA = (100, 300, 800, 1300)
MONUMENT_SCROLL_TRIES = 3
# Workshop: one long list that keeps its scroll, also after an agent job or the
# owner scrolled it (2026-12-27: left ~7000 px down in the blank tail, so every
# row read as missing). Drags run right of the Buy buttons (x 687-835).
WORKSHOP_TRACK = (165, 1395)        # the scrollbar's track; the thumb starts at 165 at the top
WORKSHOP_AT_TOP = 175
WORKSHOP_SCROLL_AREA = (850, 250, 900, 1350)
WORKSHOP_TOP_DRAGS = 12             # one drag moves the thumb ~146 px, the whole track is ~8
WORKSHOP_SCAN_DRAGS = 6             # then down the rows, 650 px each
WORKSHOP_ROW_Y = (220, 1378)        # label y with the level box and the Buy button both in view
# Statues tab: also one long list that keeps its scroll, the World 1 grid first,
# the World 3 panel ~1700 px down (2026-12-28; the thumb moves 1 px per ~3.5 px).
STATUES_TRACK = (104, 1360)
STATUES_AT_TOP = 115
STATUES_ROW_Y = (280, 1340)         # gem icon y with the cost boxes above it and Buy in view
LIST_VIEWS = {"workshop": (WORKSHOP_TRACK, WORKSHOP_AT_TOP, WORKSHOP_ROW_Y),
              "construct_platinize": (STATUES_TRACK, STATUES_AT_TOP, STATUES_ROW_Y)}
LIT_MIN_RED = 125      # Buy mean red: lit 164, dark 83-89 (2026-12-03 frames)

# Page `upgrades` (owner 2026-12-16, docs/UPGRADE_TARGETS.md): a run upgrade
# with a level and numeric cost lines. Scan the list below the World 2
# heading for the named row, like read_upgrade_rows.
UPGRADES_PAGE = catalog.UPGRADES_PAGE
CHALLENGE_PAGE = catalog.CHALLENGE_PAGE
UPGRADES_SCAN_FRAMES = 12
UPGRADES_SCROLL_DISTANCE = 650
UPGRADES_SCROLL_MS = 600
UPGRADES_SCROLL_WAIT_S = 0.9
UPGRADES_CROP = (40, -60, 860, 110)   # includes the level box above the row
# 2026-12-16 live: two lit-button taps (09:07, 10:15) saw no level rise in
# 1.2 s although the 10:15 one probably bought; wait longer for the level box.
UPGRADES_BUY_WAIT_S = 2.5
UPGRADES_BUYS_PER_VISIT = 10
SEEK_DRAGS = 4           # drags towards a row's last place before a full scan
# Before the tap the row top must read the same on two fresh frames (the list
# can still drift after the 600 ms scan swipe); at most this many extra frames.
UPGRADES_SETTLE_FRAMES = 3
UPGRADES_SETTLE_PX = 3
SCAN_INCOMPLETE = "scan incomplete"
UPGRADE_LEVELS_KEY = "_upgrade_levels"
LAST_RUN_LEVELS_KEY = "_last_run_levels"   # what the previous run reached (shown on the dashboard)
# The row's own Buy button, as (dx, dy) from the row's top edge.
# Checked 2026-12-16 at level 177 on a live frame with Triple Contract Chance
# 2/20 (tests/data/metrics/upgrades_w2_triple_contract_2_20.png, row top 252):
# the Buy button spans x ~687-820, y top+3..top+93, centre ~ (754, top+48);
# (760, 48) lies inside it. A tap on it was not tried yet: the Rafflenium
# cost (318e6) was not met (176e6), so the button was dimmed. Never Buy All.
UPGRADES_BUY_OFFSET = (760, 48)

_armed = False
_farm_floor = None     # floor the bot put the miner on
_last_check = 0.0
MINE_WAIT_S = 2.0          # a closing page: the mine is back within this
RECHECK_AFTER_BUY_S = 30.0
TOAST_RETRY_S = 2.0    # a reward toast is gone by then
_charges = {}
_unmet = None          # unmet bar names from the last page check
_pick = None           # what the armed target farms: ("bar", name) or ("veins", zone, floor)
_early_look = None     # (name, resource, need) that already brought a check forward
_blocked_until = {}    # name -> time: a veins/gems cost was short; no re-arm before it
_collected = set()     # names with nothing left to farm: only gems, or the owner's OK to buy, are missing
_last_met = {}         # name -> met list of the last buy-only look
_vein_short = {}       # name -> vein zone, while that target's veins cost is short
_buy_only_next = {}    # name -> time of the next look of a buy-only target
_on_done_retry = {}    # name -> time before which a failed on_done is not retried
ON_DONE_RETRY_S = 300.0
OFF_MINE_RETRY_S = 60.0
_vein_farm = {}        # name -> (zone, floor): the target farms its own veins there
_levels = {}           # name -> last level read on the Upgrades page this run
_missing_lib_until = {}   # name -> time: the named row crop is not in the library
_caps = {}             # name -> highest cap read on the Upgrades page this run
_last_page = {}        # name -> time of the last page visit (the data backstop)
_row_thumb = {}        # Upgrades row name -> the scrollbar thumb's top when the row was last seen
_open_fails = {}       # name -> page opens that failed in a row (kept armed meanwhile)
PAGE_OPEN_TRIES = 5    # then the old release and back-off

# Owner 2026-12-19: progress comes from the shared data (features/game_data.py),
# not from opening the page. The page's cost amounts ("have/need") are read on
# a visit and kept under NEEDS_KEY in temp/targets.json with the purchase count
# they belong to; between visits each cost is met or short by the Currencies
# panel balance against that amount. The page is opened only to buy (every
# cost met by the data, or a cost the data cannot see), and at least every
# PAGE_RECHECK_S while armed (a misread amount must not hide a lit Buy for long).
NEEDS_KEY = "_needs"
BAR_READ_KEY = "_bar_read"   # {name: {"bar", "level", "ts"}}: the Upgrade Pickaxe cost icon
PAGE_RECHECK_S = 1800.0


def vein_prefer():
    """(first, last) floors of the vein zone a waiting target is short of
    (e.g. "Space"), else None. Owner 2026-12-04 23:10:
    when a gild misses particular veins, prefer star floors in that range
    (as with Virtual 19-24); the stars' veins and drops fill it."""
    for zone in _vein_short.values():
        rng = ore_map.zone_floors(zone)
        if rng:
            return rng
    return None


def publish_claim(floor, name=""):
    """Phase 4b: the target's wanted floor as the floor claim, before the
    floor manager's next run (so floor Auto holds and `floor_free` is false
    at once). The floor manager recomputes the same claim from the beliefs."""
    try:
        floor = int(floor)
    except (TypeError, ValueError):
        return
    # Review follow-up 1 (Muse M2): never overwrite a higher claim (a star
    # park, Deep Delve, a rainbow hold) with the target's provisional one.
    # The floor manager recomputes on its next run; until then the higher
    # claim keeps the floor.
    if getattr(state, "floor_claim_hold", False) \
            and getattr(state, "floor_claim_activity", "") not in ("", "target_farm"):
        return
    state.floor_claim = {"activity": "target_farm", "floor": floor,
                         "expires": None,
                         "why": f"farming floor {floor} for target {name or state.target_hold}"}
    state.floor_claim_activity = "target_farm"
    state.floor_claim_hold = True


def clear_claim():
    """The target gave up the floor: drop its provisional claim. The floor
    manager recomputes (star, delve or Auto) on its next run."""
    if getattr(state, "floor_claim_activity", "") == "target_farm":
        state.floor_claim = None
        state.floor_claim_activity = ""
        state.floor_claim_hold = False


def vein_zones(cfg):
    """{cost index: zone} of the vein costs."""
    return {i: catalog.vein_zone(c) for i, c in enumerate(cfg["costs"]) if catalog.vein_zone(c)}


def gem_boxes(cfg):
    """Indexes of the gem costs."""
    return [i for i, c in enumerate(cfg["costs"]) if c == catalog.GEMS]


def pick_resource(cfg, met):
    """Owner 2026-12-19: farm the LAST missing resource in the row's cost list
    (bars and veins alike; the Void drone works on one). Returns ("bar", name),
    ("veins", zone, floor) or None when nothing farmable is missing. A bar
    counts as missing unless its box reads met; veins only when read short
    and their zone has a farm floor."""
    zones = vein_zones(cfg)
    pick = None
    for i, bar in enumerate(cfg["costs"]):
        m = met[i] if i < len(met) else None
        if catalog.is_bar(bar):
            if m is not True:
                pick = ("bar", bar)
        elif i in zones and m is False:
            vfloor = vein_farm_floor(zones[i])
            if vfloor is not None:
                pick = ("veins", zones[i], vfloor)
    return pick


# Owner 2026-12-19: Volcano veins are farmed on floor 70, the Volcano floor that
# costs no gem income (floors 67-68 lower it directly, 71-72 through the game
# speed). Zones not listed use their last floor.
VEIN_FARM_FLOORS = {"volcano": 70}


def vein_farm_floor(zone):
    """Owner 2026-12-07: a target farms its short veins on the last floor of
    the vein zone (Virtual 19-24 -> 24), unless VEIN_FARM_FLOORS names
    another floor (Volcano -> 70); None for a zone without a range."""
    rng = ore_map.zone_floors(zone) if zone else None
    if not rng:
        return None
    return VEIN_FARM_FLOORS.get(str(zone).strip().lower(), rng[1])


def vein_star_floor(zone, reached):
    """Owner 2027-01-02: the floor of the vein zone that has a star now, or
    None (then vein_farm_floor). From the last sign read, only floors reached
    this run, picked by the star rules (floors.pick_sign: STAR_PRIORITY, no
    floor that slows the bombs). A maxed star counts when no other is left:
    the veins are farmed there anyway."""
    rng = ore_map.zone_floors(zone) if zone else None
    if not rng:
        return None
    usable = [f for f in floors.S._sign_floors if rng[0] <= f <= min(rng[1], reached)]
    return floors.pick_sign(usable, maxed_ok=True) if usable else None


def vein_short_zone():
    """The vein zone named by vein_prefer(), or ""."""
    for zone in _vein_short.values():
        if ore_map.zone_floors(zone):
            return str(zone)
    return ""


def reset_after_prestige():
    """The miner is back on floor 1; an armed target farms again once its
    floors are reached (normally prestige is held while armed). The levels
    read for page `upgrades` targets are cleared: a run upgrade resets on
    prestige, so the next run starts the target again from 0."""
    global _farm_floor, _last_check
    _farm_floor = None
    _last_check = 0.0
    state.target_floor = None
    clear_claim()
    _set_saved("_farm_floor", None)    # the floors must be reached again
    _levels.clear()
    _caps.clear()
    _collected.clear()          # the bars are gone
    with _editing() as data:
        reached = data.pop(UPGRADE_LEVELS_KEY, None)
        if reached:
            data[LAST_RUN_LEVELS_KEY] = reached
    from features import target_queue
    target_queue.after_prestige()


def release(log=None, why=""):
    global _armed, _farm_floor, _unmet, _pick
    if getattr(state, "target_hold", "") and log:
        log(f"[TARGET] released ({why})")
    if _armed or _armed_saved():
        _set_armed_saved(None)
    _set_saved("_farm_floor", None)
    _armed = False
    _farm_floor = None
    _unmet = None
    _pick = None
    state.target_hold = ""
    state.target_floor = None
    state.target_veins = ""
    state.target_saves_gems = False
    state.target_ore = False
    clear_claim()


def yield_floor(log=None, why=""):
    """Give up the farm floor but stay armed (coordinator 2026-12-12 on the
    owner's star-buff / Veinmorpher yields): the target still holds back the
    prestige (`_armed` and the saved `_armed` stay, workflows
    `_saved_target_enabled`) until it is bought, released or its step is
    disabled. The next tick without a yield takes the floor back."""
    global _farm_floor
    if getattr(state, "target_hold", "") and log:
        log(f"[TARGET] floor given up ({why}); still armed, prestige held")
    _farm_floor = None
    _set_saved("_farm_floor", None)
    state.target_hold = ""
    state.target_floor = None
    state.target_veins = ""
    state.target_ore = False
    clear_claim()


def armed_name():
    """The target that is armed now (this process or saved before a restart), or ""."""
    return _armed_saved() or getattr(state, "target_hold", "") or ""


def waiting_nonbar(name):
    """True while `name` waits for a veins/gems cost (no re-arm before then)."""
    return time.time() < _blocked_until.get(name, 0.0) or name in _collected


def forget_waits(name=None):
    """The owner asked for a look now (Run now, or a target switched on): the
    back-off of `name`, or of every target, ends."""
    for waits in (_blocked_until, _buy_only_next, _missing_lib_until, _on_done_retry):
        if name is None:
            waits.clear()
        else:
            waits.pop(name, None)


def is_collected(name):
    """True while `name` has nothing left to farm: it waits for gems, or buying
    is off. It holds nothing, only looks, and the next target farms meanwhile
    (owner 2026-12-19)."""
    return name in _collected


def holding_prestige():
    """A target holds the prestige: it holds its floor, or it is armed and gave
    the floor up for a while (yield_floor; coordinator 2026-12-12)."""
    return bool(getattr(state, "target_hold", "")) or (bool(_armed) and bool(_armed_saved()))


def level_of(name):
    """The level of a permanent upgrade: the purchases counted in
    temp/targets.json, or the stats export's level when that is higher
    (bought by hand); the export never takes a level back."""
    try:
        counted = int(_load().get(name, 0) or 0)
    except (TypeError, ValueError):
        counted = 0
    return max(counted, _export_level(name))


def _export_level(name):
    upgrade = catalog.BY_ID.get(name)
    if upgrade is None or not upgrade.export:
        return 0
    from features import game_data
    key, first = upgrade.export
    value = game_data.export_value(key, permanent=True)
    return 0 if value is None else min(upgrade.cap, max(0, int(value) - first + 1))


def _export_run_level(name):
    """A run upgrade's level in the stats export of this run, or None: no
    export since the last prestige, or no known place in it."""
    upgrade = catalog.BY_ID.get(name)
    if upgrade is None or not upgrade.export or not upgrade.resets:
        return None
    from features import game_data
    key, first = upgrade.export
    value = game_data.export_value(key)
    return None if value is None else min(upgrade.cap, max(0, int(value) - first + 1))


def current_level(cfg):
    """The target's level now; None for a run upgrade not read this run."""
    return level_read(cfg["name"]) if cfg["page"] == UPGRADES_PAGE else level_of(cfg["name"])


def set_level(name, level):
    """The owner corrects the level the bot counts (/api/targets/<id>/progress)."""
    level = int(level)
    upgrade = catalog.BY_ID.get(name)
    with _editing() as data:
        if upgrade is not None and upgrade.resets:
            _levels[name] = level
            _section(data, UPGRADE_LEVELS_KEY)[name] = level
        else:
            data[name] = level
        data.pop(_on_done_key(name), None)
    _blocked_until.pop(name, None)
    _collected.discard(name)
    _buy_only_next.pop(name, None)


def level_read(name):
    """The level of run upgrade `name` this run, or None: the last one read on
    the Upgrades page, or the stats export's when that is higher (Buy All, the
    owner). Levels only rise within a run."""
    known = [lv for lv in (_page_level(name), _export_run_level(name)) if lv is not None]
    return max(known) if known else None


def _page_level(name):
    """The last level read on the page this run (memory, then temp/targets.json
    so a restart mid-run keeps it), or None."""
    if name in _levels:
        return _levels[name]
    levels = _load().get(UPGRADE_LEVELS_KEY)
    raw = levels.get(name) if isinstance(levels, dict) else None
    try:
        level = int(raw) if raw is not None and raw != "" else None
    except (TypeError, ValueError):
        level = None
    if level is not None:
        _levels[name] = level
    return level


def _note_level(name, level):
    """Keep the highest level read for `name` this run, in memory and in
    temp/targets.json; returns the recorded value."""
    try:
        level = int(level)
    except (TypeError, ValueError):
        return level_read(name)
    previous = level_read(name)
    if previous is not None and previous >= level:
        return previous
    _levels[name] = level
    with _editing() as data:
        _section(data, UPGRADE_LEVELS_KEY)[name] = level
    return level


def target_done(cfg):
    """The target's level is reached (`level`: the level wanted now)."""
    level = current_level(cfg)
    return level is not None and level >= cfg["level"]


def _page_and_costs(name):
    """(page, costs) of target `name`. The catalog answers while the list
    cannot be read: an armed target keeps its bars protected then too."""
    from features import target_queue
    try:
        cfg = target_queue.find(name)
        return (cfg["page"], cfg["costs"]) if cfg else ("", [])
    except ValueError:
        upgrade = catalog.BY_ID.get(name)
        return (upgrade.page, list(upgrade.costs_at(level_of(name) + 1))) if upgrade else ("", [])


def target_page(name):
    """The page of target `name`, or ""."""
    return _page_and_costs(name)[0]


def armed_pickaxe_only():
    """True while the armed target is a page `upgrades` target: Craft + Buy
    stays pickaxe-only on every floor for it (owner 2026-12-16, to protect
    its bars from Buy All; Workshop/Construct targets unchanged). Not when
    the target pays a World 3 bar: there the Upgrade Pickaxe row costs the
    world's first bar (Omeletite, 2026-12-20 frame), so its taps would spend
    the target's bar (CodeRabbit, PR #122); the buy table then buys nothing
    while the target collects."""
    name = armed_name()
    return bool(name) and target_page(name) == UPGRADES_PAGE and not _pays_world3_bar(name)


def _pays_world3_bar(name):
    from game.zones import WORLD2_LAST
    costs = _page_and_costs(name)[1]
    bar = costs[0] if costs and catalog.is_bar(costs[0]) else ""
    floor = ore_map.best_floor([bar]) if bar else None
    return bool(floor) and floor > WORLD2_LAST


def idle_reason(cfg):
    """Why `tick` would do nothing in game now, read without the screen or
    the action lock ("" when it might act). Owner 2026-12-13: the workflow
    ran about once a minute with every target done or waiting, and each run
    took the action lock, which stopped the transmute+pulse presses and
    toggled the drones. Only the paths of `tick` that return before any tap
    or hold change: bought out and not holding, yielding the floor while not
    holding it, and a short veins/gems cost before its next look. A challenge
    still runs (its completion is read on the screen)."""
    name = cfg["name"]
    holds = getattr(state, "target_hold", "") == name
    saved = _armed_saved() == name
    if target_done(cfg):
        tidy = holds or saved or name in _vein_short or name in _vein_farm
        if not tidy and on_done_pending(cfg):
            left = _on_done_retry.get(name, 0.0) - time.time()
            return f"done ({name}; on_done retry in {int(left)} s)" if left > 0 else ""
        return "" if tidy else f"done ({name})"
    if cfg.get("page") == UPGRADES_PAGE:
        left = _missing_lib_until.get(name, 0.0) - time.time()
        if left > 0:
            return f"waiting for the row icon {cfg.get('row') or ''} in the library (next look in {int(left)} s)"
    if not cfg["farm"] or (name in _collected and not (holds or saved)):
        left = _buy_only_next.get(name, 0.0) - time.time()
        return f"buy only (next look in {int(left)} s)" if left > 0 else ""
    if cfg["page"] == CHALLENGE_PAGE:
        return ""
    why = floors.target_yield()
    if why:
        return "" if holds else f"yielding the floor ({why})"
    if _armed or saved:
        return ""
    if time.time() < _blocked_until.get(name, 0.0):
        return "waiting for its next look"
    return ""


def _on_done_key(name):
    return f"_on_done:{name}"


def on_done_pending(cfg):
    """The last wanted level is bought and its `on_done` settings are not applied yet."""
    level = current_level(cfg) if cfg.get("on_done") else None
    return level is not None and level >= cfg["final_level"] \
        and _load().get(_on_done_key(cfg["name"])) != cfg["final_level"]


def apply_on_done(cfg, log):
    """Apply the bought-out target's `on_done` settings once (saved in
    temp/targets.json, so a restart between the purchase and this applies
    them then). Returns True once applied."""
    if not on_done_pending(cfg) or time.time() < _on_done_retry.get(cfg["name"], 0.0):
        return False
    from web.config_api import patch_settings
    try:
        result = patch_settings(cfg["on_done"])
    except Exception as exc:
        # Retried after a back-off (review P3, PR #44): not on every run, each
        # of which would take the action lock for nothing.
        _on_done_retry[cfg["name"]] = time.time() + ON_DONE_RETRY_S
        log(f"[TARGET] {cfg['name']}: on_done settings failed: {type(exc).__name__}: {exc}; "
            f"retry in {int(ON_DONE_RETRY_S)} s")
        return False
    _set_saved(_on_done_key(cfg["name"]), cfg["final_level"])
    changed = [f"{c['key']} {c['old']} -> {c['new']}" for c in result.get("live", [])]
    log(f"[TARGET] {cfg['name']}: bought; on_done applied ({', '.join(changed) or 'already set'})"
        + (f"; restart needed for {', '.join(result['restart'])}" if result.get("restart") else ""))
    return True


def buy_only_tick(screen, tap, sleep, log, cfg, cancelled=None):
    """One look of a target that farms nothing (buy only, or collected) every
    check_every_s: the shared data first, the row opened only when the data
    does not show a cost short; a lit Buy is tapped. No holds, no farm floor."""
    name = cfg["name"]
    left = _buy_only_next.get(name, 0.0) - time.time()
    if left > 0:
        return f"buy only (next look in {int(left)} s)"
    # Off the mine (a menu, a dialog) the next look is a minute away, not the
    # next run, so the lock is not taken every run meanwhile (review P3, PR #44).
    _buy_only_next[name] = time.time() + OFF_MINE_RETRY_S
    img = screen()
    if img is None:
        return "no screenshot"
    if not floors.on_mine(_gray(img)):
        return "skip (mine HUD not visible)"
    _buy_only_next[name] = time.time() + cfg["check_every_s"]
    if cfg["page"] == UPGRADES_PAGE:
        shortcut = _upgrades_data_check(screen, tap, sleep, log, cfg, cancelled)
        result, info, done_now = (*shortcut, False) if shortcut is not None else \
            check_upgrades_page(screen, tap, sleep, log, cfg, cancelled=cancelled)
        if info is not None:
            _note_info(name, info)
            _last_met[name] = [info.get("bar_met")]
            log(upgrades_progress_line(cfg, info, f" (buy only) -> {result}"))
        row = info
    else:
        shortcut = _data_check(screen, tap, sleep, log, cfg, cancelled)
        result, row, done_now = (*shortcut, False) if shortcut is not None else \
            check_page(screen, tap, sleep, log, cfg)
        if row is not None:
            _last_met[name] = list(row["met"])
            log(f"[TARGET] {name} (buy only): {result}; costs {_marks(cfg['costs'], row['met'])}")
    if row is None:
        log(f"[TARGET] {name} (buy only): {result}")
        if result == "row not found on the page":
            _buy_only_next[name] = time.time() + max(cfg["check_every_s"], MISSING_ROW_BACKOFF_S)
            if cfg["page"] == UPGRADES_PAGE and _hidden_maxed(cfg):
                log(f"[TARGET] {name}: row hidden after level {level_read(name)}; maxed at {cfg['level']} -> done")
                _note_level(name, cfg["level"])
    if target_done(cfg):
        apply_on_done(cfg, log)
        return f"done ({name})"
    if done_now:
        _buy_only_next[name] = time.time() + RECHECK_AFTER_BUY_S
    return f"buy only: {result}"


def _marks(costs, met):
    return " ".join(f"{c}={'ok' if m else ('?' if m is None else 'short')}" for c, m in zip(costs, met))


def _note_info(name, info):
    """Keep the level and cap an Upgrades page read (or purchase) showed."""
    for level in (info.get("level"), info.get("new_level")):
        if level is not None:
            _note_level(name, level)
    if info.get("cap") is not None:
        _note_cap(name, info["cap"])


_progress_lock = threading.RLock()     # the workflow and the dashboard both write
_progress_cache = {"stamp": None, "data": {}}


def _load():
    """temp/targets.json, parsed once per change. Read only: changes go
    through _editing()."""
    path = _progress_path()
    with _progress_lock:
        try:
            st = path.stat()
            stamp = (str(path), st.st_mtime_ns, st.st_size, st.st_ino)
            if stamp != _progress_cache["stamp"]:
                data = json.loads(path.read_text())
                if isinstance(data, dict):
                    from features import target_queue
                    if target_queue.has_old_names(data):
                        # Here, so that no reader (the restart restore first of
                        # all) ever sees an armed target under its old name.
                        data, stamp = target_queue.migrate_file(path, data), None
                _progress_cache.update(stamp=stamp, data=data if isinstance(data, dict) else {})
        except (OSError, ValueError):
            _progress_cache.update(stamp=None, data={})
        return _progress_cache["data"]


def _save(data):
    path = _progress_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(path, data, indent=1, ensure_ascii=True,
                      trailing_newline=False, allow_nan=True)


@contextmanager
def _editing():
    """The progress to change; written on exit when it did change."""
    with _progress_lock:
        old = _load()
        data = copy.deepcopy(old)
        yield data
        if data != old:
            _save(data)


def _section(data, key):
    """The dict under `key`, made when missing or damaged."""
    if not isinstance(data.get(key), dict):
        data[key] = {}
    return data[key]


def saved(key):
    return _load().get(key)


def _add_bought(name):
    with _editing() as data:
        data[name] = count = level_of(name) + 1
    # The purchase spent bars/veins: no reader may share a balance read before it
    # (the sale would compare a pre-purchase count with SELL_BAR_TARGETS).
    from features import game_data
    game_data.invalidate()
    return count


def _armed_saved():
    return _load().get("_armed")


def _set_armed_saved(name):
    """Remember an armed target across bot restarts: the bars gathered so
    far are lost if a restart drops the prestige hold while the bomb bank
    is below min_charges."""
    _set_saved("_armed", name or None)


def _set_saved(key, value):
    with _editing() as data:
        if value is None:
            data.pop(key, None)
        else:
            data[key] = value


def saved_floor():
    """The floor `restore_after_restart` gives back to the armed target, or None."""
    name, farm = _armed_saved(), _load().get("_farm_floor")
    return int(farm) if name and farm and _still_wanted(name) else None


def restore_after_restart() -> bool:
    """Right after a bot restart the in-memory holds are empty: the floor
    Auto guard (15 s after start) switched Auto on and the miner climbed
    17 -> 32 before the target step's first tick (2026-12-03 21:25).
    Restore the prestige and floor holds from temp/targets.json.

    Returns True when the restore is settled: the hold was published, or there
    is nothing left to publish (the memory already holds a target, no target
    is saved, or the saved target's step was switched off). Returns False when
    another activity's claim owns the floor: nothing is published and the
    caller has to try again on a later tick (CodeRabbit review 2026-12-13: a
    one-time latch must not consume a skipped restore)."""
    if getattr(state, "target_floor", None):
        return True
    if getattr(state, "floor_claim_hold", False):
        # Phase 4b: a star/delve/target claim owns the floor; do not publish a
        # saved target claim over it (the floor manager may have cleared
        # target_floor because another activity won).
        return False
    name, farm = _armed_saved(), _load().get("_farm_floor")
    if name and not _still_wanted(name):
        # 2026-12-11: a target switched off (or done) while armed must not hold
        # the floor and the prestige after a restart.
        _set_armed_saved(None)
        return True
    if name and farm:
        state.target_hold = name
        state.target_floor = int(farm)
        # Phase 4b: publish the restored hold as a claim so the floor Auto
        # guard keeps holding before the first floor-manager run.
        state.floor_claim = {"activity": "target_farm", "floor": int(farm),
                             "expires": None, "why": f"target {name} (restored)"}
        state.floor_claim_activity = "target_farm"
        state.floor_claim_hold = True
    return True


def _still_wanted(name):
    """False when target `name` is switched off, removed, done or buy-only
    (which holds neither floor nor prestige), or no workflow runs the list. An
    unreadable list counts as wanted: the hold is kept."""
    from features import target_queue
    if not target_queue.workflows_running_it():
        return False
    try:
        cfg = target_queue.find(name)
    except Exception:
        return True
    return bool(cfg) and cfg["farm"] and not target_done(cfg)


def read_needs(img_bgr, row, page):
    """The amount each cost of an open row asks for ("have/need" -> need), in
    LAYOUTS[page]["costs"] order; None where the text is unread or does not
    agree with the box colour (have >= need must be what the colour says: a
    misread amount is worse than none, the page is then checked again)."""
    from core.digit_reader import is_clipped, parse_amount, read_cost_text
    out = []
    cy = row["cy"]
    met = row.get("met") or []
    for i, (x1, y1, x2, y2) in enumerate(LAYOUTS[page]["costs"]):
        if page in ("workshop", "stargazing_upgrades"):
            # First, because a wide box reaches into the next cost of the two lines.
            amount = _two_line_need(img_bgr, (x1, cy + y1, x2, cy + y2), met[i] if i < len(met) else None)
            if amount:
                out.append(amount)
                continue
        best, cut = None, 0
        # 2026-12-19: the laid-out box can clip the last character ("3.47e12"
        # read as "3.47e1" = 34.7 on Platinize 9), and a wider box can take in
        # the next column. Every width is tried and the longest read that
        # parses and agrees with the box colour wins: a clipped read is a
        # prefix of the full one.
        # 2026-12-28: with four significant digits "70.16e9/52.50e12" ends 86 px
        # past the Research box and touches the "(0.13%)" after it, so only a
        # few widths read it whole: small steps, and no clipped amounts. A
        # longer clipped read shows that a need of bare digits ("52") is cut too.
        for dx2 in range(0, COST_WIDEN_PX + 1, 2):
            text = read_cost_text(img_bgr, (x1, cy + y1, x2 + dx2, cy + y2))
            if not text or text.count("/") != 1:
                continue
            have_s, need_s = text.split("/")
            if is_clipped(have_s) or is_clipped(need_s):
                cut = max(cut, len(text))
                continue
            have, amount = parse_amount(have_s), parse_amount(need_s)
            if have is None or amount is None or amount <= 0:
                continue
            colour = met[i] if i < len(met) else None
            if colour is not None and (have >= amount) != bool(colour):
                continue
            # Same length: the wider box wins. A cut last glyph can read as another
            # one (2026-12-28: "5.500e6" as "5.500e8" with half the 6 outside).
            if best is None or len(text) >= best[0]:
                best = (len(text), amount, need_s.isdigit())
        out.append(best[1] if best and not (best[2] and best[0] < cut) else None)
    return out


def _two_line_need(img_bgr, box, colour):
    """The amount of a Workshop cost drawn as two lines, "11.96e12/" over
    "31.31e12" (long amounts, since the game shows four significant digits,
    2026-12-28), or None. The box can take in the next cost's icon or cut the
    last character, so a few widths are tried and the longest whole read counts."""
    from core.digit_reader import is_clipped, parse_amount, read_cost_text
    x1, y1, x2, _y2 = box

    def amount(dy):
        best = ("", None)
        for dx in (-10, -6, 0):
            text = (read_cost_text(img_bgr, (x1, y1 + dy, x2 + dx, y1 + dy + 28)) or "").rstrip("./")
            if len(text) > len(best[0]) and not is_clipped(text) and parse_amount(text) is not None:
                best = (text, parse_amount(text))
        return best[1]
    have, need = amount(1), amount(31)
    if have is None or not need or (colour is not None and (have >= need) != bool(colour)):
        return None
    return need


def _read_needs_quietly(img, row, page):
    """read_needs, or [] when it fails: the amounts are extra evidence only."""
    try:
        return read_needs(img, row, page)
    except Exception:
        return []


def _needs_moved(before, after):
    """True when a cost read on both frames asks for another amount."""
    return any(a and b and abs(a - b) > 1e-6 * max(a, b) for a, b in zip(before, after))


def _note_entry(key, name, entry):
    """Keep a page read (NEEDS_KEY, BAR_READ_KEY) for `name`. An unchanged,
    still valid one is left alone; a read after a prestige renews its time."""
    from features import game_data
    old = (_load().get(key) or {}).get(name) or {}
    if game_data.after_prestige(old.get("ts")) and all(old.get(k) == v for k, v in entry.items()):
        return
    with _editing() as data:
        _section(data, key)[name] = {**entry, "ts": round(time.time())}


def _note_needs(name, needs):
    """Keep the amounts a page read gave for `name`, with the ones given by hand
    for the same level. One transaction: a give_needs between a read and its
    write would otherwise be lost, or a taken-back amount restored."""
    from features import game_data
    with _editing() as data:
        section = _section(data, NEEDS_KEY)
        old = section.get(name) if isinstance(section.get(name), dict) else {}
        entry = {"bought": level_of(name), "needs": list(needs)}
        if isinstance(old.get("given"), list) and old.get("bought") == entry["bought"]:
            entry["given"] = list(old["given"])
        if game_data.after_prestige(old.get("ts")) and all(old.get(k) == v for k, v in entry.items()):
            return
        section[name] = {**entry, "ts": round(time.time())}


def give_needs(name, amounts):
    """Owner 2026-12-30: cost amounts the page read cannot give. The game draws
    a long amount into the percentage after it ("5.500e15" and "(0.89%)" share
    the last digit), so the read leaves that cost empty. A given amount fills an
    empty cost only: an amount read off the page wins. It stays with the level
    (a purchase drops it) and through page reads and prestiges; `None` leaves a
    cost to the reader, an empty list takes them all back."""
    amounts = [None if v is None else float(v) for v in amounts]
    with _editing() as data:
        old = _section(data, NEEDS_KEY).get(name)
        keep = old if isinstance(old, dict) and old.get("bought") == level_of(name) else {}
        entry = {"bought": level_of(name), "needs": keep.get("needs") or [None] * len(amounts),
                 "ts": keep.get("ts") or round(time.time())}
        if any(v is not None for v in amounts):
            entry["given"] = amounts
        _section(data, NEEDS_KEY)[name] = entry


def stored_needs(name):
    """The cost amounts last read for `name`, or None when none were read
    since its last purchase (a purchase can change the next level's cost)."""
    data = _load()
    entry = (data.get(NEEDS_KEY) or {}).get(name) if isinstance(data.get(NEEDS_KEY), dict) else None
    if not isinstance(entry, dict) or not isinstance(entry.get("needs"), list):
        return None
    if int(entry.get("bought", -1)) != level_of(name):
        return None
    from features import game_data
    if not game_data.after_prestige(entry.get("ts")):
        return None      # owner 2026-12-19: read before the last prestige = missing
    given = entry.get("given") if isinstance(entry.get("given"), list) else []
    needs = [v if v is not None or i >= len(given) else given[i] for i, v in enumerate(entry["needs"])]
    return [float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
            for v in needs]


def _needs_missing(cfg):
    """True when the amount of one of the target's costs is not stored."""
    needs = stored_needs(cfg["name"]) or []
    return any(res and (i >= len(needs) or needs[i] is None) for i, res in enumerate(cfg["costs"]))


def data_progress(cfg, max_age_s, now=None):
    """(met, detail) of each cost from the shared data, or None when no
    amounts are stored. met[i]: True/False from the Currencies balance
    against the stored amount, None when either is unknown or stale."""
    from features import game_data
    needs = stored_needs(cfg["name"])
    if not needs:
        return None
    met, detail = [], []
    for i, res in enumerate(cfg["costs"]):
        need = needs[i] if i < len(needs) else None
        have = game_data.balance(res, max_age_s=max_age_s, now=now) if res else None
        if need is None or have is None:
            met.append(None)
            detail.append(f"{res or '-'} ?")
        else:
            met.append(have >= need)
            detail.append(f"{res} {_fmt_amount(have)}/{_fmt_amount(need)}")
    return met, detail


def _farmed_cost(cfg):
    """(resource, need) of the cost the armed target farms now, (None, None)
    when that is not known."""
    if cfg["page"] == UPGRADES_PAGE:
        resource = _unmet[0] if _unmet else None
        return resource, _claims(dict(cfg, buy=True)).get(resource)
    if not _pick:
        return None, None
    needs = stored_needs(cfg["name"]) or []
    for i, res in enumerate(cfg["costs"]):
        if res == _pick[1] or (_pick[0] == "veins" and catalog.vein_zone(res) == _pick[1]):
            return res, needs[i] if i < len(needs) else None
    return None, None


def _farmed_enough(cfg):
    """True when the balance of what the target farms covers its cost: the next
    check is due now, not at the end of check_every_s (2027-01-01: Manhattite
    passed 36e12 within a minute and reached 954e12 on floor 95 while Dynamite
    was still short). Once per amount: if the check then still finds it short (a
    misread amount), the next one waits its turn, so the page is not reopened
    every tick."""
    global _early_look
    from features import game_data
    resource, need = _farmed_cost(cfg)
    have = game_data.balance(resource, max_age_s=cfg["check_every_s"]) if resource else None
    met = _cost_met(have, need)
    if met is False:
        _early_look = None           # short (again): the next time it is covered counts
    look = (cfg["name"], resource, need)
    if met is not True or look == _early_look:
        return False
    _early_look = look
    return True


def _check_due(cfg):
    """Whether the armed target looks at its costs on this tick."""
    return time.time() - _last_check >= cfg["check_every_s"] or _farmed_enough(cfg)


def _read_missing_balances(screen, tap, sleep, log, cfg, cancelled=None):
    """After a page visit: read the Currencies tabs of the costs without a
    balance. The page decides from its own colours, so after a restart (the
    balances are in memory only) a cost the mine does not show stayed "?"."""
    from features import game_data
    missing = [c for c in cfg["costs"] if c and c != catalog.GEMS and game_data.balance(c) is None]
    tabs = game_data.tabs_for(missing)
    if tabs:
        game_data.refresh(tabs, float(cfg["check_every_s"]), screen, tap, sleep, log, cancelled)


def _page_age_s(name, entry):
    """Seconds since the page was last read; after a restart, since the stored
    amounts were."""
    try:
        return time.time() - float(_last_page.get(name, (entry or {}).get("ts") or 0.0))
    except (TypeError, ValueError):
        return time.time()


def _data_check(screen, tap, sleep, log, cfg, cancelled=None):
    """Decide from the shared data whether the page needs opening. Returns
    (result, row) when every required cost is known and one is short (the
    page stays closed), None when the page must be opened: amounts never
    read, a bar or vein cost unknown, every cost met (a purchase visit; with
    buying off the page stays closed), or PAGE_RECHECK_S
    since the last visit. Reads the Currencies tabs the costs live on when they are older
    than check_every_s (a read by the sale moments ago is shared)."""
    from features import game_data
    name = cfg["name"]
    if cfg.get("page") not in LAYOUTS or not stored_needs(name):
        return None
    if _page_age_s(name, (_load().get(NEEDS_KEY) or {}).get(name)) >= PAGE_RECHECK_S:
        return None
    max_age = float(cfg["check_every_s"])
    tabs = game_data.tabs_for(cfg["costs"])
    if tabs:
        game_data.refresh(tabs, max_age, screen, tap, sleep, log, cancelled)
    progress = data_progress(cfg, max_age)
    if progress is None:
        return None
    met, detail = progress
    gems = gem_boxes(cfg)
    if any(m is None and i not in gems for i, m in enumerate(met)):
        return None      # an unread amount or a stale tab: the page decides
    if all(met):
        return None if cfg["buy"] else (f"collected ({', '.join(detail)})",
                                        {"met": met, "lit": True, "source": "data"})
    return f"short by the data ({', '.join(detail)})", {"met": met, "lit": False, "source": "data"}


def _note_upgrade_needs(name, level, bar_need, gold_need):
    """Page `upgrades`: the next level's costs as read on the page, kept with
    the level they belong to (NEEDS_KEY, like the Construct amounts)."""
    _note_entry(NEEDS_KEY, name, {"level": int(level), "bar_need": float(bar_need),
                                  "gold_need": float(gold_need) if gold_need is not None else None})


def _upgrades_data_check(screen, tap, sleep, log, cfg, cancelled=None):
    """Page `upgrades` from the shared data (owner 2026-12-19: gold is on the
    mine HUD, read with the level; the bar on the Currencies panel): with the
    costs stored for the level known now (or a lower one: the next level never
    costs less, so what is short of that is short), read after the last prestige, a
    visit within PAGE_RECHECK_S and the bar or gold known short, returns
    (result, info) and the page stays closed. None = open the page (to buy,
    or because the data cannot tell)."""
    from features import game_data, upgrade_rows
    name = cfg["name"]
    entry = ((_load().get(NEEDS_KEY) or {}) if isinstance(_load().get(NEEDS_KEY), dict) else {}).get(name)
    level = level_read(name)
    if not isinstance(entry, dict) or level is None or not isinstance(entry.get("level"), int) \
            or not game_data.after_prestige(entry.get("ts")):
        return None
    # The Upgrade Pickaxe costs another bar at another level.
    if entry["level"] > level or (entry["level"] < level and cfg.get("row") == upgrade_rows.PICKAXE_ROW):
        return None
    # Its amount alone does not say which bar: the icon can be unread while the
    # row flashes after a buy (2027-01-01: Vaporium at 124, Rationium farmed on).
    if cfg.get("row") == upgrade_rows.PICKAXE_ROW and read_bar(name, level) is None:
        return None
    if _page_age_s(name, entry) >= PAGE_RECHECK_S:
        return None
    bar = cfg["costs"][0] if cfg["costs"] else ""
    max_age = float(cfg["check_every_s"])
    tabs = game_data.tabs_for([bar]) if bar else []
    if tabs:
        game_data.refresh(tabs, max_age, screen, tap, sleep, log, cancelled)
    bar_have = game_data.balance(bar, max_age_s=max_age) if bar else None
    gold_have = game_data.balance("gold", max_age_s=max_age)
    bar_need, gold_need = entry.get("bar_need"), entry.get("gold_need")
    bar_met = _cost_met(bar_have, bar_need)
    gold_met = _cost_met(gold_have, gold_need) if gold_need else True
    if bar_met is not False and gold_met is not False:
        return None
    info = {"top": None, "level": level, "cap": None, "bar": bar,
            "bar_have": bar_have, "bar_need": bar_need, "gold_have": gold_have, "gold_need": gold_need,
            "bar_met": bar_met, "gold_met": gold_met,
            "unmet": [] if bar_met is True else ([bar] if bar else []), "new_level": None, "source": "data"}
    return ("bar short" if bar_met is False else "gold short"), info


def _claims(cfg):
    """{resource: amount this target still has to pay}: the stored cost
    amounts of a Construct row, or the bar and gold of the Upgrades row's next
    level. An amount is None when it was never read (or is stale). A target
    that only collects keeps its bars and veins, not gems or gold: it is not
    about to buy, so it must not hold up a target that is."""
    name = cfg["name"]
    if cfg["page"] == UPGRADES_PAGE:
        data = _load()
        entry = (data.get(NEEDS_KEY) or {}).get(name) if isinstance(data.get(NEEDS_KEY), dict) else None
        from features import game_data, upgrade_rows
        ok = isinstance(entry, dict) and entry.get("level") == level_read(name) \
            and game_data.after_prestige(entry.get("ts")) \
            and (cfg.get("row") != upgrade_rows.PICKAXE_ROW or read_bar(name, entry["level"]) is not None)
        out = {cfg["costs"][0]: entry.get("bar_need") if ok else None} if cfg["costs"] else {}
        if cfg.get("row") != upgrade_rows.PICKAXE_ROW:
            # The Upgrade Pickaxe row costs no gold (CodeRabbit, PR #122).
            out["gold"] = entry.get("gold_need") if ok else None
    else:
        needs = stored_needs(name) or []
        out = {res: (needs[i] if i < len(needs) else None) for i, res in enumerate(cfg["costs"])}
    if not cfg["buy"]:
        out.pop(catalog.GEMS, None)
        out.pop("gold", None)
    return out


def purchase_held(cfg):
    """Owner 2026-12-19: a lower-priority purchase must not spend what an
    earlier target in the queue still needs ("don't spend the gems on plat 9
    before world 3"). For every unfinished, enabled target before `cfg` in the
    queue that shares a resource with it, the balance after this purchase
    must still cover that target's amount. Returns "" when the Buy may go
    ahead, else the reason (also when an amount or balance is unknown:
    missing means never)."""
    from features import game_data, target_queue
    try:
        # One that waits for another upgrade is not about to buy (and that
        # upgrade may be `cfg`).
        earlier = [other for other in target_queue.before(cfg["name"])
                   if not target_done(other) and not target_queue.missing_need(other)]
    except Exception:
        return "the target list could not be read"
    if not earlier:
        return ""
    mine = _claims(cfg)
    max_age = float(cfg.get("check_every_s") or 300.0)
    for other_cfg in earlier:
        theirs = _claims(other_cfg)
        for res, need in mine.items():
            if res not in theirs:
                continue
            other = theirs[res]
            have = game_data.balance(res, max_age_s=max_age)
            if need is None or other is None or have is None:
                return f"held for {other_cfg['label']} ({res}: an amount is not known)"
            if have - need < other:
                return (f"held for {other_cfg['label']} ({res}: {_fmt_amount(have)} - {_fmt_amount(need)} "
                        f"would leave less than its {_fmt_amount(other)})")
    return ""


def bars_still_needed():
    """Bar names (the ore behind each bar) that an unfinished target still
    needs, for every level up to the wanted one (owner 2026-12-18: the Craft +
    Buy sale must never sell a target's ore). None when the list could not be
    read (the caller keeps every ore: missing means never)."""
    from features import target_queue
    try:
        return target_queue.bars_needed()
    except Exception:
        return None


def read_bar(name, level=None):
    """The bar the Upgrade Pickaxe target's row showed at its last page
    check after the last prestige, or None. With `level`: only a read at that
    level (the row's resource changes with the level; crq, PR #135)."""
    data = _load()
    entry = (data.get(BAR_READ_KEY) or {}).get(name) if isinstance(data.get(BAR_READ_KEY), dict) else None
    if not isinstance(entry, dict) or not entry.get("bar"):
        return None
    if level is not None and entry.get("level") != level:
        return None
    from features import game_data
    return str(entry["bar"]) if game_data.after_prestige(entry.get("ts")) else None


def _note_read_bar(name, bar, level):
    _note_entry(BAR_READ_KEY, name, {"bar": bar, "level": level})


def cost_status(cfg):
    """[{resource, have, need, met, last, age_s}] for the dashboard, from what is
    known now (nothing is read in game); None = unknown. `last` and `age_s`: the
    balance as last read, given only when `have` is unknown because that reading
    is not trusted any more (spent from, before the last prestige, a failed
    scan). Display only: no decision may read them."""
    from features import game_data
    if cfg["page"] == UPGRADES_PAGE:
        needs = _claims(dict(cfg, buy=True))
    elif cfg["page"] == CHALLENGE_PAGE:
        needs = {ore: None for ore in cfg["costs"]}
    else:
        amounts = stored_needs(cfg["name"]) or []
        needs = {c: (amounts[i] if i < len(amounts) else None) for i, c in enumerate(cfg["costs"])}
    out = []
    for resource, need in needs.items():
        have = game_data.balance(resource)
        last, ts = game_data.last_reading(resource) if have is None else (None, 0.0)
        out.append({"resource": resource, "have": have, "need": need, "met": _cost_met(have, need),
                    "last": last, "age_s": round(max(0.0, time.time() - ts), 1) if last is not None else None})
    return out


def cost_met(img_bgr, box):
    """Cost text colour: white = met, grey (128,128,128) = not enough yet.
    None when the box shows neither."""
    x1, y1, x2, y2 = box
    a = img_bgr[max(0, y1):y2, max(0, x1):x2].astype(int)
    if a.size == 0:
        return None
    lo, hi = a.min(axis=2), a.max(axis=2)
    flat = hi - lo <= 12
    white = int((flat & (lo >= 235)).sum())
    grey = int((flat & (lo >= 115) & (hi <= 140)).sum())
    if white < 15 and grey < 15:
        return None
    return white > grey


def _button_bgr(img_bgr, cx, cy):
    return img_bgr[cy - 25:cy + 25, cx - 50:cx + 50].reshape(-1, 3).astype(int).mean(axis=0)


def buy_lit(img_bgr, cx, cy):
    """Bright red (affordable): mean BGR about (50-70, 39-60, 164-178)."""
    b, g, r = _button_bgr(img_bgr, cx, cy)
    return r >= LIT_MIN_RED and r > g + 60 and r > b + 60 and g < 100


def buy_armed(img_bgr, cx, cy):
    """Orange after a first tap that only arms it (Gild Statue, 2026-12-03:
    mean BGR (64,133,229)); a second tap confirms."""
    b, g, r = _button_bgr(img_bgr, cx, cy)
    return r >= 180 and g >= 100 and r > g + 50 and r > b + 100


ROW_BLUR = (5, 5)


def _blurred_match(gray, tpl, roi, thr):
    """The row label matched on a 5x5 Gaussian blur of frame and template.
    The Workshop centres each title with its stat text ("Bomb Damage - 1.45x
    > 1.60x"), so the label moves sideways as the level changes, and the game's
    scaled pixel font snaps its glyphs differently at each position: the W3
    Bomb Damage template cut at level 0 scored 0.999 there but 0.796 at level 3
    (2026-12-22, "row not found"). Blurred: 0.902, while different labels stay
    at 0.78 or below."""
    from core.vision import _load_template_gray
    t = _load_template_gray(tpl) if isinstance(tpl, str) else tpl
    miss = {"found": False, "score": 0.0, "cx": 0, "cy": 0}
    if t is None or gray is None:
        return miss
    x1, y1, x2, y2 = roi
    area = gray[y1:y2, x1:x2]
    th, tw = t.shape[:2]
    if area.shape[0] < th or area.shape[1] < tw:
        return miss
    res = cv2.matchTemplate(cv2.GaussianBlur(area, ROW_BLUR, 0),
                            cv2.GaussianBlur(t, ROW_BLUR, 0), cv2.TM_CCOEFF_NORMED)
    _, val, _, loc = cv2.minMaxLoc(res)
    return {"found": val >= thr, "score": float(val),
            "cx": x1 + loc[0] + tw // 2, "cy": y1 + loc[1] + th // 2}


def read_row(img_bgr, tpl, page, label_dy=0):
    """Find the target row on an open page: {'cy', 'met': [...], 'lit',
    'buy': (x, y)} or None when the label is not shown. `label_dy` moves the
    anchor from the template to where a one-line label would be (a two-line
    Workshop label: template on its first line, +20)."""
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    m = floors._found(gray, tpl, ROW_ROI, 0.85)
    lay = LAYOUTS[page]
    if not m["found"] and lay.get("blur_match"):
        m = _blurred_match(gray, tpl, ROW_ROI, 0.85)
    if not m["found"]:
        return None
    cy = int(m["cy"]) + int(label_dy)
    met = [cost_met(img_bgr, (x1, cy + y1, x2, cy + y2)) for x1, y1, x2, y2 in lay["costs"]]
    bx, bdy = lay["buy"]
    return {"cy": cy, "met": met, "lit": buy_lit(img_bgr, bx, cy + bdy), "buy": (bx, cy + bdy)}


def _gray(img):
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def _save_crop(name, img, cy, page):
    _write_crop(name, img, cy, LAYOUTS[page]["crop"])


def _write_crop(name, img, cy, box):
    try:
        x1, y1, x2, y2 = box
        crops = _crops_dir()
        crops.mkdir(parents=True, exist_ok=True)
        slug = "".join(c if c.isalnum() else "_" for c in name)[:40]
        cv2.imwrite(str(crops / f"{slug}_{time.strftime('%Y%m%d_%H%M%S')}.png"),
                    img[max(0, cy + y1):cy + y2, x1:x2])
        # Oldest first by time: sorting by name deleted every "Gild_..." crop
        # before any "Transmuter_..." or "Unlock_..." one (2026-12-04).
        files = sorted(crops.glob("*.png"), key=lambda f: f.stat().st_mtime)
        for old in files[:-_CROPS_KEEP]:
            old.unlink()
    except Exception:
        pass


def _save_missing(name, img):
    """The whole page when the row is missing (one file per target,
    overwritten), so a moved or maxed row can be diagnosed from the log."""
    try:
        crops = _crops_dir()
        crops.mkdir(parents=True, exist_ok=True)
        slug = "".join(c if c.isalnum() else "_" for c in name)[:40]
        cv2.imwrite(str(crops / f"missing_{slug}.png"), img)
    except Exception:
        pass


def _save_after_buy(name, img):
    """The whole page after a Buy tap that showed no level rise (one file per
    target, overwritten): whether the tap missed or the read did."""
    try:
        crops = _crops_dir()
        crops.mkdir(parents=True, exist_ok=True)
        slug = "".join(c if c.isalnum() else "_" for c in name)[:40]
        cv2.imwrite(str(crops / f"after_buy_{slug}.png"), img)
    except Exception:
        pass


def _close_page(screen, tap, sleep):
    """One close tap on a menu page (the shared X), then a re-check; never a
    tap on a screen ui_nav does not know."""
    ui_nav.back_to_mine(screen, tap, sleep, max_steps=1)


def _open_page(screen, tap, sleep, page, row_tpl=None):
    _close_page(screen, tap, sleep)        # a menu left open
    img = screen()
    if img is None:
        return None
    m = floors._found(_gray(img), MENU_TPL, MENU_ROI, 0.85)
    if not m["found"]:
        return None
    tap(m["cx"], m["cy"])
    tile_roi = TILE_ROIS.get(page, TILE_ROI)
    # 2026-12-14: poll for the menu tile instead of the fixed 0.9 s; the old
    # wait is the timeout, so a slow menu is no slower.
    img, found = floors._wait_template(screen, sleep, TILES[page], tile_roi, 0.9)
    if img is None or not found:
        return None
    tile = floors._found(_gray(img), TILES[page], tile_roi, 0.85)
    if not tile["found"]:
        _close_page(screen, tap, sleep)
        return None
    tap(tile["cx"], tile["cy"])
    if page != UPGRADES_PAGE:
        # 2026-12-19 13:49: the Construct tile tap did not take; the main menu
        # stayed and the check reported "row not found" (released Platinize 9
        # for 30 min). The page is open only once the tile is gone; one more
        # tap, then "page did not open".
        for attempt in range(2):
            img, gone = floors._wait_template(screen, sleep, TILES[page], tile_roi, 1.2, want=False)
            if gone:
                break
            if attempt == 0 and img is not None:
                again = floors._found(_gray(img), TILES[page], tile_roi, 0.85)
                if again["found"]:
                    tap(again["cx"], again["cy"])
        else:
            _close_page(screen, tap, sleep)
            return None
    if page == UPGRADES_PAGE:
        # The Upgrades page is ready once its Buy All button is shown; the
        # row scan below scrolls the list itself.
        img, found = floors._wait_template(screen, sleep, UPGRADES_READY_TPL,
                                           UPGRADES_READY_ROI, 1.2)
        if not found:
            _close_page(screen, tap, sleep)
            return None
        return img
    if row_tpl:
        img, _ = floors._wait_template(screen, sleep, row_tpl, ROW_ROI, 1.2)
    else:
        sleep(1.2)
    if page in TABS:
        tap(*TABS[page])
        if row_tpl:
            img, _ = floors._wait_template(screen, sleep, row_tpl, ROW_ROI, 1.0)
        else:
            sleep(1.0)
        return screen()
    return img


def _monument_view(screen, sleep, img, tpl, label_dy=0):
    """The Monuments page keeps its scroll (2026-12-19: after a swipe the
    Build button sat under the tab bar). Scroll until the row's Build button
    is on screen: up (content up) by the overshoot when the row is seen too
    low, down toward the top when it is not seen (the World 3 panel is the
    second one). Returns the last frame (None when a capture failed)."""
    page = "construct_monuments"
    for attempt in range(MONUMENT_SCROLL_TRIES + 1):
        if img is None:
            return None
        row = read_row(img, tpl, page, label_dy)
        if row is not None and row["buy"][1] <= MONUMENT_BUY_MAX_Y:
            return img
        if attempt == MONUMENT_SCROLL_TRIES:
            return img
        if row is not None:
            scroll("up", area=MONUMENT_SCROLL_AREA, distance=max(150, row["buy"][1] - 1000),
                   duration_ms=UPGRADES_SCROLL_MS)
        else:
            scroll("down", area=MONUMENT_SCROLL_AREA, distance=900, duration_ms=UPGRADES_SCROLL_MS)
        sleep(UPGRADES_SCROLL_WAIT_S)
        img = screen()
    return img


def _list_view(screen, sleep, img, tpl, page, label_dy=0):
    """Scroll a LIST_VIEWS page until the target's row is in view: to the top of
    the list, then down its rows. Returns (frame, status): status "" when the row
    is there and the list stands still, "row not found on the page" when the
    rows were searched from the top, else SCAN_INCOMPLETE (the list position
    is unknown, which says nothing about the row)."""
    track, top_y, (row_min, row_max) = LIST_VIEWS[page]

    def row_y(frame):
        row = read_row(frame, tpl, page, label_dy)
        return row["cy"] if row and row_min <= row["cy"] <= row_max else None

    if row_y(img) is not None:
        return img, ""
    at_top, drags = False, 0
    for _ in range(WORKSHOP_TOP_DRAGS + WORKSHOP_SCAN_DRAGS + 1):
        thumb = scrollbar.thumb(img, track)
        if thumb is None:
            return img, SCAN_INCOMPLETE       # covered, or not the list: no drag
        if not at_top and thumb[0] <= top_y:
            at_top, drags = True, 0
        if drags >= (WORKSHOP_SCAN_DRAGS if at_top else WORKSHOP_TOP_DRAGS):
            break
        if at_top:
            scroll("up", area=WORKSHOP_SCROLL_AREA, distance=UPGRADES_SCROLL_DISTANCE,
                   duration_ms=UPGRADES_SCROLL_MS)
        else:
            scroll("down", area=WORKSHOP_SCROLL_AREA, distance=1000, duration_ms=900)
        drags += 1
        sleep(UPGRADES_SCROLL_WAIT_S)
        img = screen()
        if img is None:
            return None, SCAN_INCOMPLETE
        seen = row_y(img)
        for _ in range(UPGRADES_SETTLE_FRAMES if seen is not None else 0):
            # Buy is tapped at this position: the list must have stopped moving.
            sleep(0.2)
            img = screen()
            if img is None:
                return None, SCAN_INCOMPLETE
            now = row_y(img)
            if now is not None and seen is not None and abs(now - seen) <= UPGRADES_SETTLE_PX:
                return img, ""
            seen = now
    return img, "row not found on the page" if at_top else SCAN_INCOMPLETE


def check_page(screen, tap, sleep, log, cfg):
    """Open the page, read (and buy) the row, close it. Returns
    (result, row or None, bought_now)."""
    if cfg.get("page") == UPGRADES_PAGE:
        return check_upgrades_page(screen, tap, sleep, log, cfg)
    page, name, tpl = cfg["page"], cfg["name"], cfg["row_template"]
    img = _open_page(screen, tap, sleep, page, row_tpl=tpl)
    if img is not None and page == "construct_monuments":
        img = _monument_view(screen, sleep, img, tpl, cfg.get("label_dy", 0))
        if img is None:
            _close_page(screen, tap, sleep)       # the page is open: leave it
    if img is None:
        return "page did not open", None, False
    try:
        if page in LIST_VIEWS:
            img, missing = _list_view(screen, sleep, img, tpl, page, cfg.get("label_dy", 0))
            if missing:
                if img is not None:
                    _save_missing(name, img)
                return missing, None, False
        row = read_row(img, tpl, page, cfg.get("label_dy", 0))
        if row is None:
            _save_missing(name, img)
            return "row not found on the page", None, False
        _save_crop(name, img, row["cy"], page)
        _last_page[name] = time.time()
        try:
            needs = read_needs(img, row, page)
            _note_needs(name, needs)
            if not row["lit"] and _needs_missing(cfg):
                # 2027-01-01 16:42: the toast "+2 Item Chests" lay over the amounts.
                sleep(TOAST_RETRY_S)
                again = screen()
                later = read_row(again, tpl, page, cfg.get("label_dy", 0)) if again is not None else None
                if later is not None:
                    _note_needs(name, [new if old is None else old
                                       for old, new in zip(needs, read_needs(again, later, page))])
        except Exception:
            pass      # the amounts are a shortcut; the page check stands without them
        if not row["lit"]:
            return "not affordable yet", row, False
        if not cfg["buy"]:
            return "affordable; buying is off", row, False
        held = purchase_held(cfg)
        if held:
            # Owner 2026-12-19: an earlier target with the same resource goes first.
            return held, row, False
        lay = LAYOUTS[page]
        before = None
        if lay["level"]:
            x1, y1, x2, y2 = lay["level"]
            before = _gray(img)[row["cy"] + y1:row["cy"] + y2, x1:x2].astype(int)
        needs_before = _read_needs_quietly(img, row, page)
        tap(*row["buy"])
        # 2026-12-14: poll for the purchase showing (button dark, or the two-tap
        # arm); the 1.0 s wait is the timeout. Only a positive read of the new
        # state ends it early: an unreadable frame (a dialog, a transition) is
        # no evidence of a purchase, so it keeps waiting to the old duration
        # (review P3-c). The cost boxes are left out for the same reason.
        def _changed(im):
            r = read_row(im, tpl, page, cfg.get("label_dy", 0))
            if r is None:
                return False
            if bool(r["lit"]) != bool(row["lit"]):
                return True
            return buy_armed(im, *row["buy"])
        after_img, _ = poll_frames(screen, _changed, 1.0, sleep=sleep)
        if after_img is not None and buy_armed(after_img, *row["buy"]):
            # Two-tap button (Gild Statue: first tap arms, orange; 21:40 the
            # single tap only armed it).
            tap(*row["buy"])
            sleep(1.5)
            after_img = screen()
        if after_img is None:
            return "no screenshot after Buy", row, False
        after = read_row(after_img, tpl, page, cfg.get("label_dy", 0))
        if after is None and not lay.get("gone_ok", True):
            _save_crop(name + "_after_buy", after_img, 800, page)
            return "Buy tapped, page covered (dialog?)", row, False
        if after is None:
            # A row that is gone counts only when a later fresh frame still cannot
            # see it: one unreadable frame (a dialog, a transition, a redraw) is no
            # evidence of a purchase and was counted as one before (review). The
            # poll above waits for a positive read, so it can end on such a frame.
            later = screen()
            if later is None:
                return "Buy tapped, no frame to confirm the row is gone", row, False
            after_img = later
            after = read_row(after_img, tpl, page, cfg.get("label_dy", 0))
        changed = after is None or not after["lit"]
        if not changed and before is not None:
            x1, y1, x2, y2 = lay["level"]
            now = _gray(after_img)[row["cy"] + y1:row["cy"] + y2, x1:x2].astype(int)
            changed = now.shape == before.shape and float(np.abs(now - before).mean()) > 3.0
        if not changed and before is None and after is not None:
            # No level box (Statues, Research, Monuments): with resources for the
            # next one too, Buy stays lit after a purchase and it went uncounted,
            # so the next check bought again (CodeRabbit, PR #279). The panel
            # then asks for the next level's amounts: a cost read on both frames
            # that differs is the purchase. The "have" side is not compared, it
            # moves while the bot mines.
            changed = _needs_moved(needs_before, _read_needs_quietly(after_img, after, page))
        if not changed:
            return "Buy tapped, no visible change", row, False
        count = _add_bought(name)
        if after is not None:
            # The row shows the next level's costs: no visit is needed to read them.
            try:
                _note_needs(name, read_needs(after_img, after, page))
            except Exception:
                pass
        log(f"[TARGET] bought {name} ({count}/{cfg['final_level']})")
        return "bought", row, True
    finally:
        _close_page(screen, tap, sleep)


def _upgrades_library():
    """The upgrade_rows row-icon library (tracked crops; tests replace this
    to supply a crop for the row named in the step)."""
    from features import upgrade_rows
    return upgrade_rows.Library()


def upgrades_library_has(row):
    """True when the upgrade_rows library has a crop named `row` (the All
    Worlds Upgrade Pickaxe row needs none: it is found by its heading)."""
    return _row_known(_upgrades_library(), row)


def _row_known(library, row):
    from features import upgrade_rows
    row = str(row or "")
    return bool(row) and (row == upgrade_rows.PICKAXE_ROW or library.get(row) is not None)


def _upgrades_row_top(img, library, name, below=None):
    from features import upgrade_rows
    if name == upgrade_rows.PICKAXE_ROW:
        return upgrade_rows.pickaxe_row_top(img)
    crop = library.get(name)
    if crop is None:
        return None
    return upgrade_rows.named_row_top(img, crop, below=below)


def _save_upgrades_crop(name, img, top):
    _write_crop(name, img, top, UPGRADES_CROP)


def _past_the_rows(img):
    """The Upgrades list (its scrollbar shows) is below its last unlocked row."""
    from features import upgrade_rows
    return img is not None and upgrade_rows.scroll_thumb(img) is not None \
        and upgrade_rows.find_heading(img) is None and not upgrade_rows.find_rows(img)


def _seek_upgrades_row(screen, sleep, library, name, cancelled):
    """(frame, top) of the row without a scan, or (None, None). The list keeps
    its place between visits, so the row is often in view already; else drag
    towards where it was last seen (the scrollbar tells both places)."""
    from features import upgrade_rows, upgrades_nav
    for step in range(SEEK_DRAGS + 1):
        img = screen()
        if img is None:
            break
        top = _upgrades_row_top(img, library, name)
        thumb = upgrade_rows.scroll_thumb(img)
        if top is not None and top - 50 >= upgrade_rows.HEADER_BOTTOM:      # its level box shows too
            return img, top
        if thumb is None or name not in _row_thumb or step == SEEK_DRAGS or cancelled():
            break
        distance = int((_row_thumb[name] - thumb[0]) * upgrades_nav.LIST_PX_PER_THUMB_PX)
        if abs(distance) < upgrade_rows.ROW_MIN_H:
            break                 # there, and the row is not
        scroll("up" if distance > 0 else "down", area=upgrades_nav.SCROLL_AREA,
               distance=min(1000, abs(distance)), duration_ms=upgrades_nav.TOP_SWIPE_MS)
        sleep(0.6)
    return None, None


def _scan_upgrades_row(screen, sleep, library, name, cancelled=None):
    """Scroll the Upgrades list to its top / World 2 heading, then down the
    list until the row `name` is matched by its library icon crop. Returns
    (frame, top, status) with status "found", "row not found on the page",
    "scan incomplete" (no frame, top unconfirmed, heading never seen or the
    list end not reached) or "cancelled". Only a scan that confirmed the list
    top, saw the World 2 heading and reached the end of the rows counts as
    "row not found on the page". Rows unlock from the top down by player level,
    so a frame below the heading without an unlocked row is their end; before
    2026-12-28 the scan went on through the blank tail (11 swipes, ~18 s)."""
    from features import upgrade_rows, upgrades_nav
    cancelled = cancelled or (lambda: False)
    if cancelled():
        return None, None, "cancelled"
    img, top = _seek_upgrades_row(screen, sleep, library, name, cancelled)
    if top is not None:
        return img, top, "found"
    if cancelled():
        return None, None, "cancelled"
    ok, why = upgrades_nav.to_top(screen, scroll, sleep, cancelled=cancelled, detailed=True,
                                  stop_at_heading=name != upgrade_rows.PICKAXE_ROW)
    if not ok:
        return None, None, ("cancelled" if why == "cancelled" else SCAN_INCOMPLETE)
    previous, still, have_heading = None, 0, False
    for i in range(UPGRADES_SCAN_FRAMES):
        if cancelled():
            return None, None, "cancelled"
        img = screen()
        if img is None:
            return None, None, SCAN_INCOMPLETE
        heading = upgrade_rows.find_heading(img)
        below = None
        if heading is not None:
            have_heading = True
            below = heading
        if name == upgrade_rows.PICKAXE_ROW:
            # Above World 1: the first frame after the list top shows it.
            top = _upgrades_row_top(img, library, name)
            if top is not None:
                return img, top, "found"
        elif have_heading:
            top = _upgrades_row_top(img, library, name, below=below)
            if top is not None:
                return img, top, "found"
        if have_heading and _past_the_rows(img):
            sleep(0.3)           # one frame can be a transition: look again, no swipe
            if _past_the_rows(screen()):
                return None, None, "row not found on the page"
        if i + 1 >= UPGRADES_SCAN_FRAMES:
            return None, None, SCAN_INCOMPLETE
        if previous is not None and upgrades_nav.same_list_view(img, previous):
            still += 1
            if still >= 2:
                return (None, None, "row not found on the page" if have_heading
                        else SCAN_INCOMPLETE)
        else:
            still = 0
        previous = img
        if cancelled():
            return None, None, "cancelled"
        scroll("up", area=upgrades_nav.SCROLL_AREA, distance=UPGRADES_SCROLL_DISTANCE,
               duration_ms=UPGRADES_SCROLL_MS)
        sleep(UPGRADES_SCROLL_WAIT_S)
    return None, None, SCAN_INCOMPLETE


def _fmt_amount(value):
    """Amount the way the game and the dashboard (fmtGame) write it: engineering
    notation, exponent a multiple of 3, three digits: 9.90e9, 685e9, 13.6e12, 79275."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "?"
    if not math.isfinite(number):
        return "?"
    if abs(number) < 1e5:
        return str(round(number))
    exp = math.floor(math.log10(abs(number)) / 3) * 3
    mantissa = _three_digits(number / 10 ** exp)
    if abs(mantissa) >= 1000:                           # 999.6e3 rounds up to 1.00e6
        exp += 3
        mantissa = _three_digits(number / 10 ** exp)
    return f"{mantissa:.{2 - mantissa.adjusted()}f}e{exp}"


def _three_digits(value):
    """Three significant digits, a tie rounded away from zero as JavaScript's
    toPrecision does (1.125 -> 1.13; Python's own formatting gives 1.12)."""
    exact = Decimal(value)
    return exact.quantize(Decimal(1).scaleb(exact.adjusted() - 2), rounding=ROUND_HALF_UP)


def _cost_met(have, need):
    """True met, False short, None when either side did not read."""
    if have is None or need is None:
        return None
    try:
        return float(have) >= float(need)
    except (TypeError, ValueError):
        return None


def _cost_phrase(label, have, need, met):
    if met is True:
        return f"{label} {_fmt_amount(have)}/{_fmt_amount(need)} ok"
    if met is False:
        return f"{label} short {_fmt_amount(have)}/{_fmt_amount(need)}"
    return f"{label} {_fmt_amount(have)}/{_fmt_amount(need)} unread"


def upgrades_progress_line(cfg, info, suffix=""):
    """`[TARGET] name: 13/20, Rafflenium 9.9e9/2.39e9 ok, gold 1.2e12/6.85e11 ok -> bought 14`."""
    level = info.get("level")
    bar = info.get("bar") or (cfg["costs"][0] if cfg["costs"] else "bar")
    level_text = "?" if level is None else str(level)
    parts = [f"{level_text}/{cfg['level']}",
             _cost_phrase(bar, info.get("bar_have"), info.get("bar_need"), info.get("bar_met")),
             _cost_phrase("gold", info.get("gold_have"), info.get("gold_need"), info.get("gold_met"))]
    return f"[TARGET] {cfg['name']}: {', '.join(parts)}{suffix}"


def _read_upgrade(frame, top, cfg, log):
    """What the row at `top` shows (level, cap, both costs) as the `info` of
    check_upgrades_page; the amounts are kept for the checks between visits."""
    from features import upgrade_rows
    name, row = cfg["name"], str(cfg.get("row") or "")
    _save_upgrades_crop(name, frame, top)
    level, cap = upgrade_rows.level_cap_at(frame, top)
    cost = (upgrade_rows.pickaxe_cost_at(frame, top) if row == upgrade_rows.PICKAXE_ROW
            else upgrade_rows.cost_at(frame, top))
    try:
        gold_have = read_gold(frame)
    except Exception:
        gold_have = None
    bar_have, bar_need = cost.get("bar_have"), cost.get("bar_need")
    gold_need = cost.get("gold_need")
    bar_met = _cost_met(bar_have, bar_need)
    # The Upgrade Pickaxe row has no gold cost (gold_need 0).
    gold_met = True if gold_need == 0 else _cost_met(gold_have, gold_need)
    bar = cfg["costs"][0] if cfg["costs"] else ""
    if row == upgrade_rows.PICKAXE_ROW:
        seen = upgrade_rows.pickaxe_cost_bar(frame, top)
        if seen:
            if seen != bar:
                log(f"[TARGET] {name}: the row costs {seen} now (was {bar or 'unknown'})")
            bar = seen
            cfg["costs"] = [seen]        # this run farms the bar on the row
            _note_read_bar(name, seen, level)
        else:
            # An unread icon (crq, PR #135): only a read at this level still
            # names the cost; otherwise the bar is unknown and nothing is
            # farmed on an old guess ("bar cost unread" unless already met).
            bar = (read_bar(name, level) if level is not None else None) or ""
            if not bar and bar_met is not True:
                bar_met = None
    info = {"top": top, "level": level, "cap": cap, "bar": bar,
            "bar_have": bar_have, "bar_need": bar_need,
            "gold_have": gold_have, "gold_need": gold_need,
            "bar_met": bar_met, "gold_met": gold_met,
            "unmet": [] if bar_met is True else ([bar] if bar else []),
            "new_level": None}
    if level is not None and bar_need:
        _last_page[cfg["name"]] = time.time()
        _note_upgrade_needs(cfg["name"], level, bar_need, gold_need)
    return info


def _no_buy(cfg, info, allow_buy):
    """Why the row's Buy is not tapped, or ""."""
    if info["level"] is None:
        return "level unread"
    if cfg["level"] > 0 and info["level"] >= cfg["level"]:
        return "level reached"
    if info["bar_met"] is not True:
        return "bar short" if info["bar_met"] is False else "bar cost unread"
    if info["gold_met"] is not True:
        return "gold short" if info["gold_met"] is False else "gold cost unread"
    if not (allow_buy and cfg["buy"]):
        return "costs met"
    return purchase_held(cfg)     # owner 2026-12-19: an earlier target with the same resource goes first


def _buy_upgrade(screen, tap, sleep, log, cfg, library, info, cancelled):
    """Tap the row's own Buy once and confirm the level rose. Returns (result,
    new level or None, frame, row top); no top when the row is gone (maxed)."""
    from features import upgrade_rows
    name, row, wanted = cfg["name"], str(cfg.get("row") or ""), cfg["level"]
    top, level, cap, bar, gold_need = (info[k] for k in ("top", "level", "cap", "bar", "gold_need"))
    # The row must be still: re-find it on fresh frames until its top
    # repeats (2026-12-16: the tap came ~1 s after a 600 ms fling).
    settled = False
    for _ in range(UPGRADES_SETTLE_FRAMES):
        if cancelled():
            return "cancelled", None, None, None
        sleep(0.3)
        again = screen()
        if again is None:
            continue
        t2 = _upgrades_row_top(again, library, row)
        if t2 is None:
            continue
        if abs(t2 - top) <= UPGRADES_SETTLE_PX:
            top, settled = t2, True
            break
        top = t2
    info["top"] = top
    if not settled:
        return "row not still before Buy (no tap)", None, None, None
    if cancelled():
        return "cancelled", None, None, None
    bx, bdy = UPGRADES_BUY_OFFSET
    info["tap"] = (bx, top + bdy)
    log(f"[TARGET] {name}: Buy tap at ({bx},{top + bdy}) on level {level}")
    tap(bx, top + bdy)
    # The tap may have spent the bar and the gold: no reader (purchase_held
    # included) may share a balance read before it (CodeRabbit, PR #122).
    from features import game_data
    game_data.invalidate(game_data.tabs_for([bar]) if bar else [])
    if gold_need:
        game_data.forget_hud("gold")

    def after_read(im):
        if im is None:
            return None
        t = _upgrades_row_top(im, library, row)
        if t is None:
            return "gone"
        lv, _ = upgrade_rows.level_cap_at(im, t)
        # One tap buys one level. A bigger jump is a misread: on 2026-12-29 the
        # flash after a buy turned "23/50" into 29, and the target stopped at 23.
        return lv if lv == level + 1 else None

    # Wait the whole window for a level rise: right after a buy the row
    # is briefly not found (2026-12-16 11:20:50 live: "row gone" ~1 s
    # after the tap, yet the recheck read 16/17), so a missing row is
    # "not yet", never an early answer.
    after, _ = poll_frames(screen, lambda im: isinstance(after_read(im), int),
                           UPGRADES_BUY_WAIT_S, sleep=sleep)
    if after is None:
        return "no screenshot after Buy", None, None, None
    seen = after_read(after)
    new_level = None
    if isinstance(seen, int):
        new_level = seen
    elif seen == "gone":
        # One unreadable frame (a dialog or transition) is no evidence of
        # a purchase: a later fresh frame must still miss the row.
        later = screen()
        if later is None:
            _save_after_buy(name, after)
            return "Buy tapped, no frame to confirm the row is gone", None, None, None
        again = after_read(later)
        if again == "gone":
            # Only a maxed row is hidden: the wanted level must be the
            # row's cap (read now, or the known cap), not below it.
            row_cap = _row_cap(cfg, cap)
            if wanted > 0 and level >= wanted - 1 and row_cap and wanted >= row_cap:
                new_level = wanted
            else:
                _save_after_buy(name, later)
                return "Buy tapped, row gone (not confirmed)", None, None, None
        elif isinstance(again, int):
            new_level = again
        else:
            _save_after_buy(name, later)
            return "Buy tapped, no visible change", None, None, None
    else:
        _save_after_buy(name, after)
        return "Buy tapped, no visible change", None, None, None
    if isinstance(seen, int):
        return "bought", new_level, after, _upgrades_row_top(after, library, row)
    return "bought", new_level, later, _upgrades_row_top(later, library, row)


def check_upgrades_page(screen, tap, sleep, log, cfg, allow_buy=True, cancelled=None):
    """Page `upgrades` check: open Upgrades, scroll to the World 2 heading
    and find the row by its library crop. Read the level and both cost
    lines. When both are met, tap the row's own Buy once (never Buy All),
    re-read the level on a fresh frame, confirm only when it rose (or the
    row went hidden at max), and save the row crop. Returns
    (result, info or None, bought_now). `cancelled` stops scans and the Buy
    tap before any further input."""
    from features import upgrade_rows
    cancelled = cancelled or (lambda: False)
    if cancelled():
        return "cancelled", None, False
    name = cfg["name"]
    row = str(cfg.get("row") or "")
    wanted = cfg["level"]
    library = _upgrades_library()
    if not _row_known(library, row):
        return "row icon missing from the library", None, False
    img = _open_page(screen, tap, sleep, UPGRADES_PAGE)
    if img is None:
        return "page did not open", None, False
    try:
        if cancelled():
            return "cancelled", None, False
        frame, top, status = _scan_upgrades_row(screen, sleep, library, row,
                                                cancelled=cancelled)
        if status == "cancelled":
            return "cancelled", None, False
        if status != "found" or frame is None or top is None:
            return (status if status != "found" else SCAN_INCOMPLETE), None, False
        thumb = upgrade_rows.scroll_thumb(frame)
        if thumb is not None:
            _row_thumb[row] = thumb[0]
        first, bought = None, None
        # Every level the stock covers is bought in this visit (2026-12-28: one
        # level per visit, and one more visit to read the next level's costs).
        for _ in range(UPGRADES_BUYS_PER_VISIT):
            info = _read_upgrade(frame, top, cfg, log)
            if bought is not None and info["level"] != bought:
                break                 # not the next level's costs: the next look reads them
            if first is None:
                first = info
            else:
                first.update({k: info[k] for k in ("bar", "unmet")}, next_read=info["bar_met"] is not None)
            why = _no_buy(cfg, info, allow_buy)
            if why:
                if bought is None:
                    return why, info, False
                break
            first["next_read"] = False      # the costs read so far end with this tap
            result, level, frame, top = _buy_upgrade(screen, tap, sleep, log, cfg, library, info, cancelled)
            if level is None:
                if bought is None:
                    return result, info, False
                log(f"[TARGET] {name}: {result} (after level {bought})")
                break
            bought = first["new_level"] = level
            if top is None or level >= wanted:
                break
        return "bought", first, True
    finally:
        _close_page(screen, tap, sleep)


def _read_charges(img):
    gray = _gray(img)
    if not floors._found(gray, floors.EXP_BOMB, floors.BOMB_ROI, 0.85)["found"]:
        return
    for n in ("plenty", "transmuter"):
        c = floor_slot._bomb_count(img, n)
        if c is not None:
            _charges[n] = c


def move_to(screen, tap, sleep, floor):
    """Put the miner on `floor` through the floor panel; checks the green
    (current) button first. Returns a short result."""
    img = floors._open_panel(screen, tap, sleep)
    if img is None:
        return "floor panel did not open"
    from game.zones import world_of, world_offset
    world = world_of(floor)
    tap(*floor_panel.WORLD_TABS[world - 1])
    # 2026-12-14: poll for the tab's floor buttons (0.8 s in all before). The
    # requested world must be the selected tab: on the transition the other
    # world's buttons are still drawn, and panel_current_floor then reads a
    # floor of that world (review).
    img, _ = poll_frames(screen, lambda im: floor_panel.panel_world(im) == world and floor_panel.world_has_floors(im),
                         0.8, sleep=sleep)
    current = floor_panel.panel_current_floor(img) if img is not None else None
    if current is not None:
        floors._note_panel(img)
    if current == floor:
        tap(*floors.PANEL_CLOSE)
        poll_frames(screen, lambda im: floors.on_mine(_gray(im)), 0.5, sleep=sleep)
        return f"on floor {floor}"
    tap(*floor_panel.floor_button(floor - world_offset(world)))
    poll_frames(screen, lambda im: floors.on_mine(_gray(im)), 1.5, sleep=sleep)
    floors._note_move(floor)
    return f"moved to floor {floor} (was {current})"


def _farm_status(floor):
    """"farming floor 85" only while the miner is not known to be elsewhere:
    `target_floor` is the wanted floor, set before the actuator moves there
    (live 2026-12-27 15:58:03: "farming floor 85" with the miner on 73)."""
    current = getattr(state, "current_floor", None)
    if current is not None and int(current) != int(floor):
        return f"waiting to move to floor {floor} (miner on {current})"
    return f"farming floor {floor}"


def note_farmed(floor):
    """Phase 4b: the floor actuator reached the target's floor.

    `_farm_floor` is the reached mark (a prestige clears it) and `target_floor`
    the wanted floor the claim reads. Only this function turns the wanted floor
    into the reached mark, so a failed move cannot make the target think it is
    already there.
    """
    global _farm_floor
    _farm_floor = int(floor)
    state.target_floor = int(floor)
    _set_saved("_farm_floor", int(floor))
    if getattr(state, "target_hold", ""):
        _set_saved("_challenge_started", state.target_hold)


def challenge_tick(screen, tap, sleep, log, cfg, yielded=""):
    """A challenge that counts mined ore (page "challenge", owner 2026-12-09:
    "Mine 666e6 Demonite Ore"; "a targeted upgrade that happens to be on
    another page"). Farms the best floor of the `costs` ore with Plenty on
    auto-fire (`state.target_ore`) and holds prestige meanwhile - but only
    while Plenty has charges (owner 2026-12-09 09:40: "staying on this floor
    only when there are plenty charges"): it starts at `min_charges` Plenty
    and lets go at 0, so the normal cycle (climb, stars, prestige) runs while
    Plenty recharges. Done when the yellow dot shows on the menu button after
    the first farming (features/challenges.py; the challenge_ready watcher
    then collects it); saved like a purchase."""
    global _armed, _farm_floor, _last_check
    from features import challenges
    name = cfg["name"]
    started_key = "_challenge_started"
    img = screen()
    if img is None:
        return "no screenshot"
    if not floors.on_mine(_gray(img)):
        return "skip (mine HUD not visible)"
    if _load().get(started_key) == name and challenges.dot_pixels(img) >= challenges.DOT_MIN_PX:
        count = _add_bought(name)
        log(f"[TARGET] {name}: challenge complete (yellow dot on the menu button) ({count}/{cfg['final_level']})")
        _set_saved(started_key, None)
        release(log, f"{name} done")
        return "challenge complete"
    _charges.pop("plenty", None)
    _read_charges(img)
    if "plenty" not in _charges:
        sleep(0.5)       # animated bomb icons: re-read once on a fresh frame
        again = screen()
        if again is not None:
            _read_charges(again)
    plenty = _charges.get("plenty")
    start = int(cfg.get("min_charges") or 0)
    # CodeRabbit F10: "active" is the challenge's own state, not the floor
    # hold: a challenge that gave its floor to a star buff (yield_floor keeps
    # _armed) is still active; only an arm saved before a restart is not.
    farming = bool(getattr(state, "target_hold", "") == name) or (bool(_armed) and _armed_saved() == name)
    if not farming and _armed_saved() == name:
        # Armed before a restart (or by the first version, which saved no start
        # mark): it has farmed, and the saved hold must not keep prestige held
        # while Plenty recharges.
        _set_saved(started_key, name)
        if plenty is not None and plenty < start:
            release(None)
    if farming and plenty == 0:
        log(f"[TARGET] {name}: Plenty empty -> leaving the farm floor, prestige free until {start} charges")
        release(log, f"{name}: Plenty empty")
        return f"paused: Plenty empty (back at {start})"
    if not farming:
        if plenty is None:
            return f"waiting for Plenty (count unread; start at {start})"
        if plenty < start:
            return f"waiting for Plenty ({plenty}/{start})"
        if yielded:
            return f"not starting ({yielded})"
        log(f"[TARGET] {name}: armed (challenge, Plenty {plenty}); prestige held while Plenty lasts")
        _last_check = 0.0
        _farm_floor = None
    _armed = True
    _set_armed_saved(name)
    if yielded:
        # Completion and Plenty exhaustion above still apply; the floor waits.
        if getattr(state, "target_hold", "") == name:
            yield_floor(log, f"{name}: {yielded} -> star floors first")
        return f"yielding the floor ({yielded}; still armed)"
    state.target_hold = name
    state.target_saves_gems = False
    state.target_ore = True
    ores = list(cfg["costs"])
    floor = ore_map.best_floor(ores)
    if floor is None:
        return f"armed; no floor known for {ores}"
    if floors.S._max_floor is None:
        # After a restart: the run's deepest floor survives in econ (2026-12-18:
        # the floor 61 challenge waited to "climb" while star following parked
        # the miner on floor 41, so it never got there).
        try:
            floors.sync_max_floor(log)
        except Exception:
            pass
    reached = max(floors.S._max_floor or 0, int(_load().get("_farm_floor") or 0))
    if reached < floor:
        state.target_floor = None
        clear_claim()          # floor Auto must be free to climb
        return f"armed; climbing (deepest floor {floors.S._max_floor}, farm floor {floor} for {ores} not reached)"
    if floor != getattr(state, "target_floor", None):
        _last_check = time.time()
        state.target_floor = floor
        publish_claim(floor, name)
        log(f"[TARGET] {name}: wants floor {floor} for {ores} (moved by the floor actuator)")
        return f"floor {floor} for {ores} requested"
    return f"{_farm_status(floor)} for {ores} (challenge, Plenty {plenty})"


def _note_cap(name, cap):
    """Keep the highest cap read for target `name` this run (memory only)."""
    try:
        cap = int(cap)
    except (TypeError, ValueError):
        return
    if cap > _caps.get(name, 0):
        _caps[name] = cap


def _row_cap(cfg, cap=None):
    """The row's cap: the highest of this read cap, the highest read this run
    and upgrade_rows.KNOWN_CAPS; None when unknown."""
    from features import upgrade_rows
    read = _caps.get(cfg["name"])
    known = upgrade_rows.KNOWN_CAPS.get(str(cfg.get("row") or ""))
    caps = [c for c in (cap, read, known) if c]
    return max(caps) if caps else None


def _hidden_maxed(cfg, wanted=None):
    """True when the row is absent, was last read at level - 1 or above, and
    the wanted level is the row's cap: the game hides only a MAXED row. A
    target below the cap (owner: Triple Contract Chance 15 of 20) never
    counts a missing row as done; a missed scan must not finish it."""
    wanted = cfg["level"] if wanted is None else int(wanted)
    level = level_read(cfg["name"])
    cap = _row_cap(cfg)
    return wanted > 0 and level is not None and level >= wanted - 1 \
        and cap is not None and wanted >= cap


def mine_shows(screen, sleep):
    """Whether the mine is on screen, or comes back within MINE_WAIT_S."""
    _, shown = poll_frames(screen, lambda im: floors.on_mine(_gray(im)), MINE_WAIT_S, sleep=sleep, check_first=True)
    return shown


def _arm_gate(screen, sleep, log, cfg):
    """The checks both ticks make before they act: "" to go on (`_armed` says
    whether the target is armed already), else why this tick stops here."""
    global _armed, _last_check
    name = cfg["name"]
    img = screen()
    if img is None:
        return "no screenshot"
    if not floors.on_mine(_gray(img)):
        return "skip (mine HUD not visible)"
    _charges.pop("plenty", None)
    _charges.pop("transmuter", None)
    _read_charges(img)
    for _ in range(2):
        # The bomb icons are animated and their art sometimes covers the first
        # digit (2026-12-04: Plenty 1238 read as None, so only the Transmuter
        # counted: 984/1700 instead of 2225). Re-read on fresh frames.
        if all(n in _charges for n in ("plenty", "transmuter")):
            break
        sleep(0.5)
        again = screen()
        if again is None:
            break
        _read_charges(again)
    if not _armed and _armed_saved() == name:
        _armed = True
        _last_check = 0.0
        log(f"[TARGET] {name}: still armed from before the restart; prestige held")
    if _armed:
        return ""
    left = int(_blocked_until.get(name, 0.0) - time.time())
    if left > 0:
        # 2026-12-04: a short veins cost released the hold, and the next tick
        # re-armed and reopened Construct every ~70 s. Wait for the next check.
        return f"waiting (next look in {left} s)"
    if cfg.get("arm_floor"):
        deepest = floors.S._max_floor
        if deepest is None:
            try:
                deepest = floors.sync_max_floor(log)
            except Exception:
                deepest = None
        if (deepest or 0) < int(cfg["arm_floor"]):
            return f"waiting for deepest floor {cfg['arm_floor']} (deepest {deepest or 0})"
    unread = [n for n in ("plenty", "transmuter") if n not in _charges]
    if unread and cfg["min_charges"]:
        return f"waiting for bomb charges (not read yet: {', '.join(unread)})"
    if _bank() < cfg["min_charges"] and name not in _vein_farm:
        # (A target farming its veins needs no Plenty/Transmuter bank.)
        return f"waiting for bomb charges ({_bank()}/{cfg['min_charges']})"
    return ""


def _bank():
    return sum(_charges.get(n) or 0 for n in ("plenty", "transmuter"))


def _arm(name, log):
    global _armed, _last_check
    _armed = True
    _last_check = 0.0
    _set_armed_saved(name)
    log(f"[TARGET] {name}: armed (Plenty+Transmuter {_bank()}); prestige held")


def _page_failed(name, result, cfg, log):
    """A page check without a row. A page that did not open (or a scan that
    did not finish) says nothing about the row, so the hold is kept and the
    next look is a minute away, PAGE_OPEN_TRIES times (owner 2026-12-19;
    2026-12-20 09:28 and 09:45 both World 3 targets were released for it).
    Anything else releases: 2026-12-04 21:48 a missed row left the target
    armed, so it went farming and held the floor until the next good check."""
    global _last_check
    if result == "cancelled":          # an urgent workflow took over: look again next time
        _last_check = 0.0
        return result
    transient = result in ("page did not open", SCAN_INCOMPLETE)
    if transient and _open_fails.get(name, 0) + 1 < PAGE_OPEN_TRIES:
        _open_fails[name] = _open_fails.get(name, 0) + 1
        _last_check = time.time() - cfg["check_every_s"] + OFF_MINE_RETRY_S
        log(f"[TARGET] {name}: {result} ({_open_fails[name]}/{PAGE_OPEN_TRIES}); "
            f"still armed, again in {int(OFF_MINE_RETRY_S)} s")
        return result
    _open_fails.pop(name, None)
    missing = result == "row not found on the page"
    log(f"[TARGET] {name}: " + ("row not found (maxed, locked, hidden or the template is wrong)" if missing
                                else f"page check failed ({result})"))
    release(log, f"{name}: page check failed ({result})")
    # 2026-12-07: in World 3 the Statues tab only says "Build World 3 Monument
    # To Unlock"; the row cannot appear, so do not reopen it every few minutes.
    _blocked_until[name] = time.time() + (max(cfg["check_every_s"], MISSING_ROW_BACKOFF_S) if missing
                                          else cfg["check_every_s"])
    return result


def _stop_collecting(cfg, log, why):
    """Nothing left to farm: free the hold for the next target and only look
    from now on (owner 2026-12-19: with only gems short, farming the last bar
    again is wasted)."""
    name = cfg["name"]
    log(f"[TARGET] {name}: {why} -> released; buy-only looks, the next target farms")
    release(None)
    _collected.add(name)
    _buy_only_next[name] = time.time() + cfg["check_every_s"]
    return f"collected ({why})"


def _bar_floor(cfg, bars):
    """The floor to farm `bars` on: the target's own `farm_floor` while one of
    them drops there, else the best one. The Upgrade Pickaxe changes its bar
    every few levels (2027-01-01: floor 96, set for Manhattite and Rationium,
    has no Vaporium)."""
    pinned = cfg.get("farm_floor")
    if pinned and (not any(ore_map.known(b) for b in bars)
                   or any(pinned == floor for b in bars for floor, _share in ore_map.floors_for(b))):
        return pinned
    return ore_map.best_floor(bars)


def _go_farm(screen, tap, sleep, log, cfg, floor, wanted, veins=""):
    """Claim the farm floor (the floor actuator moves there), or keep climbing
    while it is not reached yet."""
    if veins and floors.S._max_floor is None:
        # After a restart: the saved farm floor may be a star floor, shallower
        # than the zone's own farm floor, so it does not show that one was reached.
        floors.sync_max_floor(log)
    # The saved farm floor was reached in this run (a prestige clears it);
    # after a restart _max_floor is unknown until the floor panel is read.
    reached = max(floors.S._max_floor or 0, int(_load().get("_farm_floor") or 0))
    if floor is not None and reached < floor and floors.S._world1_done \
            and time.time() - floors.S._floor_checked >= 60:
        # The auto-fire step stops reading the deepest floor after World 1;
        # a World 2 farm floor needs it (the panel opens on the current world).
        floors._read_max_floor(screen, tap, sleep, log)
        reached = floors.S._max_floor or 0
    name = cfg["name"]
    if floor is None or reached < floor:
        if cfg.get("skip_unreached"):
            # Owner 2026-12-22 (Upgrade Pickaxe "for any open floor"): the next
            # target farms meanwhile (waiting_nonbar frees the queue).
            release(log, f"{name}: farm floor for {wanted} not open")
            _blocked_until[name] = time.time() + cfg["check_every_s"]
            return f"skipped: farm floor for {wanted} not open (deepest floor {floors.S._max_floor})"
        state.target_floor = None
        state.target_veins = ""
        clear_claim()          # floor Auto must be free to climb
        return f"armed; climbing (deepest floor {floors.S._max_floor}, farm floor for {wanted} not reached)"
    star = vein_star_floor(veins, reached)
    if star is not None:
        floor, wanted = star, [f"{veins} veins (star floor)"]
    state.target_veins = veins
    if floor != getattr(state, "target_floor", None):
        state.target_floor = floor
        publish_claim(floor, name)
        log(f"[TARGET] {name}: wants floor {floor} for {wanted} (moved by the floor actuator)")
        return f"floor {floor} for {wanted} requested"
    return f"{_farm_status(floor)} for {wanted}"


def upgrades_tick(screen, tap, sleep, log, cfg, cancelled=None):
    """A run upgrade on the Upgrades page (owner 2026-12-16): progress is the
    level read from the page, done at `level` (or the row hidden after
    `level - 1` at its cap). Every check reads the level and both numeric cost
    lines: bar short farms, gold short stays on the farm floor, both met taps
    the row's own Buy once and confirms the level rose on a fresh frame."""
    global _last_check, _unmet
    from features import upgrade_rows
    name, wanted, row = cfg["name"], cfg["level"], str(cfg.get("row") or "")
    bar = cfg["costs"][0] if cfg["costs"] else ""
    if not upgrades_library_has(row):
        now = time.time()
        if now >= _missing_lib_until.get(name, 0.0):
            log(f"[TARGET] {name}: row icon {row} is not in the upgrade row library "
                f"({upgrade_rows.ICON_DIR}); waiting {int(MISSING_ROW_BACKOFF_S)} s, never arming until it is added")
            _missing_lib_until[name] = now + MISSING_ROW_BACKOFF_S
        if getattr(state, "target_hold", "") == name or _armed_saved() == name:
            release(log, f"{name}: row icon missing from the library")
        return f"waiting for the row icon {row} in the upgrade row library"
    why = _arm_gate(screen, sleep, log, cfg)
    if why:
        return why

    def maxed(result):
        """The row vanished because its last level was bought."""
        if result != "row not found on the page" or not _hidden_maxed(cfg, wanted):
            return ""
        log(f"[TARGET] {name}: row hidden after level {level_read(name)}; maxed at {wanted} -> done")
        _note_level(name, wanted)
        release(log, f"{name} done")
        apply_on_done(cfg, log)
        return f"done ({name})"

    visit = None
    if not _armed:
        # Arming needs the row present/unlocked: known from the data, else read
        # on the page. That one visit also buys (before 2026-12-28 the page was
        # opened to arm and then again to buy).
        shortcut = _upgrades_data_check(screen, tap, sleep, log, cfg, cancelled)
        visit = result, info, bought_now = (*shortcut, False) if shortcut is not None else \
            check_upgrades_page(screen, tap, sleep, log, cfg, cancelled=cancelled)
        if info is not None:
            _note_info(name, info)
        if info is None or result in ("level unread", "bar cost unread"):
            done = maxed(result)
            if done:
                return done
            log(f"[TARGET] {name}: {result}; not arming")
            if result != "cancelled":
                _blocked_until[name] = time.time() + (MISSING_ROW_BACKOFF_S if result == "row not found on the page"
                                                      else cfg["check_every_s"])
            return result
        if target_done(cfg):
            log(upgrades_progress_line(cfg, info, f" -> bought {info['new_level']}" if bought_now
                                       else f" -> level {wanted} reached"))
            apply_on_done(cfg, log)
            return f"done ({name})"
        _arm(name, log)
    state.target_hold = name
    state.target_saves_gems = False
    state.target_ore = False
    bought_level = None
    if _check_due(cfg):
        _last_check = time.time()
        if visit is None:
            shortcut = _upgrades_data_check(screen, tap, sleep, log, cfg, cancelled)
            visit = (*shortcut, False) if shortcut is not None else \
                check_upgrades_page(screen, tap, sleep, log, cfg, cancelled=cancelled)
        result, info, bought_now = visit
        if info is None or result in ("level unread", "bar cost unread"):
            if info is not None:
                _note_info(name, info)
            return maxed(result) or _page_failed(name, result, cfg, log)
        _open_fails.pop(name, None)
        _note_info(name, info)
        bought_level = info.get("new_level") if bought_now else None
        suffix = ""
        if result == "level reached":
            suffix = f" -> level {wanted} reached"
        elif bought_level is not None:
            suffix = f" -> bought {bought_level}"
        elif result not in ("bar short", "gold short", "costs met"):
            # 2026-12-16: a failed Buy logged no reason; say which path ran.
            suffix = f" -> {result}"
        if info.get("source") == "data":
            suffix += " (from the data; page closed)"
        log(upgrades_progress_line(cfg, info, suffix))
        if target_done(cfg):
            release(log, f"{name} done")
            apply_on_done(cfg, log)
            return f"done ({name})"
        if result == "costs met" or (not cfg["buy"] and info.get("bar_met") is True):
            # (Collect only never pays the gold, so a short gold is no reason to stay.)
            return _stop_collecting(cfg, log, "buying is off")
        if (bought_now and not info.get("next_read")) or str(result).startswith(("Buy tapped", "no screenshot after Buy", "row not still")):
            # A tap whose rise was not seen may still have bought: look again soon.
            _last_check = time.time() - cfg["check_every_s"] + RECHECK_AFTER_BUY_S
        bar = info.get("bar") or bar         # the Upgrade Pickaxe row's icon read
        _unmet = info.get("unmet", [bar] if bar else [])
    if _unmet is None:
        _unmet = [bar] if bar else []
    wanted_bars = _unmet or ([bar] if bar else [])
    result = _go_farm(screen, tap, sleep, log, cfg, _bar_floor(cfg, wanted_bars), wanted_bars)
    if bought_level is not None and result.startswith("farming"):
        return f"bought {bought_level} ({level_read(name)}/{wanted})"
    return result


def _nothing_to_farm(cfg, met):
    """Why there is nothing left to farm ("" when there is): every bar and
    vein cost is met, and only gems or the OK to buy are missing."""
    if pick_resource(cfg, met) is not None:
        return ""
    gems = gem_boxes(cfg)
    if any(m is False for i, m in enumerate(met) if i not in gems):
        return ""             # a short cost the farm cannot fix (vein zone without floors)
    if not cfg["buy"]:
        return "buying is off"
    return "only gems short" if any((met[i] if i < len(met) else None) is not True for i in gems) else ""


def _collected_tick(screen, tap, sleep, log, cfg, cancelled=None):
    """A look of a target with nothing left to farm: buy_only_tick (shared
    data, the page when needed, a lit Buy is tapped). When the look shows a
    farmable cost short again (bars spent elsewhere, or lost to a prestige),
    the wait ends and the next tick arms the target as usual."""
    name = cfg["name"]
    result = buy_only_tick(screen, tap, sleep, log, cfg, cancelled)
    if target_done(cfg):
        _collected.discard(name)
        return result
    met = _last_met.pop(name, None)
    if met is not None and pick_resource(cfg, met) is not None:
        _collected.discard(name)
        log(f"[TARGET] {name}: a farmable cost is short again -> armed at the next look")
    return f"collected ({result})"


def tick(screen, tap, sleep, log, cfg, cancelled=None):
    """One check; returns a short result."""
    global _last_check, _unmet, _pick
    cancelled = cancelled or (lambda: False)
    name = cfg["name"]
    if target_done(cfg):
        _vein_short.pop(name, None)
        _vein_farm.pop(name, None)
        _collected.discard(name)
        if getattr(state, "target_hold", "") == name or _armed_saved() == name:
            release(log, f"{name} done")   # only this target's own hold
        apply_on_done(cfg, log)
        return f"done ({name})"
    if not cfg["farm"]:
        return buy_only_tick(screen, tap, sleep, log, cfg, cancelled)
    if name in _collected and _armed_saved() != name and getattr(state, "target_hold", "") != name:
        # Only the buy-only look, also while another target is armed (CodeRabbit,
        # PR #121): the full tick would release or replace that target's hold.
        return _collected_tick(screen, tap, sleep, log, cfg, cancelled)
    why = floors.target_yield()
    if cfg["page"] == CHALLENGE_PAGE:
        # CodeRabbit F9: the yield is decided first, so a challenge tick cannot
        # take the floor back while the star buff runs.
        return challenge_tick(screen, tap, sleep, log, cfg, yielded=why)
    if why:
        # Owner 2026-12-12: the star buff, and the Veinmorpher in excess in
        # delve_stars, go first (star floors); the target re-arms afterwards.
        if getattr(state, "target_hold", "") == name:
            yield_floor(log, f"{name}: {why} -> star floors first")
        return f"yielding the floor ({why}; still armed)"
    if cfg["page"] == UPGRADES_PAGE:
        return upgrades_tick(screen, tap, sleep, log, cfg, cancelled=cancelled)
    why = _arm_gate(screen, sleep, log, cfg)
    if why:
        return why
    if cfg.get("export_max_age_s"):
        # Owner 2026-12-19: the stats export on demand when this target needs it.
        from features import game_data
        before = current_level(cfg)
        game_data.ensure_export(cfg["export_max_age_s"], screen, tap, sleep, log, cancelled)
        if current_level(cfg) != before:
            # The costs depend on the level: the next tick has them (and ends a
            # target the export shows as done).
            return f"level {current_level(cfg)} read from the stats export"
    if not _armed:
        _arm(name, log)
    costs = cfg["costs"]
    if _check_due(cfg):
        _last_check = time.time()
        shortcut = _data_check(screen, tap, sleep, log, cfg, cancelled)
        result, row, done_now = (*shortcut, False) if shortcut is not None else \
            check_page(screen, tap, sleep, log, cfg)
        if done_now and target_done(cfg):
            release(log, f"{name} bought")
            apply_on_done(cfg, log)
            return f"done ({name})"
        if done_now:
            # More levels to buy: the bars may already cover the next one
            # (2026-12-04: Twinklestone rose 1.08m -> 17.3m in 5 min).
            _last_check = time.time() - cfg["check_every_s"] + RECHECK_AFTER_BUY_S
        if row is None:
            return _page_failed(name, result, cfg, log)
        _open_fails.pop(name, None)
        if shortcut is None:
            _read_missing_balances(screen, tap, sleep, log, cfg, cancelled)
        met = row["met"]
        zones = vein_zones(cfg)
        short = [i for i in zones if i < len(met) and met[i] is False]
        if short:
            _vein_short[name] = zones[short[-1]]
        else:
            _vein_short.pop(name, None)
        # Owner 2026-12-07: short veins are farmed like a bar on the zone's farm
        # floor, Veinmorpher on auto-fire while it has the standard buffer.
        farmable = [i for i in short if vein_farm_floor(zones[i]) is not None]
        if farmable:
            _vein_farm[name] = (zones[farmable[-1]], vein_farm_floor(zones[farmable[-1]]))
        else:
            _vein_farm.pop(name, None)
        if short and not farmable:
            log(f"[TARGET] {name}: veins are short and their zone has no farm floor -> waiting, prestige free")
            release(None)
            _blocked_until[name] = time.time() + cfg["check_every_s"]
            return "waiting for veins"
        _unmet = [c for i, c in enumerate(costs) if catalog.is_bar(c) and (i >= len(met) or met[i] is not True)]
        _pick = pick_resource(cfg, met)
        log(f"[TARGET] {name}: {result}; costs {_marks(costs, met)}")
        why = _nothing_to_farm(cfg, met)
        if why:
            return _stop_collecting(cfg, log, why)
        if not _unmet and not row["lit"] and name not in _vein_farm:
            log(f"[TARGET] {name}: every cost looks met but Buy is not lit")
    state.target_hold = name
    # A gem cost must not be spent by the lootbug Buy Checked.
    state.target_saves_gems = bool(gem_boxes(cfg)) and cfg["buy"]
    # Owner 2026-12-19: the last missing resource in the cost list is farmed
    # (pick_resource), one at a time; with nothing missing the last bar's floor.
    if _pick and _pick[0] == "veins":
        return _go_farm(screen, tap, sleep, log, cfg, _pick[2], [f"{_pick[1]} veins"], veins=_pick[1])
    bars = [c for c in costs if catalog.is_bar(c)]
    wanted = [_pick[1]] if _pick else bars[-1:]
    # The best floor overall, not the best reached so far: holding the miner
    # on floor 40 must not keep it from ever reaching 42 (Cranium).
    floor = _bar_floor(cfg, wanted) if wanted else None
    return _go_farm(screen, tap, sleep, log, cfg, floor, wanted)
