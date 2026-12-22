# features/targets.py - targeted upgrades: farm the bars for one Workshop/Construct row
"""One targeted upgrade at a time, run as the workflow step `target_upgrade`
(owner, 2026-12-03). The step names a row (label template on the Workshop
or the Construct Research page), the bar behind each of its costs, how many
purchases are wanted, and how many Plenty + Transmuter charges must be
banked first.

Phases (logged as [TARGET]):
  waiting  bomb charges below `min_charges`, or a cost that is not a bar
           (veins, gems) unmet: the normal prestige cycle runs on.
  armed    holds prestige (bars reset on prestige, so a target's bars are
           gathered and spent in one run; the owner accepts any duration)
           (`state.target_hold`). Floor Auto keeps climbing, with Buy All,
           until the farm floor is reached.
  farming  the miner stays on the best floor for the unmet bars
           (features/ore_map.py; `state.target_floor` suspends the floor Auto
           guard, star following and contract floor taps) with the
           Transmuter (else Plenty) on auto-fire, and Craft + Buy buys only
           the pickaxe instead of Buy All (condition `target_farming`).
Every `check_every_s` progress is checked. Owner 2026-12-19: from the shared
data first (features/game_data.py): the cost amounts read off the row on its
last visit (NEEDS_KEY) against the Currencies panel balances (bars, veins;
a tab older than check_every_s is re-read, a fresh read by the sale is
shared). While the data shows a cost short the page stays closed. It is
opened to buy (every known cost met), when the data cannot tell (amounts
never read, a stale tab, only unseen costs such as gems) and at least every
PAGE_RECHECK_S. On the page its crop is saved to temp/targets/ (progress for
whoever checks on the bot), each cost is classified by its text colour (grey
= not enough yet, white = met) and its amount read, the farm floor re-picked,
and a lit Buy is tapped. A step with `export_key`/`export_done_at` also
counts as bought once the stats export shows it (a purchase made by hand). Once the wanted purchases are made every hold is
released and the step idles ("done"); the count is kept in
temp/targets.json under the target name.

Buy only (step `farm: false`, owner 2026-12-13 for the platinized statues):
none of the phases above. Something else gathers the costs (the star
preference, say); the step only opens the row every `check_every_s` and
buys it when lit. It never holds prestige or a floor and waits for no bomb
charges or earlier targets. `on_done` ({section: {key: value}} of live
settings) is applied once, after the wanted purchases, through the
dashboard's settings patch (saved and live at once), so the next phase of
a plan starts without anyone watching for it.
"""
import json
import os
import time
from pathlib import Path

import cv2
import numpy as np

import config.app_state as state
import config.settings as s
from core.digit_reader import read_gold
from core.poll import poll_frames
from core.scroll import scroll
from features import floors, ore_map, ui_nav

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

CLOSE_TPL = "workflows/menu/close_menu_tpl.png"
CLOSE_ROI = (405, 1471, 658, 1546)
MENU_TPL = "workflows/menu/main_menu_tpl.png"
MENU_ROI = (350, 1470, 550, 1560)
TILES = {"workshop": "workflows/menu/permanent/workshop_tpl.png",
         "construct_research": "workflows/menu/permanent/construct_tpl.png",
         "construct_statues": "workflows/menu/permanent/construct_tpl.png",
         "construct_platinize": "workflows/menu/permanent/construct_tpl.png",
         "construct_monuments": "workflows/menu/permanent/construct_tpl.png",
         "upgrades": "workflows/menu/this_prestige/upgrades_tpl.png",
         "stargazing_upgrades": "workflows/menu/permanent/stargazing_tpl.png"}
TABS = {"construct_research": (233, 1405), "construct_statues": (450, 1405),
        "construct_platinize": (450, 1405), "construct_monuments": (666, 1405),
        # Stargazing opens on the tab used last (2026-12-21: Upgrades); the tab
        # bar is Stars / Upgrades / Super Stars / ?????.
        "stargazing_upgrades": (366, 1400)}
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
    # applies.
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
    # on two lines ("740e3/" over "1.00e6", so read_needs gives None). The row
    # stays after a purchase, so only a level change counts (gone_ok False).
    "stargazing_upgrades": {"buy": (683, 128), "level": (612, -72, 756, -42), "gone_ok": False,
                            "costs": [(625, 121, 745, 186)],
                            "crop": (110, -100, 790, 200)},
}
MONUMENT_BUY_MAX_Y = 1330   # the tab bar starts at ~1365
MONUMENT_SCROLL_AREA = (100, 300, 800, 1300)
MONUMENT_SCROLL_TRIES = 3
LIT_MIN_RED = 125      # Buy mean red: lit 164, dark 83-89 (2026-12-03 frames)

# Page `upgrades` (owner 2026-12-16, docs/UPGRADE_TARGETS.md): a run upgrade
# with a level and numeric cost lines. Scan the list below the World 2
# heading for the named row, like read_upgrade_rows.
UPGRADES_PAGE = "upgrades"
UPGRADES_SCAN_FRAMES = 12
UPGRADES_SCROLL_DISTANCE = 650
UPGRADES_SCROLL_MS = 600
UPGRADES_SCROLL_WAIT_S = 0.9
UPGRADES_CROP = (40, -60, 860, 110)   # includes the level box above the row
# 2026-12-16 live: two lit-button taps (09:07, 10:15) saw no level rise in
# 1.2 s although the 10:15 one probably bought; wait longer for the level box.
UPGRADES_BUY_WAIT_S = 2.5
# Before the tap the row top must read the same on two fresh frames (the list
# can still drift after the 600 ms scan swipe); at most this many extra frames.
UPGRADES_SETTLE_FRAMES = 3
UPGRADES_SETTLE_PX = 3
SCAN_INCOMPLETE = "scan incomplete"
UPGRADE_LEVELS_KEY = "_upgrade_levels"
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
RECHECK_AFTER_BUY_S = 30.0
_charges = {}
_unmet = None          # unmet bar names from the last page check
_pick = None           # what the armed target farms: ("bar", name) or ("veins", zone, floor)
_blocked_until = {}    # name -> time: a veins/gems cost was short; no re-arm before it
_gems_wait = set()     # names whose farmable costs are met and only gems are short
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
    (its step's `veins`, e.g. "Space"), else None. Owner 2026-12-04 23:10:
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


_level_seen = {}      # {target name: level the bot bought up to} (veins_by_level)
_veins_logged = {}    # {target name: zone last logged}


def parse_level_veins(text):
    """{next level: vein zone} from "11:Jungle,12:Volcano" ({} when unset or bad)."""
    out = {}
    for part in str(text or "").split(","):
        lvl, _, zone = part.partition(":")
        try:
            if zone.strip():
                out[int(lvl)] = zone.strip().capitalize()
        except ValueError:
            continue
    return out


def current_level(cfg):
    """The row's level for `veins_by_level`: the stats export value of
    `export_key`, or higher when the bot bought since (_level_seen). None
    when neither is known."""
    from features import game_data
    value = game_data.export_value(cfg.get("export_key")) if cfg.get("export_key") else None
    known = [int(value)] if value is not None else []
    if cfg["name"] in _level_seen:
        known.append(_level_seen[cfg["name"]])
    return max(known) if known else None


def level_veins(cfg):
    """Owner 2026-12-22 (Super Star 10x Chance, "changes per level"): the vein
    zone the next level costs, from `veins_by_level`; the step's `veins` when
    the level or its entry is unknown."""
    table = parse_level_veins(cfg.get("veins_by_level"))
    level = current_level(cfg) if table else None
    return table.get(level + 1, cfg.get("veins") or "") if level is not None else (cfg.get("veins") or "")


def vein_zones(cfg):
    """The vein zones of a step's first costs, in row order: `veins` is one
    zone ("Jungle": cost 0) or a comma list ("Valley,Jungle,Volcano": costs
    0, 1, 2 of the World 3 Monument). Only costs marked "-" count as veins."""
    zones = [z.strip().capitalize() for z in str(cfg.get("veins") or "").split(",")]
    costs = cfg.get("costs") or []
    return {i: z for i, z in enumerate(zones) if z and i < len(costs) and costs[i] is None}


def gem_boxes(cfg):
    """Index of the gem box as a list ([] if none): the last "-" cost that is
    not a vein zone (last on statues, platinize and the monument; the only
    "-" on the vein spawn rate rows, which list gems first). A step without
    `veins` keeps its first "-" as veins, as before."""
    zones = vein_zones(cfg)
    rest = [i for i, c in enumerate(cfg.get("costs") or []) if c is None and i not in zones]
    if rest == [0] and not cfg.get("veins") and not cfg.get("gems_short_ok"):
        # A lone first "-" without `veins` is the zone unlocks' vein cost
        # (Unlock Deepsea Zone Veins), not gems (CodeRabbit, PR #121); the
        # spawn rate rows that list gems first say so with gems_short_ok.
        return []
    return rest[-1:]


def pick_resource(cfg, met):
    """Owner 2026-12-19: farm the LAST missing resource in the row's cost list
    (bars and veins alike; the Void drone works on one). Returns ("bar", name),
    ("veins", zone, floor) or None when nothing farmable is missing. A bar
    counts as missing unless its box reads met; veins only when read short
    and their zone has a farm floor."""
    zones = vein_zones(cfg)
    pick = None
    for i, bar in enumerate(cfg.get("costs") or []):
        m = met[i] if i < len(met) else None
        if bar:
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
    data = _load()
    if UPGRADE_LEVELS_KEY in data:
        data.pop(UPGRADE_LEVELS_KEY, None)
        _save(data)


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
    return time.time() < _blocked_until.get(name, 0.0) or name in _gems_wait


def waiting_gems(name):
    """True while `name` has every farmable cost met and only waits for gems
    (owner 2026-12-19): it holds nothing, only looks to buy, and the next
    target farms meanwhile."""
    return name in _gems_wait


def saving():
    """"" when Plenty/Transmuter charges are free to fire, else why they are
    banked (owner 2026-12-04): a target is armed, or the target_upgrade
    workflow is switched on with a purchase still to make."""
    armed = armed_name()
    if armed:
        return f"target {armed} armed"
    from features.policy import strategy as policy
    if "target_farm" not in policy.current().activities:
        return ""
    try:
        from config import config_workflows as cfg_wf
        steps = (cfg_wf.WORKFLOWS.get("target_upgrade") or {}).get("steps") or []
        progress = _load()
    except Exception:
        return "target_upgrade on"
    for st in steps:
        if st.get("type") == "target_upgrade" and not st.get("_disabled") and st.get("farm", True):
            if st.get("page") == UPGRADES_PAGE:
                if not step_done(st):
                    return f"saving for {st.get('name')}"
            elif int(progress.get(st.get("name", ""), 0)) < int(st.get("purchases", 1) or 1):
                return f"saving for {st.get('name')}"
    return ""


def holding_prestige():
    """A target holds the prestige: it holds its floor, or it is armed and gave
    the floor up for a while (yield_floor; coordinator 2026-12-12)."""
    return bool(getattr(state, "target_hold", "")) or (bool(_armed) and bool(_armed_saved()))


def bought(name):
    try:
        return int(json.loads(_progress_path().read_text()).get(name, 0))
    except (OSError, ValueError, AttributeError):
        return 0


def level_read(name):
    """The last level read from the Upgrades page for target `name` this run
    (memory, then temp/targets.json so a restart mid-run keeps it), or None."""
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
    data = _load()
    levels = data.get(UPGRADE_LEVELS_KEY)
    if not isinstance(levels, dict):
        levels = {}
    levels[name] = level
    data[UPGRADE_LEVELS_KEY] = levels
    _save(data)
    return level


def _wanted_level(cfg_or_step):
    try:
        return int(cfg_or_step.get("level") or 0)
    except (TypeError, ValueError, AttributeError):
        return 0


def target_farm_floor(cfg):
    """The step's `farm_floor` override (page `upgrades`), or None. Owner
    2026-12-17: Rainbow Vein Chance farms floor 70 for Cyrogem instead of
    ore_map's best floor 71, because floor 71 drops Pinnaclite (-25 % game
    speed)."""
    try:
        floor = int(cfg.get("farm_floor") or 0)
    except (TypeError, ValueError, AttributeError):
        return None
    return floor if floor > 0 else None


def target_done(cfg):
    """True when a normalized target cfg is done: for page `upgrades` the
    read level reached `level` (or the row was hidden after `level - 1`,
    which records `level`), never a stored purchase count; otherwise the
    counted purchases reached `purchases`."""
    if cfg.get("page") == UPGRADES_PAGE:
        wanted = _wanted_level(cfg)
        level = level_read(cfg["name"])
        return level is not None and wanted > 0 and level >= wanted
    return bought(cfg["name"]) >= cfg["purchases"]


def step_done(step):
    """True when a raw `target_upgrade` workflow step is done (same rule as
    target_done; the target name fallback matches _target_cfg)."""
    if not isinstance(step, dict):
        return False
    name = str(step.get("name") or step.get("row_template") or "target")
    if step.get("page") == UPGRADES_PAGE:
        wanted = _wanted_level(step)
        level = level_read(name)
        return level is not None and wanted > 0 and level >= wanted
    try:
        want = int(step.get("purchases") or 1)
    except (TypeError, ValueError):
        want = 1
    return bought(name) >= want or export_done(step)


_LOOKUP_FAILED = object()


def _find_target_step(name):
    """The target_upgrade step named `name` in any loaded workflow (canonical
    first), None when no loaded step has that name, or _LOOKUP_FAILED when
    the workflows could not be read."""
    try:
        from config import config_workflows as cfg_wf
        workflows = []
        canonical = cfg_wf.WORKFLOWS.get("target_upgrade")
        if canonical:
            workflows.append(canonical)
        workflows.extend(wf for key, wf in cfg_wf.WORKFLOWS.items()
                         if key != "target_upgrade")
    except Exception:
        return _LOOKUP_FAILED
    for wf in workflows:
        for st in (wf or {}).get("steps") or []:
            # Same identity as workflows._target_cfg: name, row_template, "target".
            if isinstance(st, dict) and st.get("type") == "target_upgrade" \
                    and str(st.get("name") or st.get("row_template") or "target") == name:
                return st
    return None


def _target_step(name):
    """The target_upgrade step named `name` in any loaded workflow (canonical
    first), or None."""
    st = _find_target_step(name)
    return None if st is _LOOKUP_FAILED else st


def step_missing(name):
    """True when the workflows were read and no target_upgrade step is named
    `name` (renamed or removed). 2026-12-17: renaming the armed step
    "Rainbow Vein Chance 15" to "... 10" left the old name armed, and the
    renamed step queued behind it forever."""
    return _find_target_step(name) is None


def target_page(name):
    """The configured `page` of the target_upgrade step named `name` in any
    loaded workflow, else the page saved with the armed identity across a
    restart, or ""."""
    st = _target_step(name)
    if st is not None:
        return str(st.get("page") or "workshop")
    if name and _armed_saved() == name:
        return str(_load().get("_armed_page") or "")
    return ""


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
    st = _target_step(name)
    if st is None:
        return False
    costs = step_costs(st)
    bar = costs[0] if costs and costs[0] else ""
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
    if not cfg.get("farm", True) or (name in _gems_wait and not (holds or saved)):
        left = _buy_only_next.get(name, 0.0) - time.time()
        return f"buy only (next look in {int(left)} s)" if left > 0 else ""
    if cfg.get("page") == "challenge":
        return ""
    why = floors.target_yield()
    if why:
        return "" if holds else f"yielding the floor ({why})"
    if _armed or saved:
        return ""
    if time.time() < _blocked_until.get(name, 0.0):
        return "waiting for a non-bar cost (veins/gems)"
    return ""


def _on_done_key(name):
    return f"_on_done:{name}"


def on_done_pending(cfg):
    """The target is bought out and its `on_done` settings are not applied yet."""
    return bool(cfg.get("on_done")) and target_done(cfg) \
        and not _load().get(_on_done_key(cfg["name"]))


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
    _set_saved(_on_done_key(cfg["name"]), True)
    changed = [f"{c['key']} {c['old']} -> {c['new']}" for c in result.get("live", [])]
    log(f"[TARGET] {cfg['name']}: bought; on_done applied ({', '.join(changed) or 'already set'})"
        + (f"; restart needed for {', '.join(result['restart'])}" if result.get("restart") else ""))
    return True


def buy_only_tick(screen, tap, sleep, log, cfg):
    """One look of a buy-only target (`farm: false`) every check_every_s: the
    shared data first (_data_check), the row opened only when the data does
    not show a cost short; a lit Buy is tapped. No holds, no farm floor."""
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
    shortcut = _data_check(screen, tap, sleep, log, cfg)
    if shortcut is not None:
        (result, row), done_now = shortcut, False
    else:
        result, row, done_now = check_page(screen, tap, sleep, log, cfg)
    if row is not None:
        _last_met[name] = list(row["met"])
        marks = " ".join(f"{c or '-'}={'ok' if m else ('?' if m is None else 'short')}"
                         for c, m in zip(cfg["costs"], row["met"]))
        log(f"[TARGET] {name} (buy only): {result}; costs {marks}")
    else:
        log(f"[TARGET] {name} (buy only): {result}")
        if result == "row not found on the page":
            _buy_only_next[name] = time.time() + max(cfg["check_every_s"], MISSING_ROW_BACKOFF_S)
    if done_now and bought(name) >= cfg["purchases"]:
        apply_on_done(cfg, log)
        return f"done ({name})"
    if done_now:
        _buy_only_next[name] = time.time() + RECHECK_AFTER_BUY_S
    return f"buy only: {result}"


def _load():
    try:
        data = json.loads(_progress_path().read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data):
    path = _progress_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1))
    os.replace(tmp, path)


def _add_bought(name):
    data = _load()
    data[name] = int(data.get(name, 0)) + 1
    _save(data)
    # The purchase spent bars/veins: no reader may share a balance read before it
    # (the sale would compare a pre-purchase count with SELL_BAR_TARGETS).
    from features import game_data
    game_data.invalidate()
    return data[name]


def _armed_saved():
    return _load().get("_armed")


def _set_armed_saved(name, page=None):
    """Remember an armed target across bot restarts: the bars gathered so
    far are lost if a restart drops the prestige hold while the bomb bank
    is below min_charges. Keep its page alongside the identity so the
    pickaxe-only guard follows a user-workflow target after a restart."""
    data = _load()
    changed = False
    old = data.get("_armed")
    if old != name:
        if name:
            data["_armed"] = name
        else:
            data.pop("_armed", None)
        changed = True
    if name:
        saved_page = data.get("_armed_page") if old == name else None
        page = page or saved_page or target_page(name)
        if page:
            if data.get("_armed_page") != page:
                data["_armed_page"] = page
                changed = True
        elif "_armed_page" in data:
            data.pop("_armed_page", None)
            changed = True
    elif "_armed_page" in data:
        data.pop("_armed_page", None)
        changed = True
    if changed:
        _save(data)


def _set_saved(key, value):
    data = _load()
    if data.get(key) != value:
        if value is None:
            data.pop(key, None)
        else:
            data[key] = value
        _save(data)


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
    if name and not _step_active(name):
        # 2026-12-11: a step switched off (or done) while armed must not hold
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


def _step_active(name):
    """False when the target step `name` is `_disabled`, done, buy-only
    (`farm: false` never holds a floor or prestige) or missing from every
    loaded workflow (renamed or removed; user workflows are loaded too). A
    failed workflow lookup counts as active."""
    st = _find_target_step(name)
    if st is None:
        return False
    if st is not _LOOKUP_FAILED:
        if st.get("_disabled") or st.get("farm", True) is False:
            return False
        if st.get("page") == UPGRADES_PAGE:
            return not step_done(st)
        return bought(name) < int(st.get("purchases", 1) or 1)
    return True


def read_needs(img_bgr, row, page):
    """The amount each cost of an open row asks for ("have/need" -> need), in
    LAYOUTS[page]["costs"] order; None where the text is unread or does not
    agree with the box colour (have >= need must be what the colour says: a
    misread amount is worse than none, the page is then checked again)."""
    from core.digit_reader import parse_amount, read_cost_text
    out = []
    cy = row["cy"]
    met = row.get("met") or []
    for i, (x1, y1, x2, y2) in enumerate(LAYOUTS[page]["costs"]):
        best = None
        # 2026-12-19: the laid-out box can clip the last character ("3.47e12"
        # read as "3.47e1" = 34.7 on Platinize 9), and a wider box can take in
        # the next column. Every width is tried and the longest read that
        # parses and agrees with the box colour wins: a clipped read is a
        # prefix of the full one.
        for dx2 in (0, 20, 40, 60):
            text = read_cost_text(img_bgr, (x1, cy + y1, x2 + dx2, cy + y2))
            if not text or text.count("/") != 1:
                continue
            have_s, need_s = text.split("/")
            have, amount = parse_amount(have_s), parse_amount(need_s)
            if have is None or amount is None or amount <= 0:
                continue
            colour = met[i] if i < len(met) else None
            if colour is not None and (have >= amount) != bool(colour):
                continue
            if best is None or len(text) > best[0]:
                best = (len(text), amount)
        out.append(best[1] if best else None)
    return out


def _note_needs(name, needs):
    data = _load()
    stored = data.get(NEEDS_KEY) if isinstance(data.get(NEEDS_KEY), dict) else {}
    entry = {"bought": int(data.get(name, 0) or 0), "needs": list(needs), "ts": round(time.time())}
    old = stored.get(name) or {}
    from features import game_data
    if old.get("needs") == entry["needs"] and old.get("bought") == entry["bought"] \
            and game_data.after_prestige(old.get("ts")):
        return      # unchanged and still valid; a read after a prestige renews the time
    stored[name] = entry
    data[NEEDS_KEY] = stored
    _save(data)


def stored_needs(name):
    """The cost amounts last read for `name`, or None when none were read
    since its last purchase (a purchase can change the next level's cost)."""
    data = _load()
    entry = (data.get(NEEDS_KEY) or {}).get(name) if isinstance(data.get(NEEDS_KEY), dict) else None
    if not isinstance(entry, dict) or not isinstance(entry.get("needs"), list):
        return None
    if int(entry.get("bought", -1)) != int(data.get(name, 0) or 0):
        return None
    from features import game_data
    if not game_data.after_prestige(entry.get("ts")):
        return None      # owner 2026-12-19: read before the last prestige = missing
    return [float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
            for v in entry["needs"]]


def cost_resources(cfg):
    """The resource behind each cost as the shared data names it: the bar
    names of `costs`, "<zone> veins" for the vein costs (vein_zones), "gems"
    for the gem box (gem_boxes), None for anything else."""
    zones = vein_zones(cfg)
    gems = gem_boxes(cfg)
    out = []
    for i, bar in enumerate(cfg.get("costs") or []):
        if bar:
            out.append(bar)
        elif i in zones:
            out.append(f"{zones[i]} veins")
        elif i in gems:
            out.append("gems")       # the mine HUD count (game_data.read_hud)
        else:
            out.append(None)
    return out


def data_progress(cfg, max_age_s, now=None):
    """(met, detail) of each cost from the shared data, or None when no
    amounts are stored. met[i]: True/False from the Currencies balance
    against the stored amount, None when either is unknown or stale."""
    from features import game_data
    needs = stored_needs(cfg["name"])
    if not needs:
        return None
    met, detail = [], []
    for i, res in enumerate(cost_resources(cfg)):
        need = needs[i] if i < len(needs) else None
        have = game_data.balance(res, max_age_s=max_age_s, now=now) if res else None
        if need is None or have is None:
            met.append(None)
            detail.append(f"{res or '-'} ?")
        else:
            met.append(have >= need)
            detail.append(f"{res} {_fmt_amount(have)}/{_fmt_amount(need)}")
    return met, detail


def _data_check(screen, tap, sleep, log, cfg, cancelled=None):
    """Decide from the shared data whether the page needs opening. Returns
    (result, row) when every required cost is known and one is short (the
    page stays closed), None when the page must be opened: amounts never
    read, a required cost unknown (gems, unless `gems_short_ok` makes the gem
    box irrelevant), every cost met (a purchase visit), or PAGE_RECHECK_S
    since the last visit. Reads the Currencies tabs the costs live on when they are older
    than check_every_s (a read by the sale moments ago is shared)."""
    from features import game_data
    name = cfg["name"]
    if cfg.get("page") not in LAYOUTS or not stored_needs(name):
        return None
    if time.time() - _last_page.get(name, 0.0) >= PAGE_RECHECK_S:
        return None
    max_age = float(cfg["check_every_s"])
    tabs = game_data.tabs_for([r for r in cost_resources(cfg) if r])
    if tabs:
        game_data.refresh(tabs, max_age, screen, tap, sleep, log, cancelled)
    progress = data_progress(cfg, max_age)
    if progress is None:
        return None
    met, detail = progress
    gems = gem_boxes(cfg) if cfg.get("gems_short_ok") else []
    if any(m is None and i not in gems for i, m in enumerate(met)):
        # A required cost the data cannot see (gems, an unread amount, a stale
        # tab) may be the blocker that releases the hold: the page decides.
        return None
    if all(met):
        return None
    return f"short by the data ({', '.join(detail)})", {"met": met, "lit": False, "source": "data"}


def _note_upgrade_needs(name, level, bar_need, gold_need):
    """Page `upgrades`: the next level's costs as read on the page, kept with
    the level they belong to (NEEDS_KEY, like the Construct amounts)."""
    data = _load()
    stored = data.get(NEEDS_KEY) if isinstance(data.get(NEEDS_KEY), dict) else {}
    entry = {"level": int(level), "bar_need": float(bar_need),
             "gold_need": float(gold_need) if gold_need is not None else None, "ts": round(time.time())}
    old = stored.get(name) or {}
    from features import game_data
    if all(old.get(k) == entry[k] for k in ("level", "bar_need", "gold_need")) \
            and game_data.after_prestige(old.get("ts")):
        return      # unchanged and still valid; a read after a prestige renews the time
    stored[name] = entry
    data[NEEDS_KEY] = stored
    _save(data)


def _upgrades_data_check(screen, tap, sleep, log, cfg, cancelled=None):
    """Page `upgrades` from the shared data (owner 2026-12-19: gold is on the
    mine HUD, read with the level; the bar on the Currencies panel): with the
    costs stored for the level known now, read after the last prestige, a
    visit within PAGE_RECHECK_S and the bar or gold known short, returns
    (result, info) and the page stays closed. None = open the page (to buy,
    or because the data cannot tell)."""
    from features import game_data
    name = cfg["name"]
    entry = ((_load().get(NEEDS_KEY) or {}) if isinstance(_load().get(NEEDS_KEY), dict) else {}).get(name)
    level = level_read(name)
    if not isinstance(entry, dict) or level is None or entry.get("level") != level \
            or not game_data.after_prestige(entry.get("ts")):
        return None
    if time.time() - _last_page.get(name, 0.0) >= PAGE_RECHECK_S:
        return None
    bar = cfg["costs"][0] if cfg.get("costs") and cfg["costs"][0] else ""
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


def export_done(cfg):
    """True when the stats export shows the step bought: `export_key` (a key of
    its `stats`, "name" or "name[index]") reads at least `export_done_at`.
    Only for keys whose meaning was checked (vein_researched_array counts the
    zone vein research bought: 7 after Deepsea, 9 after Valley, 10 after Jungle)."""
    key, at = cfg.get("export_key"), cfg.get("export_done_at")
    if not key or at in (None, ""):
        return False
    from features import game_data
    value = game_data.export_value(key)
    return value is not None and value >= float(at)


def _sync_export_done(cfg, log):
    """Count the wanted purchases as made when the export shows them (bought
    by hand, or before the bot counted it); the export never takes a count back."""
    name = cfg["name"]
    if bought(name) >= cfg["purchases"] or not export_done(cfg):
        return False
    data = _load()
    data[name] = int(cfg["purchases"])
    _save(data)
    log(f"[TARGET] {name}: the stats export shows it bought "
        f"({cfg.get('export_key')} >= {cfg.get('export_done_at')}); counted as done")
    return True


def _walk_target_steps(steps):
    """The `target_upgrade` steps of a step list in run order. Targets inside
    `if` branches and `else_steps` count too (CodeRabbit, PR #120); a
    disabled `if` hides everything under it, as at runtime."""
    for st in steps or []:
        if not isinstance(st, dict) or st.get("_disabled"):
            continue
        if st.get("type") == "if":
            for br in st.get("branches") or []:
                if isinstance(br, dict):
                    yield from _walk_target_steps(br.get("steps"))
            yield from _walk_target_steps(st.get("else_steps"))
        elif st.get("type") == "target_upgrade":
            yield st


def _step_name(step):
    return str(step.get("name") or step.get("row_template") or "target")


def _claims(step):
    """{resource: amount this target still has to pay} for one target (a raw
    step or a normalised cfg): the stored cost amounts of a Construct row
    (cost_resources order), or the bar and gold of the Upgrades row's next
    level. An amount is None when it was never read (or is stale)."""
    name = _step_name(step)
    costs = step_costs(step)
    veins = step.get("veins") or ""
    if step.get("veins_by_level"):
        # The zone the next level costs (CodeRabbit, PR #135), as tick farms it.
        veins = level_veins({"name": name, "veins": veins, "veins_by_level": step.get("veins_by_level"),
                             "export_key": step.get("export_key")})
    norm = {"costs": costs, "veins": veins, "gems_short_ok": step.get("gems_short_ok") is True}
    if step.get("page") == UPGRADES_PAGE:
        data = _load()
        entry = (data.get(NEEDS_KEY) or {}).get(name) if isinstance(data.get(NEEDS_KEY), dict) else None
        from features import game_data
        ok = isinstance(entry, dict) and entry.get("level") == level_read(name) \
            and game_data.after_prestige(entry.get("ts"))
        out = {}
        if costs and costs[0]:
            out[costs[0]] = entry.get("bar_need") if ok else None
        from features import upgrade_rows
        if step.get("row") != upgrade_rows.PICKAXE_ROW:
            # The Upgrade Pickaxe row costs no gold (CodeRabbit, PR #122):
            # it claims none, read or not.
            out["gold"] = entry.get("gold_need") if ok else None
        return out
    needs = stored_needs(name) or []
    return {res: (needs[i] if i < len(needs) else None)
            for i, res in enumerate(cost_resources(norm)) if res}


def purchase_held(cfg):
    """Owner 2026-12-19: a lower-priority purchase must not spend what an
    earlier target in the queue still needs ("don't spend the gems on plat 9
    before world 3"). For every unfinished, enabled target before `cfg` in the
    queue that shares a resource with it, the balance after this purchase
    must still cover that target's amount. Returns "" when the Buy may go
    ahead, else the reason (also when an amount or balance is unknown:
    missing means never)."""
    from features import game_data
    name = cfg["name"]
    try:
        from config import config_workflows as cfg_wf
        workflows = list(cfg_wf.WORKFLOWS.values())
    except Exception:
        return "the target queue could not be read"
    earlier = []
    for wf in workflows:
        steps = list(_walk_target_steps((wf or {}).get("steps")))
        names = [_step_name(st) for st in steps]
        if name not in names:
            continue
        earlier = [st for st in steps[:names.index(name)] if not step_done(st)]
        break
    if not earlier:
        return ""
    mine = _claims(cfg)
    max_age = float(cfg.get("check_every_s") or 300.0)
    for st in earlier:
        theirs = _claims(st)
        for res, need in mine.items():
            if res not in theirs:
                continue
            other = theirs[res]
            have = game_data.balance(res, max_age_s=max_age)
            if need is None or other is None or have is None:
                return f"held for {_step_name(st)} ({res}: an amount is not known)"
            if have - need < other:
                return (f"held for {_step_name(st)} ({res}: {_fmt_amount(have)} - {_fmt_amount(need)} "
                        f"would leave less than its {_fmt_amount(other)})")
    return ""


def bars_still_needed():
    """Bar names (the ore behind each bar) that an unfinished target still
    needs: every `target_upgrade` step in the loaded workflows that is not
    `_disabled` and not done, `costs` bars only (owner 2026-12-18: the
    Craft + Buy sale must never sell a target's ore). None when the workflows
    could not be read (the caller keeps every ore: missing means never)."""
    try:
        from config import config_workflows as cfg_wf
        workflows = list(cfg_wf.WORKFLOWS.values())
    except Exception:
        return None

    out = []
    for wf in workflows:
        for st in _walk_target_steps((wf or {}).get("steps")):
            if step_done(st):
                continue
            for bar in step_costs(st):
                if bar and bar not in out:
                    out.append(bar)
    return out


def parse_costs(text):
    """"Beepboopium, Radion-73,Cranium" -> ["Beepboopium", "Radion-73",
    "Cranium"]; "-" (or empty) marks a cost that is not a bar (veins, gems)."""
    return [(c.strip() if c.strip() not in ("", "-") else None) for c in str(text or "").split(",")]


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
    data = _load()
    stored = data.get(BAR_READ_KEY) if isinstance(data.get(BAR_READ_KEY), dict) else {}
    old = stored.get(name) if isinstance(stored.get(name), dict) else {}
    from features import game_data
    if old.get("bar") == bar and old.get("level") == level and game_data.after_prestige(old.get("ts")):
        return
    stored[name] = {"bar": bar, "level": level, "ts": time.time()}
    data[BAR_READ_KEY] = stored
    _save(data)


def step_costs(step):
    """A target step's `costs` as a list (parse_costs). Owner 2026-12-21: the
    Upgrade Pickaxe row's resource "always changes, through every resource",
    so for that row the bar read off its cost icon replaces the configured
    one (which only stands until the first read)."""
    costs = step.get("costs")
    costs = parse_costs(costs) if isinstance(costs, str) else list(costs or [])
    from features import upgrade_rows
    if step.get("page") == UPGRADES_PAGE and step.get("row") == upgrade_rows.PICKAXE_ROW:
        bar = read_bar(_step_name(step))
        if bar:
            return [bar]
    return costs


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
        row = read_row(img, tpl, page, cfg.get("label_dy", 0))
        if row is None:
            _save_missing(name, img)
            return "row not found on the page", None, False
        _save_crop(name, img, row["cy"], page)
        _last_page[name] = time.time()
        try:
            _note_needs(name, read_needs(img, row, page))
        except Exception:
            pass      # the amounts are a shortcut; the page check stands without them
        if not row["lit"]:
            return "not affordable yet", row, False
        held = purchase_held(cfg)
        if held:
            # Owner 2026-12-19: an earlier target with the same resource goes first.
            return held, row, False
        lay = LAYOUTS[page]
        before = None
        if lay["level"]:
            x1, y1, x2, y2 = lay["level"]
            before = _gray(img)[row["cy"] + y1:row["cy"] + y2, x1:x2].astype(int)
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
        if not changed:
            return "Buy tapped, no visible change", row, False
        count = _add_bought(name)
        if cfg.get("veins_by_level"):
            level = current_level(cfg)
            if level is not None:
                _level_seen[name] = level + 1
        log(f"[TARGET] bought {name} ({count}/{cfg['purchases']})")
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


def _scan_upgrades_row(screen, sleep, library, name, cancelled=None):
    """Scroll the Upgrades list to its top / World 2 heading, then down the
    list until the row `name` is matched by its library icon crop. Returns
    (frame, top, status) with status "found", "row not found on the page",
    "scan incomplete" (no frame, top unconfirmed, heading never seen or the
    list end not reached) or "cancelled". Only a scan that confirmed the list
    top, saw the World 2 heading and reached the end of the rows counts as
    "row not found on the page"."""
    from features import upgrade_rows, upgrades_nav
    cancelled = cancelled or (lambda: False)
    if cancelled():
        return None, None, "cancelled"
    ok, why = upgrades_nav.to_top(screen, scroll, sleep, cancelled=cancelled, detailed=True)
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
    """Log number like the game's cost line: 9.9e9, 2.39e9, 6.85e11."""
    if value is None:
        return "?"
    try:
        return f"{float(value):.3g}".replace("e+0", "e").replace("e+", "e").replace("e-0", "e-")
    except (TypeError, ValueError):
        return "?"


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
    bar = info.get("bar") or (cfg["costs"][0] if cfg.get("costs") and cfg["costs"][0] else "bar")
    level_text = "?" if level is None else str(level)
    parts = [f"{level_text}/{_wanted_level(cfg)}",
             _cost_phrase(bar, info.get("bar_have"), info.get("bar_need"), info.get("bar_met")),
             _cost_phrase("gold", info.get("gold_have"), info.get("gold_need"), info.get("gold_met"))]
    return f"[TARGET] {cfg['name']}: {', '.join(parts)}{suffix}"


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
    wanted = _wanted_level(cfg)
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
        bar = cfg["costs"][0] if cfg.get("costs") and cfg["costs"][0] else ""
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
        if level is None:
            return "level unread", info, False
        if wanted > 0 and level >= wanted:
            return "level reached", info, False
        if bar_met is not True:
            return ("bar short" if bar_met is False else "bar cost unread"), info, False
        if gold_met is not True:
            return ("gold short" if gold_met is False else "gold cost unread"), info, False
        if not allow_buy:
            return "costs met", info, False
        held = purchase_held(cfg)
        if held:
            # Owner 2026-12-19: an earlier target with the same resource goes first.
            return held, info, False
        # The row must be still: re-find it on fresh frames until its top
        # repeats (2026-12-16: the tap came ~1 s after a 600 ms fling).
        settled = False
        for _ in range(UPGRADES_SETTLE_FRAMES):
            if cancelled():
                return "cancelled", info, False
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
            return "row not still before Buy (no tap)", info, False
        if cancelled():
            return "cancelled", info, False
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
            if lv is not None and lv > level:
                return lv
            return None

        # Wait the whole window for a level rise: right after a buy the row
        # is briefly not found (2026-12-16 11:20:50 live: "row gone" ~1 s
        # after the tap, yet the recheck read 16/17), so a missing row is
        # "not yet", never an early answer.
        after, _ = poll_frames(screen, lambda im: isinstance(after_read(im), int),
                               UPGRADES_BUY_WAIT_S, sleep=sleep)
        if after is None:
            return "no screenshot after Buy", info, False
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
                return "Buy tapped, no frame to confirm the row is gone", info, False
            again = after_read(later)
            if again == "gone":
                # Only a maxed row is hidden: the wanted level must be the
                # row's cap (read now, or the known cap), not below it.
                row_cap = _row_cap(cfg, cap)
                if wanted > 0 and level >= wanted - 1 and row_cap and wanted >= row_cap:
                    new_level = wanted
                else:
                    _save_after_buy(name, later)
                    return "Buy tapped, row gone (not confirmed)", info, False
            elif isinstance(again, int):
                new_level = again
            else:
                _save_after_buy(name, later)
                return "Buy tapped, no visible change", info, False
        else:
            _save_after_buy(name, after)
            return "Buy tapped, no visible change", info, False
        info["new_level"] = new_level
        return "bought", info, True
    finally:
        _close_page(screen, tap, sleep)


def _read_charges(img):
    gray = _gray(img)
    if not floors._found(gray, floors.EXP_BOMB, floors.BOMB_ROI, 0.85)["found"]:
        return
    for n in ("plenty", "transmuter"):
        c = floors._bomb_count(img, n)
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
    tap(*floors.WORLD_TABS[world - 1])
    # 2026-12-14: poll for the tab's floor buttons (0.8 s in all before). The
    # requested world must be the selected tab: on the transition the other
    # world's buttons are still drawn, and panel_current_floor then reads a
    # floor of that world (review).
    img, _ = poll_frames(screen, lambda im: floors.panel_world(im) == world and floors.world_has_floors(im),
                         0.8, sleep=sleep)
    current = floors.panel_current_floor(img) if img is not None else None
    if current is not None:
        floors._note_panel(img)
    if current == floor:
        tap(*floors.PANEL_CLOSE)
        poll_frames(screen, lambda im: floors.on_mine(_gray(im)), 0.5, sleep=sleep)
        return f"on floor {floor}"
    tap(*floors.floor_button(floor - world_offset(world)))
    poll_frames(screen, lambda im: floors.on_mine(_gray(im)), 1.5, sleep=sleep)
    floors._note_move(floor)
    return f"moved to floor {floor} (was {current})"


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
        log(f"[TARGET] {name}: challenge complete (yellow dot on the menu button) ({count}/{cfg['purchases']})")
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
    _set_armed_saved(name, cfg.get("page"))
    if yielded:
        # Completion and Plenty exhaustion above still apply; the floor waits.
        if getattr(state, "target_hold", "") == name:
            yield_floor(log, f"{name}: {yielded} -> star floors first")
        return f"yielding the floor ({yielded}; still armed)"
    state.target_hold = name
    state.target_saves_gems = False
    state.target_ore = True
    ores = [c for c in cfg["costs"] if c]
    floor = ore_map.best_floor(ores)
    if floor is None:
        return f"armed; no floor known for {ores}"
    if floors._max_floor is None:
        # After a restart: the run's deepest floor survives in econ (2026-12-18:
        # the floor 61 challenge waited to "climb" while star following parked
        # the miner on floor 41, so it never got there).
        try:
            floors.sync_max_floor(log)
        except Exception:
            pass
    reached = max(floors._max_floor or 0, int(_load().get("_farm_floor") or 0))
    if reached < floor:
        state.target_floor = None
        clear_claim()          # floor Auto must be free to climb
        return f"armed; climbing (deepest floor {floors._max_floor}, farm floor {floor} for {ores} not reached)"
    if floor != getattr(state, "target_floor", None):
        _last_check = time.time()
        state.target_floor = floor
        publish_claim(floor, name)
        log(f"[TARGET] {name}: wants floor {floor} for {ores} (moved by the floor actuator)")
        return f"floor {floor} for {ores} requested"
    return f"farming floor {floor} for {ores} (challenge, Plenty {plenty})"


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
    wanted = _wanted_level(cfg) if wanted is None else int(wanted)
    level = level_read(cfg["name"])
    cap = _row_cap(cfg)
    return wanted > 0 and level is not None and level >= wanted - 1 \
        and cap is not None and wanted >= cap


def upgrades_tick(screen, tap, sleep, log, cfg, cancelled=None):
    """Targeted run upgrade on the Upgrades page (page `upgrades`, owner
    2026-12-16, docs/UPGRADE_TARGETS.md): progress is the level read from the
    page, done at `level` (or the row hidden after `level - 1`). Arms with
    the row present/unlocked, deepest floor >= `arm_floor` and the bomb
    charge bank; holds prestige; farms the bar's best floor (ore_map) while
    short. Every check_every_s reads the level and both numeric cost lines:
    bar short farms, gold short stays on the farm floor, both met taps the
    row's own Buy once and confirms the level rose on a fresh frame, then
    rechecks after RECHECK_AFTER_BUY_S."""
    global _armed, _farm_floor, _last_check, _unmet
    from features import upgrade_rows
    cancelled = cancelled or (lambda: False)
    name = cfg["name"]
    wanted = _wanted_level(cfg)
    bar = cfg["costs"][0] if cfg.get("costs") and cfg["costs"][0] else ""
    if target_done(cfg):
        _unmet = None
        if getattr(state, "target_hold", "") == name or _armed_saved() == name:
            release(log, f"{name} done")
        apply_on_done(cfg, log)
        return f"done ({name})"
    row = str(cfg.get("row") or "")
    if not upgrades_library_has(row):
        now = time.time()
        if now >= _missing_lib_until.get(name, 0.0):
            log(f"[TARGET] {name}: row icon {row} is not in the upgrade row library "
                f"({upgrade_rows.ICON_DIR}); waiting {int(MISSING_ROW_BACKOFF_S)} s, never arming until it is added")
            _missing_lib_until[name] = now + MISSING_ROW_BACKOFF_S
        if getattr(state, "target_hold", "") == name or _armed_saved() == name:
            release(log, f"{name}: row icon missing from the library")
        _armed = False
        return f"waiting for the row icon {row} in the upgrade row library"
    why = floors.target_yield()
    if why:
        if getattr(state, "target_hold", "") == name:
            yield_floor(log, f"{name}: {why} -> star floors first")
        return f"yielding the floor ({why}; still armed)"
    img = screen()
    if img is None:
        return "no screenshot"
    if not floors.on_mine(_gray(img)):
        return "skip (mine HUD not visible)"
    _charges.pop("plenty", None)
    _charges.pop("transmuter", None)
    _read_charges(img)
    for _ in range(2):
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
    if not _armed and time.time() < _blocked_until.get(name, 0.0):
        left = int(_blocked_until[name] - time.time())
        return f"waiting after a failed page check (next look in {left} s)"
    if not _armed:
        arm_floor = cfg.get("arm_floor")
        if arm_floor:
            deepest = floors._max_floor
            if deepest is None:
                try:
                    deepest = floors.sync_max_floor(log)
                except Exception:
                    deepest = None
            if (deepest or 0) < int(arm_floor):
                return f"waiting for deepest floor {arm_floor} (deepest {deepest or 0})"
        known = all(n in _charges for n in ("plenty", "transmuter"))
        total = sum(_charges[n] for n in ("plenty", "transmuter")) if known else None
        if total is None:
            unread = [n for n in ("plenty", "transmuter") if n not in _charges]
            return f"waiting for bomb charges (not read yet: {', '.join(unread)})"
        if total < cfg["min_charges"]:
            return f"waiting for bomb charges ({total}/{cfg['min_charges']})"
        # Arming needs the row present/unlocked: read the page once without
        # buying, before holding prestige.
        result, info, _bought = check_upgrades_page(screen, tap, sleep, log, cfg,
                                                     allow_buy=False, cancelled=cancelled)
        if info is None:
            if result == "row not found on the page" and _hidden_maxed(cfg, wanted):
                _note_level(name, wanted)
                log(f"[TARGET] {name}: row hidden after level {wanted - 1}; maxed at {wanted} -> done")
                apply_on_done(cfg, log)
                return f"done ({name})"
            log(f"[TARGET] {name}: {result}; not arming")
            if result != "cancelled":
                wait = cfg["check_every_s"]
                if result == "row not found on the page":
                    wait = max(wait, MISSING_ROW_BACKOFF_S)
                _blocked_until[name] = time.time() + wait
            return result
        if info.get("level") is not None:
            _note_level(name, info["level"])
        if info.get("cap") is not None:
            _note_cap(name, info["cap"])
        if result in ("level unread", "bar cost unread"):
            log(f"[TARGET] {name}: {result}; not arming")
            _blocked_until[name] = time.time() + cfg["check_every_s"]
            return result
        if target_done(cfg):
            log(upgrades_progress_line(cfg, info, f" -> level {wanted} reached"))
            apply_on_done(cfg, log)
            return f"done ({name})"
        _armed = True
        _last_check = 0.0
        _set_armed_saved(name, UPGRADES_PAGE)
        log(f"[TARGET] {name}: armed (Plenty+Transmuter {total}); prestige held")
    state.target_hold = name
    state.target_saves_gems = False
    state.target_ore = False
    bought_now, bought_level = False, None
    due = time.time() - _last_check >= cfg["check_every_s"]
    if due:
        _last_check = time.time()
        shortcut = _upgrades_data_check(screen, tap, sleep, log, cfg, cancelled)
        if shortcut is not None:
            (result, info), bought_now = shortcut, False
        else:
            result, info, bought_now = check_upgrades_page(screen, tap, sleep, log, cfg,
                                                           cancelled=cancelled)
        if info is None and result in ("page did not open", SCAN_INCOMPLETE) \
                and _open_fails.get(name, 0) + 1 < PAGE_OPEN_TRIES:
            # (2026-12-20 10:23: "scan incomplete" released Upgrade Pickaxe 102 too.)
            # As on the Construct/Workshop pages (owner 2026-12-19): a page that
            # did not open says nothing about the row. 2026-12-20 09:28 and 09:45
            # both World 3 targets were released for it; keep the hold and look
            # again in a minute.
            _open_fails[name] = _open_fails.get(name, 0) + 1
            _last_check = time.time() - cfg["check_every_s"] + OFF_MINE_RETRY_S
            log(f"[TARGET] {name}: {result} ({_open_fails[name]}/{PAGE_OPEN_TRIES}); "
                f"still armed, again in {int(OFF_MINE_RETRY_S)} s")
            return result
        _open_fails.pop(name, None)
        if info is None:
            if result == "row not found on the page" and _hidden_maxed(cfg, wanted):
                last = level_read(name)
                _note_level(name, wanted)
                log(f"[TARGET] {name}: row hidden after level {last}; maxed at {wanted} -> done")
                release(log, f"{name} done")
                apply_on_done(cfg, log)
                return f"done ({name})"
            if result == "row not found on the page":
                log(f"[TARGET] {name}: row not found (locked, hidden or the library crop is wrong)")
            else:
                log(f"[TARGET] {name}: page check failed ({result})")
            release(log, f"{name}: page check failed ({result})")
            _armed = False
            wait = cfg["check_every_s"]
            if result == "row not found on the page":
                wait = max(wait, MISSING_ROW_BACKOFF_S)
            _blocked_until[name] = time.time() + wait
            return result
        if result in ("level unread", "bar cost unread"):
            if info.get("level") is not None:
                _note_level(name, info["level"])
            if info.get("cap") is not None:
                _note_cap(name, info["cap"])
            log(f"[TARGET] {name}: page check failed ({result})")
            release(log, f"{name}: page check failed ({result})")
            _armed = False
            _blocked_until[name] = time.time() + cfg["check_every_s"]
            return result
        if info.get("level") is not None:
            _note_level(name, info["level"])
        if info.get("cap") is not None:
            _note_cap(name, info["cap"])
        if bought_now and info.get("new_level") is not None:
            bought_level = info["new_level"]
            _note_level(name, bought_level)
        suffix = ""
        if result == "level reached":
            suffix = f" -> level {wanted} reached"
        elif bought_now and bought_level is not None:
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
        if bought_now or str(result).startswith(("Buy tapped", "no screenshot after Buy", "row not still")):
            # A tap whose rise was not seen may still have bought: look again soon.
            _last_check = time.time() - cfg["check_every_s"] + RECHECK_AFTER_BUY_S
        bar = info.get("bar") or bar         # the Upgrade Pickaxe row's icon read
        _unmet = info.get("unmet", [] if bar == "" else [bar])
    if _unmet is None:
        _unmet = [bar] if bar else []
    wanted_bars = _unmet if _unmet else ([bar] if bar else [])
    floor = target_farm_floor(cfg) or ore_map.best_floor(wanted_bars)
    reach = max(floors._max_floor or 0, int(_load().get("_farm_floor") or 0))
    if floor is not None and reach < floor and floors._world1_done \
            and time.time() - floors._floor_checked >= 60:
        floors._read_max_floor(screen, tap, sleep, log)
        reach = floors._max_floor or 0
    if floor is None or reach < floor:
        if cfg.get("skip_unreached"):
            # Owner 2026-12-22 (Upgrade Pickaxe "for any open floor"): its
            # resource's floor is not open yet, so the next target farms
            # (waiting_nonbar frees the queue) and it looks again later.
            release(log, f"{name}: farm floor for {wanted_bars} not open")
            _blocked_until[name] = time.time() + cfg["check_every_s"]
            return f"skipped: farm floor for {wanted_bars} not open (deepest floor {floors._max_floor})"
        state.target_floor = None
        state.target_veins = ""
        clear_claim()
        return f"armed; climbing (deepest floor {floors._max_floor}, farm floor for {wanted_bars} not reached)"
    state.target_veins = ""
    if floor != getattr(state, "target_floor", None):
        state.target_floor = floor
        publish_claim(floor, name)
        log(f"[TARGET] {name}: wants floor {floor} for {wanted_bars} (moved by the floor actuator)")
        return f"floor {floor} for {wanted_bars} requested"
    if bought_now and bought_level is not None:
        return f"bought {bought_level} ({level_read(name)}/{wanted})"
    return f"farming floor {floor} for {wanted_bars}"


def _gems_only_short(cfg, met):
    """True when a `gems_short_ok` step has nothing farmable missing
    (pick_resource) and a gem box is not read met: only gems hold the Buy."""
    if not cfg.get("gems_short_ok") or pick_resource(cfg, met) is not None:
        return False
    if any(m is False for i, m in enumerate(met) if i not in gem_boxes(cfg)):
        return False          # a short cost the farm cannot fix (vein zone without floors)
    return any((met[i] if i < len(met) else None) is not True for i in gem_boxes(cfg))


def _gems_wait_tick(screen, tap, sleep, log, cfg):
    """A look of a target waiting for gems only: buy_only_tick (shared data,
    the page when needed, a lit Buy is tapped). When the look shows a
    farmable cost short again (bars spent elsewhere), the wait ends and the
    next tick arms the target as usual."""
    name = cfg["name"]
    result = buy_only_tick(screen, tap, sleep, log, cfg)
    if bought(name) >= cfg["purchases"]:
        _gems_wait.discard(name)
        return result
    met = _last_met.pop(name, None)
    if met is not None and pick_resource(cfg, met) is not None:
        _gems_wait.discard(name)
        log(f"[TARGET] {name}: a farmable cost is short again -> armed at the next look")
    return f"waiting for gems ({result})"


def tick(screen, tap, sleep, log, cfg, cancelled=None):
    """One check; returns a short result."""
    global _armed, _farm_floor, _last_check, _unmet, _pick
    if cfg.get("page") == UPGRADES_PAGE:
        return upgrades_tick(screen, tap, sleep, log, cfg, cancelled=cancelled)
    name = cfg["name"]
    _sync_export_done(cfg, log)
    if bought(name) >= cfg["purchases"]:
        _vein_short.pop(name, None)
        _vein_farm.pop(name, None)
        _gems_wait.discard(name)
        if getattr(state, "target_hold", "") == name or _armed_saved() == name:
            release(log, f"{name} done")   # only this target's own hold
        apply_on_done(cfg, log)
        return f"done ({name})"
    # The next level's vein zone before every dispatch (CodeRabbit, PR #135: the
    # buy-only and gems-wait looks read the zone too).
    if cfg.get("veins_by_level"):
        zone = level_veins(cfg)
        if zone and zone != cfg.get("veins"):
            if _veins_logged.get(name) != zone:
                _veins_logged[name] = zone
                log(f"[TARGET] {name}: level {current_level(cfg)} -> the next level costs {zone} veins")
            cfg = dict(cfg, veins=zone)
    if not cfg.get("farm", True):
        return buy_only_tick(screen, tap, sleep, log, cfg)
    if name in _gems_wait and _armed_saved() != name and getattr(state, "target_hold", "") != name:
        # Only the buy-only look, also while another target is armed (CodeRabbit,
        # PR #121): the full tick would release or replace that target's hold.
        return _gems_wait_tick(screen, tap, sleep, log, cfg)
    why = floors.target_yield()
    if cfg.get("page") == "challenge":
        # CodeRabbit F9: the yield is decided first, so a challenge tick cannot
        # take the floor back while the star buff runs.
        return challenge_tick(screen, tap, sleep, log, cfg, yielded=why)
    if why:
        # Owner 2026-12-12: the star buff, and the Veinmorpher in excess in
        # delve_stars, go first (star floors); the target re-arms afterwards.
        if getattr(state, "target_hold", "") == name:
            yield_floor(log, f"{name}: {why} -> star floors first")
        return f"yielding the floor ({why}; still armed)"
    img = screen()
    if img is None:
        return "no screenshot"
    if not floors.on_mine(_gray(img)):
        return "skip (mine HUD not visible)"
    if cfg.get("export_key") and cfg.get("export_max_age_s"):
        # Owner 2026-12-19: the stats export on demand when this target needs it.
        from features import game_data
        game_data.ensure_export(cfg["export_max_age_s"], screen, tap, sleep, log, cancelled)
        if _sync_export_done(cfg, log):
            if getattr(state, "target_hold", "") == name or _armed_saved() == name:
                release(log, f"{name} done (stats export)")
            apply_on_done(cfg, log)
            return f"done ({name})"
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
    costs = cfg["costs"]
    if not _armed and _armed_saved() == name:
        _armed = True
        _last_check = 0.0
        log(f"[TARGET] {name}: still armed from before the restart; prestige held")
    if not _armed and time.time() < _blocked_until.get(name, 0.0):
        # 2026-12-04: a short veins/gems cost released the hold, and the next
        # tick re-armed and reopened Construct every ~70 s. Wait for the
        # next check instead.
        left = int(_blocked_until[name] - time.time())
        return f"waiting for a non-bar cost (veins/gems; next look in {left} s)"
    if not _armed:
        known = all(n in _charges for n in ("plenty", "transmuter"))
        total = sum(_charges[n] for n in ("plenty", "transmuter")) if known else None
        if total is None:
            unread = [n for n in ("plenty", "transmuter") if n not in _charges]
            return f"waiting for bomb charges (not read yet: {', '.join(unread)})"
        if total < cfg["min_charges"] and name not in _vein_farm:
            # (A target farming its veins needs no Plenty/Transmuter bank.)
            return f"waiting for bomb charges ({total}/{cfg['min_charges']})"
        _armed = True
        _last_check = 0.0
        _set_armed_saved(name, cfg.get("page"))
        log(f"[TARGET] {name}: armed (Plenty+Transmuter {total}); prestige held")
    due = time.time() - _last_check >= cfg["check_every_s"]
    if due:
        _last_check = time.time()
        shortcut = _data_check(screen, tap, sleep, log, cfg, cancelled)
        if shortcut is not None:
            (result, row), done_now = shortcut, False
        else:
            result, row, done_now = check_page(screen, tap, sleep, log, cfg)
        if done_now and bought(name) >= cfg["purchases"]:
            release(log, f"{name} bought")
            apply_on_done(cfg, log)
            return f"done ({name})"
        if done_now:
            # More levels to buy: the bars may already cover the next one
            # (2026-12-04: Twinklestone rose 1.08m -> 17.3m in 5 min).
            _last_check = time.time() - cfg["check_every_s"] + RECHECK_AFTER_BUY_S
        if row is None and result == "page did not open" \
                and _open_fails.get(name, 0) + 1 < PAGE_OPEN_TRIES:
            # Owner 2026-12-19: a page that did not open says nothing about the
            # row; keep the hold and look again in a minute.
            _open_fails[name] = _open_fails.get(name, 0) + 1
            _last_check = time.time() - cfg["check_every_s"] + OFF_MINE_RETRY_S
            log(f"[TARGET] {name}: the page did not open ({_open_fails[name]}/{PAGE_OPEN_TRIES}); "
                f"still armed, again in {int(OFF_MINE_RETRY_S)} s")
            return result
        if row is not None or result != "page did not open":
            _open_fails.pop(name, None)
        if row is None:
            _open_fails.pop(name, None)
            if result == "row not found on the page":
                log(f"[TARGET] {name}: row not found (maxed, hidden or the template is wrong)")
            # 2026-12-04 21:48: a missed row left the target armed, so it went
            # farming and held the floor (star parking paused) until the next
            # good check. Release and look again after check_every_s.
            release(log, f"{name}: page check failed ({result})")
            _armed = False
            wait = cfg["check_every_s"]
            if result == "row not found on the page":
                # 2026-12-07: in World 3 the Statues tab only says "Build
                # World 3 Monument To Unlock"; the World 2 gild row cannot
                # appear, so do not reopen Construct every few minutes.
                wait = max(wait, MISSING_ROW_BACKOFF_S)
            _blocked_until[name] = time.time() + wait
            return result
        met = row["met"]
        zones = vein_zones(cfg)
        blocked = [i for i, c in enumerate(costs) if c is None and i < len(met) and met[i] is False]
        short_zones = [zones[i] for i in blocked if i in zones]
        if short_zones:
            _vein_short[name] = short_zones[-1]
        else:
            _vein_short.pop(name, None)
        # Owner 2026-12-07: short veins (the step's `veins` zones) are farmed
        # like a bar on the zone's last floor, Veinmorpher on auto-fire while
        # it has the standard buffer. A short gem cost does not stop it (gems
        # come meanwhile); gems alone still release.
        farmable = [i for i in blocked if i in zones and vein_farm_floor(zones[i]) is not None]
        if farmable:
            _vein_farm[name] = (zones[farmable[-1]], vein_farm_floor(zones[farmable[-1]]))
            blocked = [i for i in blocked if i not in farmable]
        else:
            _vein_farm.pop(name, None)
        if cfg.get("gems_short_ok") and costs:
            # The gem box (gem_boxes: last on statues, platinize and the
            # monument, first on the spawn rate rows); gems come meanwhile and
            # the Buy waits until every box is met.
            gems = gem_boxes(cfg)
            blocked = [i for i in blocked if i not in gems]
        if blocked and name not in _vein_farm:
            if getattr(state, "target_hold", ""):
                log(f"[TARGET] {name}: a non-bar cost (veins/gems) is short -> waiting, prestige free")
            release(None)
            _armed = False
            _blocked_until[name] = time.time() + cfg["check_every_s"]
            return "waiting for a non-bar cost (veins/gems)"
        _unmet = [c for i, c in enumerate(costs) if c and (i >= len(met) or met[i] is not True)]
        _pick = pick_resource(cfg, met)
        marks = " ".join(f"{c or '-'}={'ok' if m else ('?' if m is None else 'short')}" for c, m in zip(costs, met))
        log(f"[TARGET] {name}: {result}; costs {marks}")
        if _gems_only_short(cfg, met) and name not in _vein_farm:
            # Owner 2026-12-19: with every farmable cost met and only gems
            # short, farming the last bar again is wasted; the hold is freed
            # so the next target collects its resources, and this one only
            # looks to buy (buy_only_tick) until a farmable cost runs short.
            log(f"[TARGET] {name}: only gems short -> released; buy-only looks, the next target farms")
            release(None)
            _armed = False
            _gems_wait.add(name)
            _buy_only_next[name] = time.time() + cfg["check_every_s"]
            return "waiting for gems (buy only)"
        if not _unmet and not row["lit"] and name not in _vein_farm:
            log(f"[TARGET] {name}: every cost looks met but Buy is not lit")
    state.target_hold = name
    # A gem cost (the Gild) must not be spent by the lootbug Buy Checked.
    state.target_saves_gems = cfg["page"] in ("construct_statues", "construct_platinize", "construct_monuments")
    # Owner 2026-12-19: the last missing resource in the cost list is farmed
    # (pick_resource), one at a time; with nothing missing the last bar's floor.
    veins = ""
    if _pick and _pick[0] == "veins":
        veins, floor = _pick[1], _pick[2]
        wanted = [f"{veins} veins"]
    else:
        bars = [c for c in costs if c]
        wanted = [_pick[1]] if _pick else bars[-1:]
        # The best floor overall, not the best reached so far: holding the miner
        # on floor 40 must not keep it from ever reaching 42 (Cranium).
        floor = ore_map.best_floor(wanted) if wanted else None
    # The saved farm floor was reached in this run (a prestige clears it);
    # after a restart _max_floor is unknown until the floor panel is read.
    reached = max(floors._max_floor or 0, int(_load().get("_farm_floor") or 0))
    if floor is not None and reached < floor and floors._world1_done \
            and time.time() - floors._floor_checked >= 60:
        # The auto-fire step stops reading the deepest floor after World 1;
        # a World 2 farm floor needs it (the panel opens on the current world).
        floors._read_max_floor(screen, tap, sleep, log)
        reached = floors._max_floor or 0
    if floor is None or reached < floor:
        state.target_floor = None
        state.target_veins = ""
        clear_claim()          # floor Auto must be free to climb
        return f"armed; climbing (deepest floor {floors._max_floor}, farm floor for {wanted} not reached)"
    state.target_veins = veins
    if floor != getattr(state, "target_floor", None):
        state.target_floor = floor
        publish_claim(floor, name)
        log(f"[TARGET] {name}: wants floor {floor} for {wanted} (moved by the floor actuator)")
        return f"floor {floor} for {wanted} requested"
    return f"farming floor {floor} for {wanted}"
