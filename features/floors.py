# features/floors.py - floor-aware helpers: Exp Bomb auto-fire and star floors
"""Two owner requests (2026-12-03), run as workflow steps under the action
lock (features/workflows.py: `exp_autofire`, `star_floor`):

Auto-fire bomb (owner policy 2026-12-03, third version)
    The floor decides the XP per Exp charge (rock XP), and XP per minute is
    about the prestige rate, so the Exp Bomb fires from a minimum floor that
    depends on the stock: EXP_FLOOR_TIERS (charges -> floor; default under
    300: 38, from 300: 19, from settings.BOMB_EXCESS: any floor), with EXP_TIER_HYST
    hysteresis. Measured 2026-12-03: supply about 20-30 charges/min, auto-fire
    burns about 40/min. Otherwise the Bomb of Plenty (10x ores) or the
    Transmuter Bomb (10x bars), whichever has more charges, for contracts;
    off while parked on a star floor. The floor is the parked star floor,
    else the deepest floor reached. The slot takes the selected bomb only
    while auto-fire is off (red Auto); slot icons are dimmed while off.

Star floors
    While the star generation buff (telescope "2x" in the left buff column;
    the Auto-catch buff until 2026-12-08) runs, move
    to a World 1 floor with a zodiac sign (teal icon beside the floor in the
    floor panel) and stay: the buff catches the falling sign stars. The floor
    Auto guard is suspended meanwhile (`state.star_floor_active`, and only
    while the HUD shows the zodiac telescope); when the buff ends the guard
    switches Auto back on and the miner descends again.
    Mode "immediate" moves as soon as the buff shows. Mode "after_world1"
    (owner request 2026-12-03, Auto-catch now nearly permanent; veins exist
    only in World 1) first lets floor Auto clear World 1 (floor 42), then
    parks on the deepest World 1 sign floor for the rest of the run, with the
    Exp Bomb on auto-fire there (the final stretch of the run).

World 1 cleared
    The floor panel lists only the floors reached this run and opens on the
    current world. The auto-fire step reads the deepest floor every
    PANEL_RECHECK_S until a World 2 floor (> 42) shows up; that marks World 1
    cleared, logged once per run as world1_clear_min (minutes since the
    prestige). (Until 2026-12-03 15:00 a separate check opened the World 2
    tab every 3 min, which the owner saw as a blank page during the climb.)
"""
import os
import shutil
import time

import cv2
import numpy as np

import config.app_state as state
import config.settings as s
from core import stuck_guard
from core.file_logger import bot_log
from core.poll import poll_frames
from core.vision import IMG_DIR, find_template
from game.bombs import BOMB_NAMES
from game.zones import MIN_SIGN_FLOOR, WORLD1_LAST, world_offset
from features import bomb_policy as bp
from features.policy import strategy as policy

HUD_UP = "workflows/hud/floor_up_arrow_tpl.png"          # visible whenever the mine HUD is
# On floor 1 the up arrow is greyed (no floor above; 2026-12-06 floor 1
# challenge: HUD_UP scored 0.836, so the mine read as "not visible" and a
# rainbow floor waited frozen without Grainbow).
HUD_UP_TOP = "workflows/hud/floor_up_arrow_top_tpl.png"
HUD_DOWN = "workflows/hud/floor_down_arrow_tpl.png"      # only while a deeper floor exists
HUD_ROI = (760, 640, 900, 900)
TELESCOPE = "workflows/hud/star_floor_telescope_tpl.png"  # HUD box on a zodiac floor
TELESCOPE_ROI = (0, 480, 140, 620)
AUTOCATCH = "workflows/hud/autocatch_buff_tpl.png"  # no longer used for parking (2026-12-08)
# Owner 2026-12-08: star chasing follows the star generation buff (telescope
# "2x" in the buff column), not Auto-catch; Founder packs give both and
# Auto-catch lasts longer. Threshold 0.8: buff frames (also dimmed by a menu)
# score 0.83-1.0, 3700+ frames without it <= 0.6. The ROI starts below the
# zodiac-floor telescope box (TELESCOPE_ROI).
STAR_BUFF = "workflows/hud/star_gen_buff_tpl.png"
STAR_BUFF_ROI = (0, 600, 150, 1000)
STAR_BUFF_THR = 0.8
# Owner 2026-12-11: the "3x Super Star" buff (another star buff in the same
# column) counts as the star buff too: star chasing runs while EITHER icon
# shows. The template is cut from a real frame; until it exists the super star
# counts as absent (logged once), see super_star_buff().
SUPER_STAR_BUFF = "workflows/hud/super_star_buff_tpl.png"
SUPER_STAR_BUFF_ROI = STAR_BUFF_ROI
SUPER_STAR_BUFF_THR = 0.8
# Owner 2026-12-11: the Elixir drone's "3x Experience" buff (29x29 icon cut from a
# live frame). TM_CCOEFF_NORMED: 1.00 on screenshots, >= 0.81 on star stream
# frames, <= 0.56 on the 200 other test frames (also with the ROI down to 1000;
# 1,516 saved frames scored <= 0.57 on 500-900). The ROI runs down to 1000 like
# STAR_BUFF_ROI so lower buff rows are covered too.
EXP_BUFF = "workflows/hud/exp_3x_buff_tpl.png"
EXP_BUFF_ROI = (0, 500, 200, 1000)
EXP_BUFF_THR = 0.75
# Owner 2026-12-18: the Starburst drone fuel buff (green-gold spinning top,
# Drones -> Suits) catches stars by itself, so the bot's own star taps are
# redundant while it runs (features/buff_zone.starburst_detect). 29x29 icon cut
# from a live frame (tests/data/hud/starburst_buff_active.png, top row at
# (14, 620)). Gray TM_CCOEFF_NORMED: 1.00 on live frames (also 45% darker),
# 0.60 on the Void fuel icon in the next row, <= 0.70 on 178 saved buff column
# frames without it. x stops at 80: the timer digits score up to 0.72.
STARBURST_BUFF = "workflows/hud/starburst_buff_tpl.png"
STARBURST_BUFF_ROI = (0, 500, 80, 1000)
STARBURST_BUFF_THR = 0.8
BUFF_SEEN_S = 10.0     # a buff seen this recently counts as on (a banner hides the column for a frame or two)
AUTOCATCH_ROI = (0, 480, 150, 1000)
PANEL_BUTTON = (840, 660)        # opens Floor Select
PANEL_TITLE = "workflows/hud/floor_select_title_tpl.png"
PANEL_TITLE_ROI = (60, 100, 400, 170)
WORLD1_TAB = (582, 134)
WORLD2_TAB = (658, 134)
WORLD3_TAB = (734, 134)            # 2026-12-20 frame: tab "3" at (733, 131)
WORLD_TABS = (WORLD1_TAB, WORLD2_TAB, WORLD3_TAB)
PANEL_CLOSE = (450, 1296)
FLOOR_ROW0_Y, FLOOR_PITCH, FLOOR_ROWS = 186.0, 51.5, 21
FLOOR_X = (341, 691)             # odd floors left, even floors right
SIGN_X = ((190, 290), (745, 845))

BOMB_CLOSED = "workflows/bomb_interface/bombinterface_closed_tpl.png"
BOMB_OPENED = "workflows/bomb_interface/bombinterface_opened_tpl.png"
BOMB_TOGGLE_ROI = (740, 1206, 893, 1469)
EXP_BOMB = "workflows/bomb_interface/exp_bomb_tpl.png"
BOMB_ROI = (100, 1080, 740, 1290)
AF_STOP = "workflows/bomb_interface/autofire_stop_tpl.png"
AF_AUTO = "workflows/bomb_interface/autofire_auto_tpl.png"
AF_ROI = (60, 1040, 200, 1110)
AF_SLOT = {name: f"workflows/bomb_interface/autofire_slot_{name}_tpl.png"
           for name in ("exp", "plenty", "transmuter", "mega", "infinity", "founders", "veinmorph")}
                                                          # cut with auto-fire on (icon dimmed when off);
                                                          # veinmorph: from the live slot frame of 2026-12-06
                                                          # 23:56 (1.00; other bombs' templates <= 0.46 on it)
# 2026-12-11: the Exp template's left edge holds the background it was cut on;
# on a yellow floor it scored 0.68 (switches "not confirmed" for minutes). The
# icon interior (live frame temp/autofire_unconfirmed_exp.png, 1.00; <= 0.65 on
# the other slot templates, Megabomb highest) is a second variant.
AF_SLOT_VARIANTS = {"exp": ("workflows/bomb_interface/autofire_slot_exp_icon_tpl.png",)}
AF_BOMBS = {"exp": (412, 1231), "plenty": (320, 1231), "transmuter": (681, 1231),
            "mega": (501, 1231), "infinity": (591, 1231), "founders": (501, 1131),
            "veinmorph": (591, 1131)}                     # unlocked 2026-12-06: row 1, right of Founders
AF_NAMES = BOMB_NAMES
# The Veinmorpher's panel icon (1.00 on its slot, <= 0.40 on the others): its
# count is read only when the icon is there.
VEIN_ICON = "workflows/bomb_interface/veinmorph_bomb_tpl.png"
VEIN_ICON_ROI = (541, 1081, 641, 1171)
VEIN_ICON_THR = 0.7       # a recharge timer may cover part of the icon
STAR_PREFER_DEFAULT = "19-24"   # the floor manager's star_floor prefer_floors
# The policy constants live with the pure rules in features/bomb_policy.py.
EARLY_BOMBS = bp.EARLY
DESTRUCT_BOMBS = bp.DESTRUCT            # owner 2026-12-04: deep floors, Founders when both are empty
DESTRUCT_RESUME = bp.DESTRUCT_RESUME    # back from Founders at this many times BOMB_DESTRUCT_MIN
EXCESS = bp.EXCESS         # tier count / resource_min standing for settings.BOMB_EXCESS
EXP_FLOOR_TIERS = bp.EXP_FLOOR_TIERS  # Exp charges >= c: fire from floor f
# Bombs that fire while they have charges start only from BOMB_EXCESS_RANGE
# charges (bomb_policy.buffered; was EXP_START_MIN 100 for the Exp Bomb, where
# 2026-12-04 a regenerated charge or two flipped Plenty -> Exp each minute).
EXP_TIER_HYST = bp.EXP_TIER_HYST  # keep firing until the stock is this far below the tier
                          # (the excess tier: settings.BOMB_EXCESS_RANGE)
AF_SLOT_ROI = (60, 970, 160, 1050)
AF_SLOT_THR = 0.7   # the slot's spark animates: the Exp slot scored 0.799 (2026-12-04), others <= 0.52

_applied = None        # bomb this bot put on auto-fire (None = unknown)
# Farming a targeted upgrade (owner 2026-12-03 23:10: only one Plenty / Exp /
# Transmuter applies per rock set, more are wasted). The game's auto-fire
# fires about 1.3 charges/s (measured 23:07 on floor 44, Transmuter 599 ->
# 514 in 60 s) while a floor-44 rock set lasts minutes, so it emptied the
# Transmuter bank in ~10 min. Instead, auto-fire stays off and each check
# switches it on for FARM_PULSE_ON_S per bomb: one charge each (0.3 s and
# 1.5 s both fired exactly one, 2026-12-03).
FARM_PULSE_ON_S = 0.6
FARM_PULSE_EVERY_S = 50.0
_last_pulse = 0.0
_max_floor = None      # deepest floor reached in this run (floor panel)
_floor_checked = 0.0
PANEL_RECHECK_S = 120.0
_buff_misses = 0
_buff_parked = False   # parked on a star floor for the star buff in a prestige run
_world1_done = False   # World 1 cleared in this run
# Floor priority modes (owner 2026-12-05, settings FLOOR_PRIORITY): the
# step's internal mode for each setting value.
_climb_logged = False  # climb_floor() reached was logged this run
FLOOR_PRIORITY_MODES = {"progression": "after_world1", "stars": "always", "contracts": "buff_only",
                        "leveling": "off", "veinmorph": None, "pets": "after_world1",
                        "happybot": "after_world1", "delve_stars": None, "platinize": "always"}
_vein_stars = False     # "veinmorph" priority: star tracking now (Veinmorpher in excess)


def floor_priority():
    """settings.FLOOR_PRIORITY as the strategy's floor mode (progression |
    stars | contracts | leveling | veinmorph | pets | happybot | delve_stars);
    active_priority() resolves veinmorph, pets, happybot and delve_stars."""
    from features.policy import strategy
    return strategy.current().floor_mode


def mode_prestige_level():
    """The floor mode's own prestige level: HAPPYBOT_PRESTIGE_LEVEL in
    happybot, PETS_PRESTIGE_LEVEL in pets, else 0 (the XP rules decide).
    Phase 1 delegate; detect_level reads prestige.mode_level."""
    from features.policy import strategy
    return strategy.current().prestige.mode_level


def happybot_tiers():
    """Exp tiers in happybot mode: from HAPPYBOT_EXP_FLOOR with the standard
    buffer, from HAPPYBOT_EXP_EXCESS_FLOOR while the stock is in excess
    (BOMB_EXCESS). A charge's extra XP grows with the floor's own XP, so
    a short stock waits for deeper floors; a surplus starts earlier."""
    def _int(key, default):
        try:
            return max(1, int(getattr(s, key, default)))
        except (TypeError, ValueError):
            return default
    return ((0, _int("HAPPYBOT_EXP_FLOOR", 30)), (EXCESS, _int("HAPPYBOT_EXP_EXCESS_FLOOR", 22)))


def exp_gate_open(floor, record=None):
    """May the Exp Bomb fire now? Happybot mode: on a floor at least the
    stock's happybot tier floor (floor or charges unknown: only if the Exp
    Bomb is already applied). Every other mode: the
    Exp Gain gate (features/econ.exp_gain_ready, owner 2026-12-09).

    `record` is the strategy record the caller already read, so one decision
    cannot mix two presets across a switch (review follow-up 5, CR F4)."""
    record = record or policy.current()
    if record.floor_mode == "happybot":
        if floor is None:
            # 2026-12-11 11:16-11:20: the floor read stuck at 29 while the climb
            # passed 30-38, so Exp waited until floor 39. Exp is no destructive
            # bomb: on a guessed floor the run's deepest floor decides.
            try:
                from features import econ
                floor = econ.deepest_floor() or None
            except Exception:
                floor = None
        elif buff_parked():
            # A star-buff park holds a shallower sign floor (15:01 run: 6.7 min
            # on 29 with the Veinmorpher, levels stalled 130 -> 137). The
            # climb already reached deeper: the run's deepest floor decides.
            try:
                from features import econ
                floor = max(floor, econ.deepest_floor() or 0)
            except Exception:
                pass
        if floor is None or _last_exp_count is None:
            return _applied == "exp"    # floor or count unknown: keep what is applied
        hyst = bp.EXP_TIER_HYST if _applied == "exp" else 0
        return floor >= exp_min_floor(_last_exp_count, happybot_tiers(), hyst)
    from features import econ
    # owner 2026-12-15: the strategy's Exp Gain level gates the bomb, not the
    # buying target EXP_GAIN_TARGET
    try:
        after = record.bombs.exp.after_exp_gain
    except AttributeError:
        after = econ.target()
    return econ.exp_gain_at_least(after)


def active_priority(log=None):
    """The floor priority in force. Owner 2026-12-07, "veinmorph": star
    tracking (stars) while the Veinmorpher's stock is in excess (BOMB_EXCESS,
    kept down to BOMB_EXCESS - BOMB_EXCESS_RANGE), else delving floors
    (contracts: Deep Delve contract jumps, star floor only with the buff).
    Owner 2026-12-12, "delve_stars": the same Veinmorpher rule first, then
    Deep Delve while it is live (delve_on), else star tracking.
    An unread count keeps the last choice."""
    mode = policy.current().floor_mode
    if mode in ("pets", "happybot"):
        return "progression"    # pets / happybot differ in the prestige, the buys and the Exp Bomb
    if mode not in ("veinmorph", "delve_stars", "contracts"):
        return mode
    # Owner 2026-12-12: in plain "contracts" too, a Veinmorpher in excess
    # pre-empts Deep Delve / contract holds (star floors for it), as in
    # veinmorph and delve_stars.
    if _vein_excess(log):
        return "stars"
    if mode == "delve_stars":
        # Owner 2026-12-12: "Turn on contracts deep dive. When that isn't active
        # set star chasing on (which implicitly does the next target vein
        # collection)": Deep Delve's contract jumps while Plenty / the
        # Transmuter is in excess (delve_on), else follow star floors.
        return "contracts" if delve_on() else "stars"
    return "contracts"


def _vein_excess_now():
    """The threshold test alone, no state: the count against `excess()`, with
    the hysteresis floor while the latch is on. An unread count keeps the latch."""
    ex, ex_range = excess()
    count = _last_vein
    if count is None:
        return _vein_stars
    return count >= (ex - ex_range if _vein_stars else ex)


def vein_excess_peek():
    """A pure read of the Veinmorpher excess latch (review follow-up 2): the
    answer `_vein_excess()` would latch, computed without assigning
    `_vein_stars` and without logging. The shadow beliefs use this; the live
    callers keep the mutating path."""
    return _vein_excess_now()


def _vein_excess(log=None):
    """The Veinmorpher's stock is in excess (hysteresis, last choice while
    unread). Moving: it latches `_vein_stars` and logs the transition."""
    global _vein_stars
    now = _vein_excess_now()
    count = _last_vein
    if count is not None and now != _vein_stars:
        ex, ex_range = excess()
        _vein_stars = now
        (log or bot_log)(f"[FLOORS] floor priority {policy.current().floor_mode} -> "
                         + (f"stars (Veinmorpher {count} in excess, >= {ex})" if now
                            else f"Veinmorpher {count} below {ex - ex_range}: no longer star floors for it"))
    return _vein_stars


def vein_yield(peek=False):
    """Owner 2026-12-12 ("allow veinmorpher use when in excess by moving to a
    suitable floor"): in "delve_stars" a targeted upgrade gives up its farm
    floor while the Veinmorpher is in excess, so star tracking can take the
    miner to a floor where the Veinmorpher fires. `peek=True` is the pure read
    the shadow beliefs use (no latch move, no log).

    Retired 2026-12-16 (owner, "Target beats excess"): an armed target keeps
    its farm floor over an excess Veinmorpher; only the star buff makes it
    yield (target_yield). Always False; the callers keep their plumbing."""
    return False


def target_yield():
    """Why a targeted upgrade gives up its farm floor now, or "": the star
    buff runs (owner 2026-12-12, "apply fix as standard": star tracking goes
    before target farming while the buff is on, every floor mode). Owner
    2026-12-16: an excess Veinmorpher no longer makes it yield (vein_yield).
    Owner 2026-12-27 ("It blocks targets"): only while a star floor can take
    the miner. With every known sign at its cap nothing parks, so yielding
    left the miner to the climb for the whole buff.

    Owner 2026-12-27 ("Targets don't need to yield to star buff when star
    follow is not toggled on"): and only while a star activity is switched on
    at all. `star_floor_ready()` asks whether a star floor COULD take the
    miner -- it reads the sign list and STAR_CHASE_MAXED -- not whether
    anything is allowed to move it there. With `activities.star_park` and
    `activities.star_follow` both off nothing ever claims a star floor, so the
    target was giving up its floor for the whole buff to no one. The claim
    table already had this gate (`features/policy/activities.py` target_farm,
    commit 633c76cf); this is the workflow-side yield, which did not.
    Both activities are checked, not `star_follow` alone: `star_park` outranks
    `target_farm` in the claim table, so while it is on the target cannot farm
    anyway and a yield here keeps the two answers agreeing."""
    acts = policy.current().activities      # unguarded, as elsewhere in this module:
    if "star_park" not in acts and "star_follow" not in acts:   # star_floor_ready() reads it too
        return ""
    if star_buff_active() and star_floor_ready():
        return "the star buff is on"
    return ""


def chase_maxed():
    """settings.STAR_CHASE_MAXED (live; owner 2026-12-27, for super stars)."""
    return bool(getattr(s, "STAR_CHASE_MAXED", False))


def star_target(maxed_ok=False):
    """The star floor of the last panel read worth going to now, or None: none
    known, all above STAR_MAX_FLOOR, or every one at its level cap (unless
    `maxed_ok`)."""
    cap = star_max_floor()
    usable = [f for f in _sign_floors if cap is None or f <= cap]
    if active_priority() not in ("stars", "platinize"):
        usable = [f for f in usable if f >= 19]     # a buff park's floor minimum (activities.star_park)
    return pick_sign(usable, star_prefer(STAR_PREFER_DEFAULT)[0], maxed_ok) if usable else None


def signs_outgrown():
    """Only maxed stars are known and the run is deeper than when they were
    read: a better star floor may show by now (the panel lists reached floors)."""
    return bool(_sign_floors) and (_max_floor or 0) > _sign_read_max and star_target() is None


def signs_incomplete():
    """The last read lacks a star that must be on a reached floor
    (`_missing_signs`), and nothing else on it is worth going to."""
    return _sign_missing and star_target() is None


def star_floor_ready():
    """During a star buff a star floor can take the miner: one to go to (a
    maxed one with STAR_CHASE_MAXED), or the current park (kept with an empty
    list, activities.star_park)."""
    if star_target(chase_maxed()) is not None:
        return True
    return bool(getattr(state, "star_floor_active", False)) and _parked_floor is not None \
        and not _sign_floors


def star_sign_possible():
    """A sign below its cap may show on a floor reached this run. False saves
    the panel visits that could only find maxed stars: Orion, the last sign
    with levels left, shows on floors 65-75 only (zodiac.SIGHTING_FLOORS).
    With STAR_CHASE_MAXED a maxed star is worth finding during a star buff."""
    if chase_maxed() and star_buff_active():
        return True
    from features import zodiac
    cap = star_max_floor()
    top = min((v for v in (_max_floor, cap) if v is not None), default=None)
    maxed = zodiac.maxed_signs()
    return any(top is None or min(zodiac.SIGHTING_FLOORS.get(name, (1,))) <= top
               for name in zodiac.SIGNS if name not in maxed)


def floor_waiter():
    """Who waits for the floor, or "" (owner 2026-12-12 via the coordinator):
    a contract jump is not granted the NEXT 45 s hold while a targeted upgrade
    is armed (also before it reaches its farm floor), the star buff waits to
    park, or the Veinmorpher in excess wants a star floor. A running hold is
    not cut (contracts_delve checks this before it jumps)."""
    from features import targets
    if getattr(state, "target_hold", "") or targets._armed:
        return f"target {getattr(state, 'target_hold', '') or 'armed'} waits for its floor"
    if star_buff_active():
        return "the star buff waits for a star floor"
    if _vein_excess():
        return "the Veinmorpher in excess waits for a star floor"
    return ""


def climb_floor():
    """Progression mode climbs to this floor before following the star
    floors (settings STAR_CHASE_FROM_FLOOR; owner 2026-12-05: the first World
    2 range, 48, now that the World 1 veins are upgraded; was 42)."""
    try:
        return max(1, int(getattr(s, "STAR_CHASE_FROM_FLOOR", 48)))
    except (TypeError, ValueError):
        return 48


def climb_done():
    return (_max_floor or 0) >= climb_floor()
_parked_final = False  # parked on a star floor for the rest of the run (after_world1)
_last_exp_count = None     # last Exp charge count read (kept across prestiges)
_last_early = {}           # last Plenty / Transmuter charge counts read
_last_destruct = {}        # last Mega / Infinity charge counts read
_last_vein = None          # last Veinmorpher charge count read
_delve_live = False        # Deep Delve past its resource threshold (hysteresis)
# What the last manage_autofire() decided (features/arbiter.py shadow mode
# compares it with the arbiter). Record only: nothing here reads it back.
last_trace = {}
_panel_read_ts = 0.0       # when the bomb counts were last read (record only, for beliefs)
# Phase 3c: the Decision whose bomb manage_autofire actuated in its last check
# (None: the check did not decide, e.g. the farm pulse or a table error).
# arbiter.shadow_check journals it with the trace of that check.
_decision_check = 0            # manage_autofire calls so far
_decision_published = -1       # the check whose decision `last_decision` holds
last_decision = None           # (Decision, beliefs) or None
last_decision_ts = 0.0         # when that decision was made (a consumer on
                               # its own thread waits on a stale one: features
                               # /transmute_hold.py's HAND_MAX_AGE_S)
ARBITER_FALLBACK_LOG_S = 600.0
_arbiter_fallback_logged = 0.0
_hold_seen = (None, 0.0)        # (the last published decision's hold hand or None, when)
HOLD_RUNNING_MAX_AGE_S = 90.0   # = transmute_hold.HAND_MAX_AGE_S: older counts as not running


def hold_running(now=None):
    """The transmute hold already runs (owner 2026-12-13, stocks.start): the
    last published decision carried a hold hand, at most
    HOLD_RUNNING_MAX_AGE_S ago. A check that publishes no decision does not
    touch it (review P3, PR #27): one skipped check must not end a hold that
    spends its stock below stocks.start. Read before this check decides."""
    hand, ts = _hold_seen
    now = time.time() if now is None else now
    return bool(hand) and now - ts <= HOLD_RUNNING_MAX_AGE_S


def hold_pulse(now=None):
    """The bomb transmute+pulse pulses by hand while its hold runs (the press
    hand of the last published decision, as fresh as `hold_running`), else
    None. Owner 2026-12-13: the suit rows count it as a bomb in use, like the
    auto-fire bomb. The long modes' held Transmuter is no pulse."""
    hand, _ts = _hold_seen
    if not hold_running(now) or not isinstance(hand, dict) or hand.get("style") != "press":
        return None
    return hand.get("bomb")


DELVE_WORKFLOW = "contracts_delve"


def excess():
    """(BOMB_EXCESS, BOMB_EXCESS_RANGE): the owner's "we have excess" count."""
    return int(getattr(s, "BOMB_EXCESS", 1050)), int(getattr(s, "BOMB_EXCESS_RANGE", 100))
_parked_floor = None   # star floor the bot moved to
_sign_looked = 0.0     # last floor panel look for star floors
_sign_floors = ()      # the star floors on the last panel read (shadow beliefs)
_sign_floors_ts = 0.0  # when that read happened
_sign_read_max = 0     # the deepest floor reached when the signs were read
_sign_missing = False  # that read lacked a star that must be there (_missing_signs)
_sign_names = {}       # {star floor: zodiac sign or None} from the same read (STAR_SIGN)
SIGN_RECHECK_S = 600.0
# A look whose panel did not open is retried after this, not SIGN_RECHECK_S:
# 2026-12-18 the first look after a restart failed silently and the next was
# not due for 10 min, so a star buff ran out with no star floor known.
SIGN_RETRY_S = 60.0


def reset_after_prestige():
    """A prestige puts the miner back on floor 1: re-evaluate everything."""
    global _applied, _max_floor, _floor_checked, _world1_done, _parked_final, _buff_misses
    global _parked_floor, _sign_looked, _climb_logged, _buff_parked
    global _sign_floors, _sign_floors_ts, _sign_names, _sign_missing
    global last_decision, last_decision_ts, _last_decide_line, _hold_seen
    _applied = None
    _hold_seen = (None, 0.0)
    last_decision = None
    last_decision_ts = 0.0
    _last_decide_line = ""
    last_trace.clear()
    _buff_parked = False
    _max_floor = None
    _floor_checked = 0.0
    _world1_done = False
    _climb_logged = False
    _parked_final = False
    _buff_misses = 0
    _parked_floor = None
    _sign_looked = 0.0
    _sign_floors = ()
    _sign_floors_ts = 0.0
    _sign_names = {}
    _sign_missing = False
    # The phase 4a claim memory belongs to the run: a contract hold from the
    # old run must not claim a floor in the new one.
    state.policy_claims = {}
    # Without this the floor Auto guard stayed suspended on floor 1 after a
    # prestige until the buff ran out (8 minutes lost, 2026-12-03 11:42).
    state.star_floor_active = False
    # Phase 4b: the floor actuator's hold belongs to the old run too; the
    # next floor-manager tick publishes the new claim.
    state.floor_claim = None
    state.floor_claim_activity = ""
    state.floor_claim_hold = False


def final_stretch():
    """True once the run's last stretch has begun: World 1 is cleared (the
    rest is World 2's few floors), or the miner is parked on a star floor for
    the rest of the run. Before that, levels can still speed up (the Exp Bomb
    from floor 38 on), so the prestige check waits longer. In prestige runs
    (2026-12-07) the climb floor instead of World 1: floors 43-48 still
    insta-clear with rising XP per ore, and the 5% rule at floor 42 ended a
    third of the night's runs at level ~125 after ~19 min."""
    if policy.current().prestige.rule != "never":
        return climb_done() or _parked_final
    return _world1_done or _parked_final


def on_star_floor(gray):
    """The HUD shows the telescope + sign box (only on a zodiac floor)."""
    return _found(gray, TELESCOPE, TELESCOPE_ROI, 0.85)["found"]


# Sign rotation seen on the mine (owner 2026-12-13: "Implement your
# suggestion" - read the signs right after a rotation instead of up to
# SIGN_RECHECK_S later). The game moves the zodiac signs every ~10 min ("Next
# Online Star Rotation" in the Stars menu). Passive, no menu visit (owner
# preference): parked on a star floor, the HUD box beside the telescope shows
# that floor's sign glyph (2026-12-13 frame: telescope at (28, 540), glyph at
# x 48-82, y 526-552). After a rotation the box is gone (no sign there any
# more) or shows another glyph. ROTATION_FRAMES distinct frames in a row
# saying so mark the rotation; the next floor check re-reads the panel.
HUD_GLYPH_DX = (20, 54)     # glyph box x offsets from the telescope match centre
HUD_GLYPH_DY = (-14, 12)    # ... and y offsets
HUD_GLYPH_SAME = 0.7        # TM_CCOEFF_NORMED to the remembered glyph: at least this = the same sign
ROTATION_FRAMES = 2
_hud_sign = {"floor": None, "ref": None, "cand": None, "misses": 0, "frame_ts": 0.0, "rotated": False}


def hud_sign_crop(img_bgr, gray=None):
    """The sign glyph beside the HUD telescope, or None (no telescope box)."""
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY) if gray is None else gray
    hit = _found(gray, TELESCOPE, TELESCOPE_ROI, 0.85)
    if not hit["found"]:
        return None
    cx, cy = int(hit["cx"]), int(hit["cy"])
    x1, x2 = max(0, cx + HUD_GLYPH_DX[0]), cx + HUD_GLYPH_DX[1]
    y1, y2 = max(0, cy + HUD_GLYPH_DY[0]), cy + HUD_GLYPH_DY[1]
    crop = img_bgr[y1:y2, x1:x2]
    return crop if crop.size else None


def note_hud_sign(img_bgr, floor, ts):
    """Feed one mine frame taken while parked on star floor `floor` (exact).
    Returns True once ROTATION_FRAMES frames in a row (distinct capture
    times) show the box gone or another glyph than the one remembered after
    parking. A new floor restarts the memory; `sign_rotation_seen()` reads
    and clears the result."""
    st = _hud_sign
    if img_bgr is None or floor is None:
        return False
    if st["floor"] != floor:
        st.update(floor=floor, ref=None, cand=None, misses=0, frame_ts=0.0, rotated=False)
    if ts <= st["frame_ts"]:
        return st["rotated"]
    st["frame_ts"] = ts
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    if not on_mine(gray):
        return st["rotated"]
    crop = hud_sign_crop(img_bgr, gray)
    if st["ref"] is None:
        # Two frames in a row must agree before the glyph becomes the
        # reference, so an overlay on one frame cannot set a wrong one.
        if crop is not None and st["cand"] is not None and _same_glyph(crop, st["cand"]):
            st["ref"] = st["cand"]
        st["cand"] = crop.copy() if crop is not None else None
        return st["rotated"]
    same = crop is not None and _same_glyph(crop, st["ref"])
    st["misses"] = 0 if same else st["misses"] + 1
    if st["misses"] >= ROTATION_FRAMES:
        st["rotated"] = True
    return st["rotated"]


def _same_glyph(a, b):
    return a.shape == b.shape and float(cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED)[0][0]) >= HUD_GLYPH_SAME


def sign_rotation_seen():
    """A sign rotation was seen on the parked floor since the last panel
    read (a successful read clears it, `_read_sign_panel`; a read blocked by
    a pause or a floor trip leaves it set, so it happens when it can)."""
    return bool(_hud_sign["rotated"])


def sign_rotation_check(frame):
    """Watcher check on a frame from features/watch_loop.py: while parked on
    an exactly read star floor, watch its HUD sign box; on the first frame
    that marks a rotation return a hit (the floor_manager trigger is urgent,
    and workflows._star_signs_due then makes the sign read due). Never raises."""
    try:
        if not getattr(state, "star_floor_active", False) or _parked_floor is None:
            return None
        from features import detect_floor
        here = detect_floor.known_floor()
        if here is None or int(here) != int(_parked_floor):
            return None
        was = _hud_sign["rotated"]
        if note_hud_sign(frame.img, int(_parked_floor), float(frame.ts)) and not was:
            bot_log(f"[FLOORS] the sign on floor {_parked_floor} changed (rotation seen on the HUD) "
                    "-> floor_manager hit", "TXT")
            return f"sign rotation on floor {_parked_floor}"
    except Exception:
        pass
    return None


def _found(gray, tpl, roi, thr):
    return find_template(gray, tpl, roi=roi, threshold=thr)


def _gray(img):
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img is not None else None


def _wait_template(screen, sleep, tpl, roi, timeout_s, want=True, thr=0.85):
    """Fresh frames until `tpl` is (want) or is no longer (not want) in `roi`,
    at most `timeout_s` - the old fixed wait, so a slow game is no slower.
    READ ONLY: never taps, never fails. Returns (last frame, matched)."""
    def state(img):
        gray = _gray(img)
        return gray is not None and bool(_found(gray, tpl, roi, thr)["found"]) == bool(want)
    return poll_frames(screen, state, timeout_s, sleep=sleep)


def on_mine(gray):
    return (_found(gray, HUD_UP, HUD_ROI, 0.85)["found"]
            or _found(gray, HUD_UP_TOP, HUD_ROI, 0.85)["found"])


def deepest_floor(gray):
    return not _found(gray, HUD_DOWN, HUD_ROI, 0.85)["found"]


def sign_floors(img_bgr):
    """Floors with a zodiac icon on the open World 1 floor panel."""
    b, g, r = (img_bgr[..., i].astype(int) for i in range(3))
    teal = (np.abs(b - 128) <= 20) & (np.abs(g - 128) <= 20) & (r <= 40)
    floors = []
    for col, (x1, x2) in enumerate(SIGN_X):
        for row in range(FLOOR_ROWS):
            y = int(round(FLOOR_ROW0_Y + row * FLOOR_PITCH))
            if int(teal[y - 25:y + 25, x1:x2].sum()) >= 150:
                floors.append(2 * row + 1 + col)
    return sorted(floors)


def sign_map(img_bgr, offset=0, unknown=None):
    """{floor + offset: sign name or None} for the zodiac icons on the open
    floor panel tab (features/zodiac.py reads the glyph). `unknown` (a list)
    collects the floors whose glyph has no labelled crop; their crops are kept
    for labelling."""
    from features import zodiac
    mask = zodiac.teal_mask(img_bgr)
    out = {}
    for col, (x1, x2) in enumerate(SIGN_X):
        for row in range(FLOOR_ROWS):
            y = int(round(FLOOR_ROW0_Y + row * FLOOR_PITCH))
            crop = zodiac.icon(img_bgr, x1, x2, y, mask)
            if crop is None:
                continue
            floor = 2 * row + 1 + col + offset
            name, _score = zodiac.classify(crop)
            out[floor] = name
            if name is None:
                zodiac.save_unknown(crop, floor)
                if unknown is not None:
                    unknown.append(floor)
    return out


# The floor panel's tab content animates in: the tab button turns green (and
# `_show_tab` returns) before the list has finished drawing. On such a frame
# another element overlaps a sign box, a box is clipped to a sliver, or a box
# is missing altogether. Live 2026-12-25: 10 of 43 sign reads had unread
# glyphs, the overlaid ones scoring 0.61-0.76 against the right sign where a
# settled glyph scores >= 0.97, and two of those reads listed 13 star floors
# instead of 14. The Currencies panel behaves the same way and already waits
# for a settled frame (features/currency_panel.py settled_frame).
SIGN_SCAN_Y = (int(FLOOR_ROW0_Y) - 25, int(FLOOR_ROW0_Y + FLOOR_ROWS * FLOOR_PITCH) + 25)
SIGN_SETTLE_S = 1.0        # at most; then the last frame is read as before
SIGN_SETTLE_STEP_S = 0.12


def sign_columns_same(a, b):
    """True when two frames draw the sign columns identically (the strips the
    zodiac boxes live in, not the whole panel: the zone banners next to them
    hold animated artwork)."""
    if a is None or b is None or a.shape != b.shape:
        return False
    y1, y2 = SIGN_SCAN_Y
    return all(np.array_equal(a[y1:y2, x1:x2], b[y1:y2, x1:x2]) for x1, x2 in SIGN_X)


def settled_sign_frame(screen, sleep, first=None):
    """A frame of the open floor panel tab whose sign columns are unchanged
    from the frame before, so its boxes are fully drawn.

    Falls back to the last frame seen (or `first`) when nothing settles within
    SIGN_SETTLE_S, so a panel that never stands still is read exactly as it
    was before this wait existed. READ ONLY: never taps."""
    last = [first]

    def same(img):
        before, last[0] = last[0], img
        return sign_columns_same(before, img)
    img, settled = poll_frames(screen, same, SIGN_SETTLE_S, step_s=SIGN_SETTLE_STEP_S, sleep=sleep)
    if settled:
        return img
    bot_log(f"[FLOORS] the panel's sign columns were still being drawn after "
            f"{SIGN_SETTLE_S:.1f}s; reading them anyway", "TXT")
    return last[0] if last[0] is not None else first


def _blobs(mask, roi, w=(60, 130), h=(30, 50), area=1500):
    x1, y1, x2, y2 = roi
    sub = np.zeros(mask.shape, np.uint8)
    sub[y1:y2, x1:x2] = mask[y1:y2, x1:x2]
    count, _l, stats, cents = cv2.connectedComponentsWithStats(sub, 8)
    return [(int(cents[i][0]), int(cents[i][1])) for i in range(1, count)
            if w[0] <= stats[i][2] <= w[1] and h[0] <= stats[i][3] <= h[1] and stats[i][4] >= area]


def panel_deepest(img_bgr):
    """On the open floor panel: True when the current floor (green button)
    is the last floor of the last unlocked world tab, False when not, None
    when the current floor is not on the shown tab."""
    b, g, r = (img_bgr[..., i].astype(int) for i in range(3))
    green = ((g > 150) & (g > r + 60) & (g > b + 60)).astype(np.uint8)
    red = ((r > 130) & (r > g + 70) & (r > b + 70)).astype(np.uint8)
    dark = ((r < 60) & (g < 40) & (b < 30) & (r > b)).astype(np.uint8)  # locked tabs (11, 8, 42 BGR)
    tabs_roi = (540, 115, 860, 155)
    sel = _blobs(green, tabs_roi, w=(25, 70), h=(25, 45), area=500)
    open_tabs = _blobs(red, tabs_roi, w=(25, 70), h=(25, 45), area=500) + sel
    if not sel:
        return None
    grid = (280, 160, 780, 1270)
    current = _blobs(green, grid)
    buttons = _blobs(red, grid) + current
    if not current:
        return None
    last = max(buttons, key=lambda p: (p[1] // 20, p[0]))
    return sel[0][0] >= max(x for x, _y in open_tabs) and current[0] == last


def tab_open(img_bgr, world):
    """On the open floor panel: the `world` tab is unlocked (a red or green
    tab button; a locked tab is near-black)."""
    if world < 1 or world > len(WORLD_TABS):
        return False
    b, g, r = (img_bgr[..., i].astype(int) for i in range(3))
    green = ((g > 150) & (g > r + 60) & (g > b + 60)).astype(np.uint8)
    red = ((r > 130) & (r > g + 70) & (r > b + 70)).astype(np.uint8)
    tabs_roi = (540, 115, 860, 155)
    x = WORLD_TABS[world - 1][0]
    return any(abs(cx - x) <= 20 for cx, _cy in
               _blobs(red, tabs_roi, w=(25, 70), h=(25, 45), area=500)
               + _blobs(green, tabs_roi, w=(25, 70), h=(25, 45), area=500))


def world_has_floors(img_bgr):
    """On the open floor panel: the shown world tab has floor buttons (False
    on a locked world: "Clear Floor 42 To Proceed")."""
    b, g, r = (img_bgr[..., i].astype(int) for i in range(3))
    green = ((g > 150) & (g > r + 60) & (g > b + 60)).astype(np.uint8)
    red = ((r > 130) & (r > g + 70) & (r > b + 70)).astype(np.uint8)
    grid = (280, 160, 780, 1270)
    return bool(_blobs(red, grid) or _blobs(green, grid))


def floor_button(floor):
    row, col = (floor - 1) // 2, (floor - 1) % 2
    return FLOOR_X[col], int(round(FLOOR_ROW0_Y + row * FLOOR_PITCH))


def panel_max_floor(img_bgr):
    """On the open floor panel: the deepest floor reached in this run (the
    panel lists only reached floors), or None when unreadable. A World 2 tab
    adds 42 (World 1 is floors 1-42), a World 3 tab 72 (2026-12-20: the old
    "42 per world" put floor 74 at 86)."""
    b, g, r = (img_bgr[..., i].astype(int) for i in range(3))
    green = ((g > 150) & (g > r + 60) & (g > b + 60)).astype(np.uint8)
    red = ((r > 130) & (r > g + 70) & (r > b + 70)).astype(np.uint8)
    sel = _blobs(green, (540, 115, 860, 155), w=(25, 70), h=(25, 45), area=500)
    buttons = _blobs(red, (280, 160, 780, 1270)) + _blobs(green, (280, 160, 780, 1270))
    if not sel or not buttons:
        return None
    floors = [2 * int(round((y - FLOOR_ROW0_Y) / FLOOR_PITCH)) + 1 + (1 if x > 500 else 0) for x, y in buttons]
    return max(floors) + world_offset(_tab_world(sel[0][0]))


def panel_current_floor(img_bgr):
    """On the open floor panel: the current floor (green button) on the
    shown world tab, or None when it is on another tab."""
    b, g, r = (img_bgr[..., i].astype(int) for i in range(3))
    green = ((g > 150) & (g > r + 60) & (g > b + 60)).astype(np.uint8)
    sel = _blobs(green, (540, 115, 860, 155), w=(25, 70), h=(25, 45), area=500)
    current = _blobs(green, (280, 160, 780, 1270))
    if not sel or not current:
        return None
    x, y = current[0]
    floor = 2 * int(round((y - FLOOR_ROW0_Y) / FLOOR_PITCH)) + 1 + (1 if x > 500 else 0)
    return floor + world_offset(_tab_world(sel[0][0]))


def panel_world(img_bgr):
    """On the open floor panel: the world of the shown tab (1, 2 or 3), or None
    when the tab selection is unreadable. Same formula as panel_max_floor."""
    b, g, r = (img_bgr[..., i].astype(int) for i in range(3))
    green = ((g > 150) & (g > r + 60) & (g > b + 60)).astype(np.uint8)
    sel = _blobs(green, (540, 115, 860, 155), w=(25, 70), h=(25, 45), area=500)
    if not sel:
        return None
    return _tab_world(sel[0][0])


def _tab_world(x):
    """The world of the selected (green) tab at x: the tabs are 76 px apart."""
    return 1 + int(round((x - WORLD1_TAB[0]) / float(WORLD2_TAB[0] - WORLD1_TAB[0])))


def _read_max_floor(screen, tap, sleep, log=lambda m: None):
    global _max_floor, _floor_checked
    _floor_checked = time.time()
    img = _open_panel(screen, tap, sleep)
    if img is None:
        return None
    _note_panel(img)
    value = panel_max_floor(img)
    # The panel opens on the current floor's world; a full tab with the next
    # world's tab open means the run went deeper (2026-12-20: on floor 55 the
    # World 2 tab read 72 while 74 was reached).
    world = panel_world(img)
    while value is not None and world is not None and world < len(WORLD_TABS) \
            and value >= world_offset(world + 1) and tab_open(img, world + 1):
        tap(*WORLD_TABS[world])
        nxt, _ = poll_frames(screen, lambda im, w=world + 1: panel_world(im) == w and world_has_floors(im),
                             0.8, sleep=sleep)
        deeper = panel_max_floor(nxt) if nxt is not None else None
        if deeper is None or deeper <= value:
            break
        img, value, world = nxt, deeper, world + 1
    tap(*PANEL_CLOSE)
    poll_frames(screen, lambda frame: on_mine(_gray(frame)), 0.6, sleep=sleep)
    # owner 2026-12-09 19:56: Floor Select stayed open (a tap dropped during the
    # floor Auto climb); check and close once more.
    again = screen()
    if again is not None:
        close_floor_select(cv2.cvtColor(again, cv2.COLOR_BGR2GRAY), screen, tap, sleep)
    if value is not None:
        _max_floor = max(_max_floor or 0, value)
        if _max_floor >= WORLD1_LAST and not _world1_done:
            _mark_world1_done(log)
        if climb_done() and not _climb_logged:
            _note_climb_done(log)
    return value


def sync_max_floor(log=lambda m: None):
    """Passive deepest floor (FLOOR_PANEL_READ off): the deepest exact floor
    of this run (floor banners, Floor Select reads by other steps, floor taps;
    features/econ.py keeps it with the run, so it survives a restart)."""
    global _max_floor
    try:
        from features import econ
        deepest = int(econ.deepest_floor() or 0)
    except Exception:
        return _max_floor
    if deepest > (_max_floor or 0):
        _max_floor = deepest
        if _max_floor >= WORLD1_LAST and not _world1_done:
            _mark_world1_done(log)
        if climb_done() and not _climb_logged:
            _note_climb_done(log)
    return _max_floor


def slot_bomb(gray):
    """The bomb shown in the auto-fire slot: the best-scoring slot template
    at AF_SLOT_THR or above, else None (the Exp template also scores 0.78 on
    the Megabomb, so a single template above the threshold is not proof)."""
    best, score = None, AF_SLOT_THR
    for name, tpl in AF_SLOT.items():
        sc = max(_found(gray, v, AF_SLOT_ROI, 0.0)["score"] for v in (tpl,) + AF_SLOT_VARIANTS.get(name, ()))
        if sc >= score:
            best, score = name, sc
    return best


def _bomb_count(img, name):
    from core.digit_reader import read_int
    cx, cy = AF_BOMBS[name]
    return read_int(img, (cx - 38, cy + 22, cx + 42, cy + 46), "cnt")


# Bomb counts that turn green while free Cherry stacks are pending (owner
# 2026-12-19; CHANGELOG 96c4efd "they turn counts green"). Not the Cherry's own
# count (it stays white; its stack count shows green above the icon), and not
# the slot the bomb rotation may leave empty.
CHERRY_TELL_SLOTS = {"gem": (139, 1131), "d20": (411, 1131), "basic": (140, 1231),
                     "chain": (232, 1231), "exp": (412, 1231), "infinity": (591, 1231),
                     "transmuter": (681, 1231)}
CHERRY_TELL_MIN = 3


def cherry_pending(img):
    """On an open bomb panel: True when free Cherry stacks are pending (at
    least CHERRY_TELL_MIN counts green and none white or yellow beyond them),
    False when as many are white or yellow, None when the frame cannot tell
    (panel closed, counts covered)."""
    from core.digit_reader import count_colour
    colours = [count_colour(img, (cx - 38, cy + 22, cx + 42, cy + 46))
               for cx, cy in CHERRY_TELL_SLOTS.values()]
    green = colours.count("green")
    plain = colours.count("white") + colours.count("yellow")
    if green >= CHERRY_TELL_MIN and green > plain:
        return True
    if plain >= CHERRY_TELL_MIN and plain > green:
        return False
    return None


def vein_count(img, gray=None):
    """Veinmorpher charges on an open bomb panel, None when its icon is not
    at its slot or the count is unreadable."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if gray is None else gray
    if not _found(gray, VEIN_ICON, VEIN_ICON_ROI, VEIN_ICON_THR)["found"]:
        return None
    return _bomb_count(img, "veinmorph")


def veinmorph_wanted(floor, applied=None, count=None):
    """bomb_policy.veinmorph on the settings: STAR_MAX_FLOOR, the star
    tracking preference (star_prefer) and the excess count."""
    return bp.veinmorph(floor, _last_vein if count is None else count, _applied if applied is None else applied,
                        star_max_floor(), vein_prefer(), *excess(),
                        min_floor=int(getattr(s, "VEINMORPH_MIN_FLOOR", 0) or 0))


def vein_prefer():
    """Floors where the Veinmorpher fires below its excess: the star tracking
    preference; in happybot mode (owner 2026-12-11: Exp and Veinmorpher both
    used to the full) every floor, so the slot holds the Veinmorpher whenever
    the Exp Bomb does not (VEINMORPH_MIN_FLOOR and STAR_MAX_FLOOR still apply)."""
    if policy.current().floor_mode == "happybot":
        return (1, 10 ** 6)
    return star_prefer(STAR_PREFER_DEFAULT)[0]


def parse_tiers(text):
    """"0:38,300:19,excess:1" -> [(0, 38), (300, 19), ("excess", 1)]; the
    count "excess" stands for settings.BOMB_EXCESS."""
    tiers = []
    for part in str(text or "").split(","):
        if ":" in part:
            c, f = (v.strip() for v in part.split(":", 1))
            try:
                tiers.append((EXCESS if c.lower() == EXCESS else int(c), int(f)))
            except ValueError:
                continue
    return sorted(tiers, key=lambda cf: excess()[0] if cf[0] == EXCESS else cf[0]) or list(EXP_FLOOR_TIERS)


def exp_min_floor(count, tiers=EXP_FLOOR_TIERS, hyst=0):
    """Shallowest floor the Exp Bomb may fire on with `count` charges; `hyst`
    (while it fires) lowers each tier, the excess tier by BOMB_EXCESS_RANGE."""
    return bp.exp_min_floor(count, tiers, hyst, *excess())


def current_floor():
    """The floor the miner is on (features/detect_floor.py, 2026-12-04: a
    contract jump up left the Exp Bomb firing on a low floor), else the
    parked star floor, else the deepest floor reached."""
    try:
        from features import detect_floor
        known = detect_floor.known_floor()
    except Exception:
        known = None
    if known:
        return int(known)
    if getattr(state, "star_floor_active", False) and _parked_floor:
        return _parked_floor
    return _max_floor


def _early_count():
    """Charges of the resource bomb on auto-fire, else the larger stock."""
    return bp.early_count(_applied, _last_early)


def delve_on():
    """Owner 2026-12-04: the Contracts: Deep Delve workflow is switched on
    (deep delves while overflowing with resource bombs) and the larger of
    Plenty / Transmuter is at BOMB_EXCESS; it stays live down to
    BOMB_EXCESS - BOMB_EXCESS_RANGE."""
    global _delve_live
    _delve_live = bp.delve_next("delve" in policy.current().activities, _delve_live, _last_early, *excess())
    return _delve_live


GRAINBOW_WORKFLOW = "grainbow_fire"
GRAINBOW_HOLDS = ((430, 810),)   # as mine_holds.HOLDS (owner 2026-12-11: one hold clears the field)
GRAINBOW_HOLD_MS = 600
GRAINBOW_RELEASE_S = 180.0  # pause mode left off this long after a forced release


def grainbow_hunting(floor=None):
    """Owner 2026-12-04: Grainbow hunting on cheap floors. True while the
    Grainbow workflow is on and the miner is on a floor up to
    BOMB_GRAINBOW_MAX_FLOOR (auto-fire off there: it cannot be stopped fast
    enough when a Golden Rainbow floor appears); False when the workflow is
    off, after a forced release, or on a deeper floor; None when the floor is
    only a guess (stale estimate, deepest-floor fallback): owner, "only fall
    back to safer actions", so callers then change nothing. Only a fresh
    floor (detect_floor.known_floor) or an explicit `floor` decides. The
    reaction to a paused rainbow floor does not use this gate."""
    enabled = "rainbow" in policy.current().activities
    released = time.time() < getattr(state, "grainbow_release_until", 0.0)
    if enabled and not released and floor is None:
        from features import detect_floor
        floor = detect_floor.known_floor()
    return bp.hunting(enabled, released, floor, int(getattr(s, "BOMB_GRAINBOW_MAX_FLOOR", 30)))


GRAINBOW_MAX_S = 60.0       # destruction loop limit, then the pause mode goes off
AF_BUTTON = (120, 1073)     # auto-fire Auto / Stop (same spot)

# Names for the stuck guard (core/stuck_guard.py): these helpers tap fixed
# points positionally through a caller's tap(x, y).
stuck_guard.register_points({PANEL_BUTTON: "floors:panel_button", PANEL_CLOSE: "floors:panel_close",
                             WORLD1_TAB: "floors:world1_tab", WORLD2_TAB: "floors:world2_tab",
                             AF_BUTTON: "floors:autofire_button",
                             **{xy: f"floors:select_{name}" for name, xy in AF_BOMBS.items()}})


def _rainbow_gone(screen):
    """True when two frames in a row show no rainbow (floor cleared)."""
    from features import catcher
    for _ in range(2):
        img = screen()
        if img is None or catcher.rainbow_burst(img)[0]:
            return False
    return True


GRAINBOW_SHOTS_KEEP = 300   # files in temp/grainbow (5 per instance)


def _grainbow_shot(stamp, stage, img):
    """Save one stage of a Grainbow instance (owner 2026-12-04: the Transmuter
    markers on the rocks, and the collected-resources panel top right after
    the clear, show whether the marks applied). Never raises."""
    if img is None:
        return
    try:
        out = s.TEMP_DIR / "grainbow"
        out.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(out / f"{stamp}_{stage}.png"), img)
        for old in sorted(out.glob("2*.png"))[:-GRAINBOW_SHOTS_KEEP]:
            old.unlink()
    except Exception:
        pass


RAINBOW_SAMPLES_KEEP = 600  # files per label in temp/rainbow_samples/<label>
SAMPLE_MODES = ("grainbow", "golden")   # pause modes in which only golden floors freeze


def _rainbow_label(img):
    """Owner 2026-12-06: tagged Golden Rainbow samples at no cost. In the
    G.Rainbow (or Golden) pause mode only a golden floor waits for the bombs;
    a plain rainbow floor is cleared by the drones within about a second.
    The run's first frame comes after the stream's three rainbow frames, so
    a rainbow still on it means the floor is paused: "golden"; gone means
    "cleared" (not paused). Field motion cannot tell: Deepsea floors (43-48)
    have rising bubbles, about 6k changed px over 0.3 s on a frozen field
    (2026-12-06: 24 runs mislabelled by a motion probe)."""
    from features import catcher
    if img is None:
        return None
    return "golden" if catcher.rainbow_burst(img)[0] else "cleared"


def _keep_sample(stamp, label):
    """Copy this instance's shots to temp/rainbow_samples/<label>/ (not
    rotated with temp/grainbow). Never raises."""
    try:
        import shutil
        src = s.TEMP_DIR / "grainbow"
        out = s.TEMP_DIR / "rainbow_samples" / label
        out.mkdir(parents=True, exist_ok=True)
        for f in sorted(src.glob(f"{stamp}_*.png")):
            shutil.copy2(f, out / f.name)
        for old in sorted(out.glob("2*.png"))[:-RAINBOW_SAMPLES_KEEP]:
            old.unlink()
    except Exception:
        pass


def grainbow_mark(screen, tap, sleep, log, hold=None):
    """A drone-paused (Golden) Rainbow floor, owner protocol 2026-12-04:
    Transmuter on auto-fire 0.6 s (Plenty selected meanwhile; the slot only
    follows the selection while auto-fire is off), then Plenty 0.6 s
    (Infinity selected meanwhile), auto-fire off. If the rainbow is still
    there: Infinity on auto-fire plus alternating centre holds until it is
    gone (Infinity and clicks are not scarce: no wait-and-see), then
    auto-fire off. After GRAINBOW_MAX_S the pause mode goes off for
    GRAINBOW_RELEASE_S. `hold(x, y, ms)` sends a hold. Every instance is
    logged and recorded as metric grainbow "floor|outcome|seconds|holds".
    Returns a short result.

    Owner 2026-12-05: no rainbow re-check (it cost three frames, ~1 s, and
    the response is cheap); the caller saw the rainbow. The run only checks,
    on the frame it reads the bomb panel from, that the green drone pause is
    on (a pause mode is set): without it Grainbow has no business here."""
    global _applied, _last_vein
    from features import drone_pause, metrics
    started = time.time()
    floor = current_floor()
    was = _applied               # the auto-fire bomb before the run (Veinmorpher hysteresis)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    img = screen()
    _grainbow_shot(stamp, "1_detect", img)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img is not None else None
    if gray is None:
        return "no screenshot"
    if _found(gray, BOMB_CLOSED, BOMB_TOGGLE_ROI, 0.85)["found"]:
        m = _found(gray, BOMB_CLOSED, BOMB_TOGGLE_ROI, 0.85)
        tap(m["cx"], m["cy"])
        sleep(0.8)
        img = screen()
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img is not None else None
    if gray is None or not _found(gray, EXP_BOMB, BOMB_ROI, 0.85)["found"]:
        return "bomb panel not visible"
    mode, _dist = drone_pause.classify(img)
    if mode in (None, "off"):
        return f"drone pause not on ({mode or 'button not read'})"
    sample = _rainbow_label(img) if mode in SAMPLE_MODES else None
    before = {n: _bomb_count(img, n) for n in EARLY_BOMBS}
    n = vein_count(img, gray)
    if n is not None:
        _last_vein = n
    firing = _found(gray, AF_STOP, AF_ROI, 0.85)["found"]
    # Owner 2026-12-05: while hunting, the Transmuter in excess stays on auto-fire
    # between runs (its damage is off), so its markers are already on the rocks.
    transmuter_on = firing and slot_bomb(gray) == "transmuter"
    if firing:
        tap(*AF_BUTTON)              # off first: the slot follows the selection only while off
        sleep(0.3)
    if not transmuter_on:
        tap(*AF_BOMBS["transmuter"])
        tap(*AF_BUTTON)              # Transmuter fires on the off -> on edge
        tap(*AF_BOMBS["plenty"])     # selected during the 0.6 s
        sleep(FARM_PULSE_ON_S)
        tap(*AF_BUTTON)              # Transmuter off
        _grainbow_shot(stamp, "2_transmuter_off", screen())   # its markers on the rocks
    else:
        tap(*AF_BOMBS["plenty"])
        sleep(0.2)
    suit = ""
    if sample == "golden":
        from features import catcher, drone_suits, ui_nav
        from features.policy import drones as drone_policy, facts as policy_facts
        # Phase 4d golden clear: the Plenty pair, worn before the clear fires.
        # Urgent: the clear follows within a second, so no hold applies.
        gf = policy_facts.live(floor=floor, exact=True, applied=_applied, hunting=True,
                               golden_clear=True, plenty_firing=True, strategy=policy.current(),
                               paused=bool(getattr(state, "automation_paused", False)),
                               cfg={"grainbow_pause_mode": str(getattr(s, "BOMB_GRAINBOW_PAUSE_MODE",
                                                                      "grainbow")),
                                    "farm_pulse": bool(getattr(s, "BOMB_FARM_PULSE", False))})
        suit_want, suit_urgent, suit_why = drone_policy.suit(gf)
        last_trace.update(suit_table=suit_want, suit_urgent=suit_urgent, suit_because=suit_why,
                          suit_actuate=drone_suits.protocol_actuate_enabled())
        if suit_want and drone_suits.protocol_actuate_enabled():
            rec = drone_suits.settle(screen, tap, sleep, log, suit_want, urgent=suit_urgent,
                                     blocked=("prestige" if prestige_runs() else ""))
            last_trace["suit_status"] = rec["status"]
            if "not back on the mine" in str(rec.get("why") or ""):
                # The failed visit left the Drones menu open: every read and tap
                # below would land on a menu (CodeRabbit F4 on PR #13).
                log(f"[GRAINBOW] floor {floor}: suit swap left the Drones menu open, run stopped")
                return "suit swap left the mine"
            ok = rec["status"] == "switched"
            back_img = screen()      # read anyway (back on the mine?); also shows if the pause held
            _grainbow_shot(stamp, "2b_suit_on", back_img)
            held = back_img is not None and catcher.rainbow_burst(back_img)[0]
            suit = (f", {'+'.join(suit_want)} suit " + ("on for the clear" if ok else "NOT equipped")
                    + (" (rainbow still there)" if held else " (rainbow gone after the menu: pause ended?)"))
            if ui_nav.where(back_img) != "mine":
                log(f"[GRAINBOW] floor {floor}: suit swap did not return to the mine, run stopped")
                return "suit swap left the mine"
            tap(*AF_BOMBS["plenty"])  # still selected; the bomb panel stays open across menus
            sleep(0.2)
        elif suit_want:
            # SUIT_PROTOCOL_ACTUATE off: the answer is journaled, the menu stays closed (the
            # interim pair switcher never wears the golden-clear pair: it has no urgent row).
            suit = f", {'+'.join(suit_want)} suit shadowed (SUIT_PROTOCOL_ACTUATE off)"
    tap(*AF_BUTTON)                  # Plenty fires
    tap(*AF_BOMBS["infinity"])       # ready for the destruction loop
    sleep(FARM_PULSE_ON_S)
    tap(*AF_BUTTON)                  # off
    _grainbow_shot(stamp, "3_plenty_off", screen())
    _applied = "off"
    holds, infinity, outcome = 0, False, ""
    while True:
        if _rainbow_gone(screen):
            outcome = "cleared by Infinity + holds" if infinity else "cleared by Plenty"
            break
        if time.time() - started > GRAINBOW_MAX_S:
            outcome = "timeout"
            break
        if not infinity:
            tap(*AF_BUTTON)          # Infinity on auto-fire (selected above)
            infinity = True
            log("[GRAINBOW] rainbow still there after Plenty -> Infinity on + centre holds")
        x, y = GRAINBOW_HOLDS[holds % len(GRAINBOW_HOLDS)]
        (hold or (lambda hx, hy, ms: tap(hx, hy)))(x, y, GRAINBOW_HOLD_MS)
        holds += 1
    if infinity:
        img = screen()
        if img is not None and _found(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), AF_STOP, AF_ROI, 0.85)["found"]:
            tap(*AF_BUTTON)          # Infinity off again
    for name, n in before.items():   # hunt_bomb() decides on these counts
        if n is not None:
            _last_early[name] = n
    back = ""
    vein_back = False
    if outcome != "timeout" and not getattr(state, "target_floor", None):
        # Owner 2026-12-07 ("the intended function"): the Veinmorpher goes
        # ahead of the hunting bombs, so it goes back on auto-fire after the
        # run while it qualifies; otherwise 240 runs in 100 min (star floors
        # inside the hunting range) left it firing a fraction of the time and
        # the excess (star tracking in the veinmorph priority) never drained.
        try:
            from features import detect_floor
            exact = detect_floor.known_floor()
        except Exception:
            exact = None
        vein_back = bool(veinmorph_wanted(exact, applied=was or "off"))
    if vein_back:
        tap(*AF_BOMBS["veinmorph"])
        tap(*AF_BUTTON)
        _applied = "veinmorph"
        back = f", Veinmorpher back on auto-fire ({_last_vein} charges)"
    elif outcome != "timeout" and grainbow_hunting() and star_exp():
        # Owner 2026-12-06: Exp in excess on a star floor goes back on auto-fire.
        tap(*AF_BOMBS["exp"])
        tap(*AF_BUTTON)
        _applied = "exp"
        back = ", Exp Bomb back on auto-fire (star floor, excess)"
    elif outcome != "timeout" and grainbow_hunting() and hunt_bomb() == "transmuter":
        # Owner 2026-12-05: hunting keeps the Transmuter in excess on auto-fire; put it
        # back now instead of at the floor manager's next run.
        tap(*AF_BOMBS["transmuter"])
        tap(*AF_BUTTON)
        _applied = "transmuter"
        back = ", Transmuter back on auto-fire (excess)"
    if outcome == "timeout":
        state.grainbow_release_until = time.time() + GRAINBOW_RELEASE_S
        ok = drone_pause.set_mode(screen, tap, sleep, "off", log)
        outcome = f"timeout, pause mode off for {GRAINBOW_RELEASE_S:.0f}s ({'done' if ok else 'NOT confirmed'})"
    secs = time.time() - started
    # The collected-resources panel (top right: ores, bars, veins, stars) is
    # replaced within a second on cheap floors (floor Auto races on): shoot
    # at once and 0.7 s later (2026-12-04 21:29: +1.5 s showed floor 49).
    img = screen()
    _grainbow_shot(stamp, "4_after", img)
    sleep(0.7)
    _grainbow_shot(stamp, "5_after", screen())
    after = {n: _bomb_count(img, n) for n in EARLY_BOMBS} if img is not None else {}
    # 4d has no put-back row: the Plenty pair stays worn (Plenty is the clear
    # bomb), and the floor check's settle puts the next bomb's pair on once
    # the interval allows. The stale `_applied` is already "off" here.
    log(f"[GRAINBOW] floor {floor}: {outcome} in {secs:.1f}s, {holds} hold(s), "
        f"charges before {before} after {after}, pause mode {mode}"
        + (", Transmuter was already on auto-fire" if transmuter_on else "") + back + suit)
    metrics.record("grainbow", f"{floor}|{outcome.split(',')[0]}|{secs:.1f}|{holds}", log=False)
    if sample:
        _keep_sample(stamp, sample)
        metrics.record("rainbow_sample", f"{floor}|{sample}", log=False)
        log(f"[GRAINBOW] sample: {sample} ({'rainbow still on the first frame: paused' if sample == 'golden' else 'rainbow gone: not paused'}, "
            f"pause mode {mode}) -> temp/rainbow_samples/{sample}/{stamp}_*.png")
    return f"marked, {outcome} ({secs:.1f}s, {holds} holds)"


def hunt_bomb():
    """Auto-fire while Grainbow hunting: the Transmuter from BOMB_EXCESS
    charges down to BOMB_EXCESS - BOMB_EXCESS_RANGE (owner 2026-12-04), else
    off."""
    return bp.hunt_bomb(_last_early, _applied, *excess())


def exp_floor_min():
    """The live Exp floor: settings.EXP_MIN_FLOOR (0 = no limit) or the active
    preset's own minimum (platinize sets 60), whichever is higher."""
    setting = int(getattr(s, "EXP_MIN_FLOOR", 0) or 0)
    try:
        preset = int(getattr(policy.current().bombs.exp, "min_floor", 0) or 0)
    except Exception:
        preset = 0
    return max(setting, preset)


def exp_floor_blocked(floor):
    """True below EXP_MIN_FLOOR on a known (exact or guessed) floor."""
    mn = exp_floor_min()
    return bool(mn) and floor is not None and int(floor) < mn


def star_exp(floor=None, exp_count=None):
    """Owner 2026-12-06 (bp.star_exp): parked on a star floor from
    STAR_EXP_MIN_FLOOR, Exp charges in excess go on auto-fire, also
    while Grainbow hunting. `floor` must be exact (default: the fresh
    detect_floor reading); `exp_count` defaults to the last read."""
    if floor is None:
        from features import detect_floor
        floor = detect_floor.known_floor()
    if floor is not None and int(floor) < exp_floor_min():
        return False   # owner 2026-12-12: no Exp Bomb below EXP_MIN_FLOOR
    return bp.star_exp(getattr(state, "star_floor_active", False), floor,
                       _last_exp_count if exp_count is None else exp_count, _applied,
                       int(getattr(s, "STAR_EXP_MIN_FLOOR", 25)), *excess())


class _Unset:
    """The "no table answer" sentinel. Copy-safe: a test harness that copies
    module globals (tests/test_transmute_hold.py restores floors' state with
    copy.copy) must not create a second sentinel, or `want is _UNSET` would
    stop matching the function default."""

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self


_UNSET = _Unset()


def _manage_drone_mode(screen, tap, sleep, img, hunting, log, want=_UNSET, why=None):
    """Pause mode BOMB_GRAINBOW_PAUSE_MODE while hunting, else off (owner
    2026-12-04: never leave a pause mode on unless the bot handles it).
    Phase 4c: `want` is the drone table's answer (features/policy/drones);
    without one the legacy rule stands, recorded for the shadow."""
    from features import drone_pause
    legacy = _rainbow_pause_mode(hunting)
    if want is _UNSET:
        want = legacy
    last_trace.update(drone=want, drone_because=why)
    if want is None:
        return   # the floor is a guess: leave the pause mode as it is
    mode, _dist = drone_pause.classify(img)
    if mode is None or mode == want:
        return
    if want == "off":
        from features import catcher
        if catcher.rainbow_burst(img)[0]:
            last_trace["drone"] = None
            log("[GRAINBOW] rainbow floor on screen -> pause mode left on for the Grainbow run")
            return
    last_trace["drone_set_ts"] = time.time()   # record only: the shadow arbiter lets the switch settle
    ok = drone_pause.set_mode(screen, tap, sleep, want, log)
    log(f"[GRAINBOW] drone pause mode {mode} -> {want} "
        f"({why or ('grainbow hunting' if hunting else 'not hunting')})"
        + ("" if ok else " NOT confirmed"))


# Returned by destruct_floor() while BOMB_DESTRUCT_ON is off: deeper than any
# floor the game has, so every `floor >= destruct_floor` comparison is False and
# the depth rule simply never fires. One sentinel instead of a switch check at
# each of the ten sites that compare against it; the switch is resolved here, so
# the journal and the beliefs see the same number the decision used.
DESTRUCT_OFF = 1_000_000


def destruct_floor():
    """The floor from which Mega / Infinity replace the resource bombs.
    DESTRUCT_OFF while BOMB_DESTRUCT_ON is off (owner 2026-12-27: a toggle as
    well as the floor), so depth never switches away from Plenty/Transmuter."""
    if not bool(getattr(s, "BOMB_DESTRUCT_ON", True)):
        return DESTRUCT_OFF
    return deep_floor()


def deep_floor():
    """BOMB_DESTRUCT_FLOOR itself, whatever the switch says: the floor where
    the deep part of a run begins. Mine holds and the Chain's legacy "from the
    destruct floor" read this, not destruct_floor(), because switching the bomb
    preference off does not move where the deep floors are (owner 2026-12-27:
    the toggle was asked for to change which bomb depth prefers, nothing
    else)."""
    return int(getattr(s, "BOMB_DESTRUCT_FLOOR", 90))


def _chain_run_floor():
    """The Chain's floor on the table-error path only: the strategy's
    `chain.run_floor` (0 = the destruct floor), the row the Chain table reads
    through `features/policy/facts.py`. The table's own answer is the rule
    everywhere else; this keeps the pre-cutover fallback so a raised table
    does not freeze the Chain (owner review of the 2026-12-13 cleanup, P2)."""
    try:
        run_floor = int(policy.current().chain.run_floor or 0)
    except (AttributeError, TypeError, ValueError):
        # A legacy adapter or a partially built record may not carry the row;
        # the old default is 0 (the destruct floor).
        run_floor = 0
    return run_floor or deep_floor()


def _table_fallback(floor, exact, hunting):
    """(Chain, pause mode) used only when a decision table raised.

    The pre-cutover answers the deleted reverse shadows fed the journal, kept
    so a malformed strategy or belief does not freeze the controls (owner
    review of the 2026-12-13 cleanup, P2): the Chain runs at or above its run
    floor (`_chain_run_floor`) and pauses below it, and the drone pause mode
    is the rainbow mode while hunting, "off" otherwise and unchanged on a
    guessed floor. `chain.always_running` wins first, exact or guessed floor,
    as at base. The tables decide every normal check."""
    try:
        always = bool(policy.current().chain.always_running)
    except Exception:
        always = False
    if always:
        return "running", _rainbow_pause_mode(hunting)
    try:
        deep = (floor >= _chain_run_floor() if floor is not None else None) if exact else None
    except Exception:
        deep = None
    chain = "running" if deep or hunting else (
        "paused" if hunting is False and deep is False else None)
    return chain, _rainbow_pause_mode(hunting)


def _rainbow_pause_mode(hunting):
    """BOMB_GRAINBOW_PAUSE_MODE while hunting, "off" when not, None on a
    guessed floor (leave the pause mode as it is)."""
    return None if hunting is None else (
        str(getattr(s, "BOMB_GRAINBOW_PAUSE_MODE", "grainbow")) if hunting else "off")


_drones_paused = False   # the right drone toggle was last seen paused (DRONE_PAUSE_BELOW_FLOOR)


def drones_paused():
    """True when the right drone toggle was last seen paused (set by the
    auto-fire step's DRONE_PAUSE_BELOW_FLOOR rule, cleared when the leave-mine
    hook switches it back on). For the transmute hold worker (3f9bee80)."""
    return bool(_drones_paused)


def note_drones_look(look):
    """Record the right drone toggle's look after an unverified tap
    (drone_pause TOGGLES "verify": False); the next frame that shows the
    toggle (`_note_drones`) corrects it if the tap did not land."""
    global _drones_paused, _repause_pending
    _drones_paused = look == "paused"
    if _drones_paused:
        _repause_pending = False


def _note_drones(img):
    global _drones_paused
    if img is None:
        return
    try:
        from features import drone_pause
        look = drone_pause.right_state(img)
    except Exception:
        return
    if look in ("paused", "running"):
        _drones_paused = look == "paused"
        if _drones_paused:
            global _repause_pending
            _repause_pending = False


def resume_drones_for_leaving(log=None, screen=None, tap=None, sleep=time.sleep, why="leaving the mine",
                              owner_pause_ok=False, drones=True):
    """Owner 2026-12-12: "We must turn on drones when any workflow needs to
    move away from the mine screen. Otherwise it does nothing but waste
    transmute while away." Runs before a tap that leaves the mine
    (core.tapper leave hook) while the drones were paused by
    DRONE_PAUSE_BELOW_FLOOR: on a fresh mine frame, opens the bomb panel if
    needed, switches the right toggle to running (verified), and closes the
    panel again if it opened it. Never while the owner's pause is on.
    The auto-fire check's drone row takes over again on the mine.

    Coordinator 2026-12-12 (PR #11): also puts back a Chain bomb the inverted
    hold paused (`_chain_held`; `restore_held_chain`), so a paused Chain never
    outlives the hold. The inverted worker calls this too when it stops on
    the mine (features/transmute_hold.py `_restore`; `why` names the cause in
    the log); `owner_pause_ok` is that call on the owner's "Pause after
    current" edge, where the restore is the worker finishing its current
    action (coordinator 2026-12-12). `drones` False: only the held Chain (the
    lock-acquire hook when the hold is not pressing; paused drones then
    belong to the normal DRONE_PAUSE_BELOW_FLOOR rule). Returns True when it
    switched what it had to and verified it (False also when there was
    nothing to do)."""
    global _drones_paused, _restore_due
    if _restore_due is not None and (drones or not _restore_due[0]):
        # this call is the restore the acquire hook marked due: the input
        # hook must not run it again under this call's taps (CodeRabbit,
        # PR #32: a nested restore read the toggle before this one's tap
        # and switched it back)
        _restore_due = None
    drones = drones and _drones_paused
    if not (drones or _chain_held):
        return False
    if getattr(state, "automation_paused", False) and not owner_pause_ok:
        return False
    log = log or bot_log
    if screen is None:
        from core.screen_cache import get_screen
        screen = lambda: get_screen("drones_scr", max_age=0.0, force=True, color=True)[0]  # noqa: E731
    if tap is None:
        from core import tapper
        tap = lambda x, y: tapper.tap(x, y, name="drones on (leaving the mine)")  # noqa: E731
    from features import drone_pause
    img = screen()
    if img is None:
        return False
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if not on_mine(gray):
        return False                     # already away (or unknown): no blind taps
    # The drone table's top row is the authority ("leaving the mine: running",
    # owner 2026-12-12); this hook is only the mechanism that acts on it.
    try:
        from features.policy import drones as drone_policy, facts as policy_facts
        # owner_pause_ok: the inverted worker finishing its action on the
        # owner's "Pause after current" edge (PR #11), so guard 6 is not the
        # answer for that one restore
        leave_want, leave_why = drone_policy.right_toggle(policy_facts.live(
            floor=None, exact=False, away=True, strategy=policy.current(),
            paused=bool(getattr(state, "automation_paused", False)) and not owner_pause_ok))
    except Exception as exc:
        leave_want, leave_why = "running", f"leaving the mine: row error {type(exc).__name__}"
    last_trace.update(right_leave=leave_want, right_leave_because=leave_why)
    if leave_want != "running":
        return False
    opened = False
    if not _found(gray, EXP_BOMB, BOMB_ROI, 0.85)["found"]:
        closed = _found(gray, BOMB_CLOSED, BOMB_TOGGLE_ROI, 0.85)
        if not closed["found"]:
            return False
        tap(closed["cx"], closed["cy"])
        sleep(1.0)
        img = screen()
        if img is None:
            return False
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        if not _found(gray, EXP_BOMB, BOMB_ROI, 0.85)["found"]:
            log("[FLOORS] leaving the mine: bomb panel did not open -> drones left paused")
            return False
        opened = True
    ok = True
    if drones:
        look = drone_pause.right_state(img)
        ok = look == "running" or (look == "paused" and drone_pause.fix_toggle(
            "right", screen, tap, sleep, img, log, want="running"))
        if ok:
            _drones_paused = False
            global _repause_pending
            _repause_pending = True
            log(f"[FLOORS] {why} -> drones on (DRONE_PAUSE_BELOW_FLOOR resumes on the mine)")
    if _chain_held:
        ok = restore_held_chain(screen, tap, sleep, log, why) and ok
    if opened:
        img = screen()
        if img is not None:
            button = _found(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), BOMB_OPENED, BOMB_TOGGLE_ROI, 0.85)
            if button["found"]:
                tap(button["cx"], button["cy"])
                sleep(0.5)
    return ok


# Workflows that make the hold's drone / Chain decision themselves: the
# auto-fire check (manage_autofire) reads the worker's readiness and pauses the
# drones for it. Stopping the hold whenever they take the lock would undo the
# pause on every check and the hold could never press.
HOLD_DECIDERS = ("floor_manager",)


def restore_for_hold(why, screen=None, tap=None, sleep=time.sleep):
    """Stop the inverted hold and put back what it paused, before something
    else acts on the game: drones (only while it was pressing; otherwise
    paused drones are the normal rule's) and a Chain it paused, verified,
    selecting back the slot's bomb. Nothing held: one flag check, no
    capture. Owner pause: the hold is stopped, no taps (the flags stay for
    manage_autofire); a rainbow does not defer it (owner 2026-12-12). Never
    raises. Returns True when it put everything back."""
    pressing = _hold_active()
    if not (pressing or _chain_held):
        return False
    try:
        from features import transmute_hold
        if pressing:
            transmute_hold.stop_pressing()
        if getattr(state, "automation_paused", False):
            return False
        return bool(resume_drones_for_leaving(screen=screen, tap=tap, sleep=sleep, why=why, drones=pressing))
    except Exception as exc:
        bot_log(f"[FLOORS] restore for the hold ({why}) failed: {type(exc).__name__}: {exc}", "FULL")
        return False


def _hold_active():
    """The inverted hold is pressing, or gave way to another feature and has
    not resumed or ended yet (transmute_hold.hold_active)."""
    try:
        from features import transmute_hold
        return bool(transmute_hold.hold_active())
    except Exception:
        return False


_restore_due = None        # (drones,) set by the acquire hook: restore before the holder's first input


def _acquire_hook():
    """state.ingame_action_lock acquire hook (config.app_state.ActionLock;
    coordinator 2026-12-12, PR #11: "unpause prior to another workflow getting
    the lock"). Runs in the thread that just took the lock, before its own
    body. The hold's own drone / Chain decider (HOLD_DECIDERS, floor_manager)
    is exempt; its floor moves go through `_open_panel`, which restores first.

    Owner 2026-12-13: checks that take the lock and often end without an
    input must be as unobtrusive as possible. So the hook only stops the
    presses and marks the restore as due; drones and a held Chain go back on
    right before the holder's first active input (core.tapper input hook,
    `_before_input`). A holder that sends no input changes nothing, and the
    release hook drops the due restore and wakes the worker. Never raises
    (ActionLock swallows it too)."""
    global _restore_due
    active = _hold_active()
    if not (_chain_held or active):
        return
    if state.acquiring_slug() in HOLD_DECIDERS:
        return       # the hold's own drone / Chain decision (see HOLD_DECIDERS)
    try:
        from features import transmute_hold
        if active:
            transmute_hold.stop_pressing()
    except Exception:
        pass
    _restore_due = (active,)


def _before_input():
    """core.tapper input hook: runs before every active input (tap, swipe,
    path) of any thread. A restore marked due by the acquire hook runs here,
    once, before the lock holder's first input (`restore_for_hold`'s
    restore: drones while the hold was active, and a held Chain). Its own
    taps do not re-enter (tapper guards the hook). Never raises."""
    global _restore_due
    due, _restore_due = _restore_due, None
    if due is None or getattr(state, "automation_paused", False):
        return
    try:
        resume_drones_for_leaving(why="another feature's first input", drones=due[0])
    except Exception as exc:
        bot_log(f"[FLOORS] restore before input failed: {type(exc).__name__}: {exc}", "FULL")


_repause_pending = False   # the leave-mine resume switched the drones on; not paused again yet


def _release_hook():
    """state.ingame_action_lock release hook (coordinator 2026-12-13, against
    docs/INVERTED_HOLD.md section 6: drones stay paused on an inverted floor).
    The trial (2026-12-13 a2) lost about half its pressing time: every lock
    taker switched the drones on (leave-mine rule) and the press waited
    20-60 s for the next floor check to pause them again. When the lock is
    released, the read floor's hold mode is inverted and the drones wait for
    that re-pause, a floor check (floor_manager, the hold's own drone decider)
    is queued at once. Other floors: nothing (normal play unchanged). Never
    taps here: the hook runs in the releasing thread with the lock free.

    Owner 2026-12-13: "It is a distinct transitionary mechanism": the hook
    wakes the hold worker (transmute_hold.wake_resume), whose resume
    transition pauses the drones itself on its next frame; no floor check."""
    global _repause_pending, _restore_due
    dropped, _restore_due = _restore_due is not None, None
    if dropped and not getattr(state, "automation_paused", False):
        # the holder sent no input: nothing was put back, so the hold
        # resumes at once (owner 2026-12-13: unobtrusive checks)
        try:
            from features import transmute_hold
            transmute_hold.wake_resume()
        except Exception:
            pass
    if not _repause_pending or _drones_paused:
        return
    if getattr(state, "automation_paused", False):
        return
    try:
        from features import detect_floor
        here = detect_floor.known_floor()
        if here is None or transmute_hold_mode(int(here)) != "inverted":
            return
        _repause_pending = False
        from features import transmute_hold
        transmute_hold.wake_resume()
    except Exception as exc:
        bot_log(f"[FLOORS] re-pause hook failed: {type(exc).__name__}: {exc}", "FULL")


def _leave_mine_hook(_x, _y):
    resume_drones_for_leaving()


try:
    from core import tapper as _tapper
    _tapper.set_leave_mine_hook(_leave_mine_hook)
    _tapper.set_input_hook(_before_input)
except Exception:
    pass

try:
    state.ingame_action_lock.set_acquire_hook(_acquire_hook)
    state.ingame_action_lock.set_release_hook(_release_hook)
except Exception:          # a plain Lock (tests) has no hook
    pass


def deep_hold_floor():
    """settings DEEP_HOLD_FLOOR (owner 2026-12-11: "we have delved to the end
    of W2 ... the resources for the 20 levels of triple contract upgrade. That
    means floor 65"): in runs without prestige the miner holds this floor
    instead of delving or climbing. 0 / None = off."""
    try:
        return int(getattr(s, "DEEP_HOLD_FLOOR", 0) or 0) or None
    except (TypeError, ValueError):
        return None


def pick_destruct():
    """Owner 2026-12-04: Mega or Infinity, whichever has more charges; it
    stays on until it is below BOMB_DESTRUCT_MIN (no flip-flop); both below:
    the Founders bomb, back to Mega/Infinity from DESTRUCT_RESUME x the min."""
    return bp.pick_destruct(_applied, _last_destruct, int(getattr(s, "BOMB_DESTRUCT_MIN", 50)))


def farm_bomb():
    """The bomb on auto-fire while a target farms: the Transmuter (bars),
    except Plenty while Plenty is at the excess count (owner 2026-12-04: a
    capped Plenty wastes its recharge) - from BOMB_EXCESS down to excess -
    range - or while the Transmuter is empty."""
    return bp.farm_bomb(_last_early, _applied, *excess(), ore=bool(getattr(state, "target_ore", False)))


def prestige_runs():
    """The strategy prestiges (prestige.rule is not never). Phase 1 delegate;
    auto_prestige on is the only source today."""
    from features.policy import strategy
    return strategy.current().prestige.rule != "never"


def mine_holds_on():
    """settings.MINE_HOLDS is "on" (features/mine_holds.py)."""
    return str(getattr(s, "MINE_HOLDS", "off")).strip().lower() == "on"


def _hold_cfg():
    """The settings the hold's band resolver reads (the beliefs cfg keys)."""
    return {"transmute_hold": str(getattr(s, "TRANSMUTE_HOLD", "off")).strip().lower(),
            "transmute_hold_bands": str(getattr(s, "TRANSMUTE_HOLD_BANDS", "") or ""),
            "transmute_hold_min_floor": getattr(s, "TRANSMUTE_HOLD_MIN_FLOOR", 0) or 0}


def transmute_hold_on():
    """Settings TRANSMUTE_HOLD is not off (features/transmute_hold.py): the
    master switch of every band."""
    from features.policy import hold_bands
    return hold_bands.canon(getattr(s, "TRANSMUTE_HOLD", "off")) in hold_bands.MODES


def transmute_hold_mode(exact):
    """The hold mode on this floor: off | long | pulse | alternate | inverted
    (features/policy/hold_bands.py, the resolver the bomb table uses too).
    `exact` is the read floor or None. TRANSMUTE_HOLD_BANDS picks the mode
    per floor; with no bands TRANSMUTE_HOLD applies from
    TRANSMUTE_HOLD_MIN_FLOOR (owner 2026-12-12, 60: "60:long"; the live
    value is "1:pulse" since owner 2026-12-26)."""
    from features.policy import hold_bands
    return hold_bands.hold_mode_for(exact, exact is not None, _hold_cfg())


def transmute_hold_here(exact):
    """The hold's slot swap applies on this floor: the floor's band names a
    mode (owner 2026-12-12, TRANSMUTE_HOLD_MIN_FLOOR 60 == band "60:long";
    the live band is "1:pulse" since owner 2026-12-26, so every floor names
    a mode).
    Below it, or on a guessed floor, the normal rule picks the resource bomb,
    the Transmuter included (owner: "When the auto click strategy is not in
    play it should get treated as it used to, not wasted"; until then the swap
    ran on every floor while the worker held the Transmuter only from 60, so
    below 60 the Transmuter was never fired)."""
    return transmute_hold_mode(exact) != "off"


_chain_look = None      # the Chain toggle as last seen: "paused" | "running" | None (never seen)
_chain_look_ts = 0.0
_chain_held = False     # the inverted hold paused a running Chain itself (put back when it stops)
CHAIN_SLOT = (232, 1231)   # the Chain bomb slot (docs/AUTOPLAY.md bomb panel)


def note_chain_held(held):
    """The inverted hold paused a running Chain (True) / it is back (False)."""
    global _chain_held
    _chain_held = bool(held)


def chain_held():
    return bool(_chain_held)


def restore_held_chain(screen, tap, sleep, log=None, why="the transmute+pulse hold stopped"):
    """Put a Chain the inverted hold paused back to running, verified. Its
    toggle shows only with the Chain bomb selected: select it (232,1231),
    read the toggle, switch it to running, check it on a fresh frame. The
    selection is left on the Chain (the bomb rotation and the hold's setup
    select what they need). Bomb panel open and the action lock (or the
    leave hook's tap context) are the caller's. True when nothing is held."""
    global _chain_held
    if not _chain_held:
        return True
    log = log or bot_log
    from features import bomb_select, drone_pause
    tap(*CHAIN_SLOT)
    sleep(0.5)
    img = screen()
    if img is None or not bomb_select.selected_at(img, *CHAIN_SLOT)[0]:
        log(f"[FLOORS] {why}: Chain bomb not selected -> Chain left paused (retry)")
        return False
    look = drone_pause.toggle_state("chain", img)
    ok = look == "running" or (look == "paused" and drone_pause.fix_toggle(
        "chain", screen, tap, sleep, img, log, want="running"))
    if ok:
        note_chain_look("running")
        _chain_held = False
        log(f"[FLOORS] {why} -> Chain bomb running again")
    else:
        log(f"[FLOORS] {why}: Chain bomb running not verified (toggle {look}) -> the next auto-fire "
            f"check retries")
    if _applied in AF_BOMBS:
        # select back the bomb the auto-fire slot holds (coordinator 2026-12-12)
        tap(*AF_BOMBS[_applied])
        sleep(0.4)
    return ok


def note_chain_look(look):
    """Record the Chain toggle's look ("paused" / "running"; anything else is
    ignored). The toggle shows only while the Chain bomb is selected, so it is
    recorded wherever a frame shows it: this module's auto-fire check and the
    inverted hold's setup (features/transmute_hold.py)."""
    global _chain_look, _chain_look_ts
    if look in ("paused", "running"):
        _chain_look, _chain_look_ts = look, time.time()


def _note_chain(img):
    if img is None:
        return
    try:
        from features import drone_pause
        note_chain_look(drone_pause.toggle_state("chain", img))
    except Exception:
        return


def chain_paused():
    """True when the Chain toggle was last seen paused (never seen: False).
    The inverted hold presses only then (CodeRabbit F3, PR #11)."""
    return _chain_look == "paused"


def _hand_pressing():
    """The inverted hold's worker is pressing or ready to press right now
    (features/transmute_hold.pressing_recently)."""
    try:
        from features import transmute_hold
        return bool(transmute_hold.pressing_recently())
    except Exception:
        return False


def _table_cfg():
    """The settings the Chain, drone and mine-hold tables read (facts.live cfg)."""
    from features import beliefs
    return {"veins_last_floor": beliefs.veins_last_floor(star_max_floor()),
            "grainbow_pause_mode": str(getattr(s, "BOMB_GRAINBOW_PAUSE_MODE", "grainbow")),
            "farm_pulse": bool(getattr(s, "BOMB_FARM_PULSE", False)),
            "destruct_floor": destruct_floor(),
            # `deep_floor` as well, and for the same reason as in
            # `features/beliefs.py`: without it `facts.deep_floor` falls back to
            # `destruct_floor`, which is DESTRUCT_OFF while BOMB_DESTRUCT_ON is
            # off. `mine_holds.allowed` reads `deep_floor` when
            # MINE_HOLDS_MIN_FLOOR is 0 (the default), so the fallback made
            # `state.mine_holds_allowed` false on every floor -- switching the
            # bomb preference off also switched the mine holds off, which is
            # what mine_holds.py says must not happen (owner 2026-12-27).
            "deep_floor": deep_floor(),
            "grainbow_max_floor": int(getattr(s, "BOMB_GRAINBOW_MAX_FLOOR", 30)),
            "mine_holds": mine_holds_on(), "mine_holds_min_floor":
                int(getattr(s, "MINE_HOLDS_MIN_FLOOR", 0) or 0)}


def hold_table_wants(floor, applied="transmuter", assume_ready=False):
    """(chain, right): what the #6 Chain and drone tables want on this read
    floor (None = leave it), with the hold fact as the floor check feeds it.
    The inverted worker asks this, so its own Chain pause and drone gate
    agree with what the floor check actuates (else the actuator would undo
    the hold's pause on every check: merge onto saturn-autoplay, PR #11).
    `assume_ready`: the
    answer as if the worker were already pressing (hold_fact without the
    readiness), which the worker asks before it marks itself ready, so a
    floor where the Chain table keeps the Chain running (a crit floor)
    never makes it ready (review, PR #12)."""
    from features.policy import chain as chain_policy, drones as drone_policy, facts
    exact = floor is not None
    f = facts.live(floor=floor, exact=exact, applied=applied, hunting=grainbow_hunting(floor) if exact else None,
                   strategy=policy.current(), cfg=_table_cfg(),
                   paused=bool(getattr(state, "automation_paused", False)),
                   target_floor=getattr(state, "target_floor", None), away=False,
                   hold_mode=hold_fact(floor, assume_ready=assume_ready))
    return chain_policy.decide(f)[0], drone_policy.right_toggle(f)[0]


def hold_fact(exact, forced=None, assume_ready=False):
    """The `hold_mode` fact for the Chain and drone tables
    (features/policy/chain.py, drones.py): "inverted" only while the
    inverted hold really works this floor (`inverted_hold_here`: its band,
    charges, the worker pressing or ready, no forced prestige bomb). A
    configured inverted band whose worker is blocked reads "off", so the
    tables give the normal answers (drones back on under the no-damage
    Transmuter, the Chain by its strategy rows) and the #6 actuator never
    pauses anything for a hold that is not pressing. Other hold kinds pass
    through as configured."""
    configured = transmute_hold_mode(exact)
    if configured != "inverted":
        return configured
    return "inverted" if inverted_hold_here(exact, forced, assume_ready=assume_ready) else "off"


def inverted_hold_here(exact, forced=None, assume_ready=False):
    """The inverted hold works this read floor (docs/INVERTED_HOLD.md 6): its
    band is `inverted`, the Transmuter has charges and so does a bomb
    TRANSMUTE_HOLD_HAND_BOMB may press (Plenty, the Veinmorpher, either for
    auto; as last read). The hand-pressed bomb is then meant to be the only
    clear, whichever it is, so drones and the Chain bomb stay paused. Not
    while the prestige's forced bomb decides (`forced`, this check's input):
    the table names no hand then, so the normal drone and Chain rules keep
    something clearing.

    CodeRabbit F1 (PR #11): and only while the worker is pressing, or ready
    to press and waiting only for this pause (`_hand_pressing`, refreshed on
    every worker step that passes its frame gates). A blocked worker (owner
    pause, rainbow, stale decision, no charges, ...) stops refreshing it, so
    the next auto-fire check sees the normal rules (drones back on under the
    no-damage Transmuter) and something clears. Start-up has no deadlock:
    the worker marks itself ready before its drone/Chain gate, which makes
    this answer true, the auto-fire check then pauses the drones, and the
    worker presses on its next step."""
    if forced or exact is None or transmute_hold_mode(exact) != "inverted":
        return False
    if not _last_early.get("transmuter"):
        return False
    from features.policy import hold_bands
    choice = hold_bands.hand_choice(getattr(s, "TRANSMUTE_HOLD_HAND_BOMB", "plenty"))
    plenty, vein = bool(_last_early.get("plenty")), bool(_last_vein)
    if not {"plenty": plenty, "veinmorph": vein, "auto": plenty or vein}[choice]:
        return False
    return True if assume_ready else _hand_pressing()


def transmute_hold_force():
    """Settings TRANSMUTE_HOLD_FORCE "hold_floor" (owner 2026-12-11 trial):
    Plenty + the transmute hold over any pick on DEEP_HOLD_FLOOR."""
    return str(getattr(s, "TRANSMUTE_HOLD_FORCE", "off")).strip().lower() == "hold_floor"


_last_decide_line = ""


def decide_line(decision, bomb):
    """The design section 8 sentence: strategy | activity floor | bomb (why)."""
    try:
        from features.policy import strategy
        name = strategy.current().name
    except Exception:
        name = "?"
    if decision is None:
        return ""
    if decision.floor_exact:
        floor = decision.floor
    else:
        floor = f"{decision.floor}?" if decision.floor is not None else "unknown"
    activity = str(decision.activity or "?").replace("_", " ")
    why = decision.bomb_because or ""
    return f"{name} | {activity} floor {floor} | {bomb}" + (f" ({why})" if why else "")


def _switch_why(want, floor, counts):
    """The "(...)" of the "[FLOORS] auto-fire: <bomb>" switch line. `counts`
    is read only for an "early" pick; for any other resource pick the line
    shows the switched-to bomb's last-read count (was "charges None")."""
    if want == "exp":
        return (f"floor {floor}, Exp charges {_last_exp_count}"
                + (", 3x Experience buff" if last_trace.get("exp_buff") else ""))
    if want in DESTRUCT_BOMBS + ("founders",):
        return f"floor {floor}, charges {_last_destruct}"
    if want == "veinmorph":
        return f"floor {floor}, Veinmorpher charges {_last_vein}"
    return f"charges {counts if counts is not None else {want: _last_early.get(want)}}"


def off_reason(floor, parked, hunting, resource_bombs, saving):
    """Why auto-fire goes off, for the log: the decision's own reason first
    (the table's row), then the older wording. Reads `last_trace`, not
    `last_decision` (review follow-up 1, m6): during a check that holds the
    previous check's decision until this one replaces it (manage_autofire),
    so only the trace is this check's own."""
    return ((last_trace.get("decision_because") or "")
            or (f"parked on floor {floor}" if parked else "grainbow hunting" if hunting
                else "resource bombs disabled" if not resource_bombs else saving))


def _log_decide(decision, bomb, log):
    """One `[DECIDE]` line per changed decision (design section 8)."""
    global _last_decide_line
    line = decide_line(decision, bomb)
    if line and line != _last_decide_line:
        _last_decide_line = line
        log("[DECIDE] " + line)


def _settled(result):
    """Record the slot this check ended with (review follow-up 2, F1). The
    arbiter compares `last_trace["autofire"]` with the decision to catch a
    switch that did not take, so the trace must carry the actuated slot, not
    the request (the request lives in `last_decision` and the `[DECIDE]`
    line). A check without a decision records nothing."""
    if last_decision is not None and _decision_published == _decision_check:
        last_trace["autofire"] = _applied
    return result


def _decide_bomb(exact, guess, exp_count, saving, tiers, resource_bombs, resource_min, force, log, now=None):
    """The bomb arbiter.decide() picks on the beliefs this check observed:
    the floor detect_floor knew (exact) or the guess, the Exp count read now,
    the slot seen on screen (last_trace), the saving this check computed, the
    workflow's forced bomb (`force`, row 1's input). Any failure or no choice:
    None, logged at most every ARBITER_FALLBACK_LOG_S, and the slot is kept."""
    global last_decision, last_decision_ts, _arbiter_fallback_logged
    now = time.time() if now is None else now
    try:
        from features import arbiter, beliefs
        params = {"tiers": tiers, "resource_bombs": resource_bombs, "resource_min": resource_min}
        snap = beliefs.snapshot(now, params, remember=False, slot_from_screen=True)
        b = beliefs.Belief
        floor_ts = getattr(state, "current_floor_ts", 0.0) or now
        snap["floor"] = b(int(exact) if exact else None, "detect_floor.known_floor (manage_autofire)",
                          floor_ts if exact else now, bool(exact))
        snap["floor_guess"] = (snap["floor"] if exact else
                               b(guess, "floors.current_floor() (guess)", now if guess is not None else None, False))
        if exp_count is not None:
            snap["bombs.exp"] = b(exp_count, "bomb panel (this check)", now, True)
        if resource_min is not None:
            snap["saving"] = b(saving, "targets.saving() (this check)", now)
        if force:
            snap["forced"] = b(force, "workflow step (forced bomb)", now, True)
        decision = arbiter.decide(snap, now)
        if decision is None or decision.bomb is None:
            raise ValueError("no bomb decision")
        if decision.bomb not in ("early", "off") + tuple(AF_BOMBS):
            raise ValueError(f"bomb {decision.bomb!r} cannot be actuated here")
    except Exception as exc:
        last_trace["decision_error"] = f"{type(exc).__name__}: {exc}"
        if now - _arbiter_fallback_logged >= ARBITER_FALLBACK_LOG_S:
            _arbiter_fallback_logged = now
            log(f"[DECIDE] no bomb decision, slot kept: {type(exc).__name__}: {exc}")
        last_decision, last_decision_ts = None, 0.0       # this check has no decision
        return None
    global _decision_published, _hold_seen
    last_decision = (decision, snap)                       # replaced in one assignment
    _hold_seen = (dict(decision.hand) if decision.hand else None, now)
    last_decision_ts = now
    _decision_published = _decision_check
    if decision.hand:
        last_trace["hand"] = dict(decision.hand)
    if decision.bomb_because:
        last_trace["decision_because"] = decision.bomb_because
    if force:
        last_trace["forced"] = force
    return decision.bomb


_exp_held_logged = 0.0
PLENTY_HELD_MIN = 300      # owner 2026-12-09: Plenty counts as "not empty" from 300 charges


def legacy_obs(exact, guess, exp_count, saving, tiers, resource_bombs, resource_min, hunting,
               farming, vein_farm):
    """The observations the legacy chain's reverse shadow decides on (phase
    3c). Peek only: reads this module's memory, the strategy record and the
    settings, and changes none of them (`_delve_live` is advanced by the live
    `delve_on()` callers, not here)."""
    from features import econ
    from features.policy import legacy_autofire, strategy
    record = strategy.current()
    ex, ex_range = excess()
    held = time.time() < float(getattr(state, "floor_hold_until", 0.0) or 0.0)
    delve = bp.delve_next("delve" in record.activities, bool(_delve_live), _last_early, ex, ex_range)
    try:
        world2 = bool(econ.in_world2())
    except Exception:
        world2 = False
    return legacy_autofire.Obs(
        floor=int(exact) if exact else None, exact=exact, exp=exp_count,
        exp_mem=exp_count if exp_count is not None else _last_exp_count, applied=_applied,
        early=dict(_last_early), vein=_last_vein, destruct=dict(_last_destruct),
        parked=bool(getattr(state, "star_floor_active", False)), parked_floor=_parked_floor,
        parked_final=bool(_parked_final), world1_done=bool(_world1_done), world2=world2,
        farming=farming, vein_farm=vein_farm,
        target_ore=bool(getattr(state, "target_ore", False)), hunting=hunting,
        saving=saving, held=held, delve=delve, ex=ex, ex_range=ex_range,
        stocks_start=int(getattr(s, "BOMB_EXCESS_START", ex_range) or 0),
        hold_running=hold_running(),
        tiers=tuple(tiers), resource_bombs=resource_bombs, resource_min=resource_min,
        gate=exp_gate_open(exact or None, record),
        # live skips the 3x buff below EXP_MIN_FLOOR (`exp_floor_blocked`, the
        # 2026-12-12 23:36 fix), so the observation means "the row fires".
        exp_buff=exp_buff_autofire() and not exp_floor_blocked(exact or guess) and exp_buff_active(),
        star_cap=star_max_floor(), prefer=vein_prefer(), min_floor=int(getattr(s, "VEINMORPH_MIN_FLOOR", 0) or 0),
        destruct_floor=destruct_floor(), destruct_min=int(getattr(s, "BOMB_DESTRUCT_MIN", 50)),
        hold_floor=deep_hold_floor(), climb_floor=climb_floor(),
        star_exp_min_floor=int(getattr(s, "STAR_EXP_MIN_FLOOR", 25)),
        mine_holds=mine_holds_on(), mine_holds_min=int(getattr(s, "MINE_HOLDS_BOMB_MIN", 300)),
        hold_on=transmute_hold_here(exact), hold_mode=transmute_hold_mode(exact),
        hold_hand=str(getattr(s, "TRANSMUTE_HOLD_HAND_BOMB", "plenty") or "plenty"),
        hold_force=transmute_hold_force(),
        exp_min_floor=exp_floor_min(), guess=guess,
        deep_choice=str(getattr(s, "DEEP_RESOURCE_BOMBS", "transmuter+plenty")),
        # owner 2026-12-13: PLENTY_FIRST, read at call time, only where the order ranks Plenty
        plenty_first=(str(getattr(s, "PLENTY_FIRST", "off")).strip().lower() == "on"
                      and _ranks_plenty(record)),
        farm_pulse=bool(getattr(s, "BOMB_FARM_PULSE", False)), strategy=record)


def _ranks_plenty(record):
    try:
        from features.policy import facts
        return facts.plenty_ranked(record.bombs.order)
    except Exception:
        return False


def legacy_bomb(exact, guess, exp_count, saving, tiers, resource_bombs, resource_min, hunting,
                farming, vein_farm):
    """(bomb, reasons) of the legacy chain on this check's observations, and
    the same in `last_trace` as `legacy_bomb` / `legacy_because` (phase 3c:
    the reverse shadow the journal compares with the actuated bomb). Never
    raises: a failure is journaled as no legacy answer."""
    try:
        from features.policy import legacy_autofire
        obs = legacy_obs(exact, guess, exp_count, saving, tiers, resource_bombs, resource_min,
                         hunting, farming, vein_farm)
        bomb, reasons = legacy_autofire.decide(obs)
        resolved = legacy_autofire.actuated(obs, bomb)
        if resolved != bomb:
            reasons = reasons + [f"legacy chain answered {bomb!r} -> {resolved}"]
        last_trace["legacy_bomb"] = resolved
        last_trace["legacy_because"] = "; ".join(reasons)
        return bomb, reasons
    except Exception as exc:
        last_trace["legacy_bomb"] = None
        last_trace["legacy_because"] = f"legacy error: {type(exc).__name__}: {exc}"
        return None, []


def manage_autofire(screen, tap, sleep, log, tiers=EXP_FLOOR_TIERS, resource_bombs=True, resource_min=None,
                    force=None):
    """One auto-fire check (`_manage_autofire`). The previous decision stays
    readable while the check runs and is replaced when the new one is made
    (2026-12-13: clearing it at the start left the inverted hold without a
    decision for the ~2 s of every check, about 7 % of its pressing). A check
    that ends without a decision of its own (an early return, a decide
    failure, an exception) clears it, so no stale decision or timestamp
    outlives a check (review follow-up 1, M3)."""
    global _decision_check, last_decision, last_decision_ts, _suit_pending
    _decision_check += 1
    _suit_pending = None
    try:
        result = _manage_autofire(screen, tap, sleep, log, tiers=tiers, resource_bombs=resource_bombs,
                                  resource_min=resource_min, force=force)
    finally:
        if _decision_published != _decision_check:
            last_decision, last_decision_ts = None, 0.0
    pending, _suit_pending = _suit_pending, None
    if pending is not None:
        # Owner 2026-12-18: the suits follow the bomb this check chose, not the
        # one it found (before: one check of lag, and a swap undone 4-5 s later
        # when the decision changed the bomb).
        stop = _settle_suits(screen, tap, sleep, log, pending)
        if stop:
            return stop
    return result


_suit_pending = None   # the check's suit inputs, settled after its bomb decision


def claim_auto_floor():
    """Owner 2026-12-20: the floor claim this check published delves, or puts
    floor Auto on (the climb): the drones run on any floor then."""
    if not getattr(state, "floor_claim_published", False):
        return False
    activity = str(getattr(state, "floor_claim_activity", "") or "")
    return activity == "delve" or (bool(getattr(state, "floor_claim", None))
                                   and not getattr(state, "floor_claim_hold", True))


def _settle_suits(screen, tap, sleep, log, p):
    """Phase 4d suits: the protocol row for the bomb in the slot once the
    check is done (`_applied`; a check that made no decision, such as a farm
    pulse, keeps the slot it read). The Grainbow run owns the suits while
    hunting (its golden clear row acts there, urgent), and a paused bot
    changes nothing. Returns "suit swap left the mine" when a failed visit
    left the Drones menu open, else ""."""
    from features import drone_suits
    from features.policy import drones as drone_policy, facts
    applied = _applied if p["decided"] else p["applied"]
    # Owner 2026-12-20 (Starburst only star parked): the suit's star_parked row
    # needs the activity of this check's decision and the parked view the
    # floor actuator keeps (state.star_floor_active).
    decision = last_decision[0] if last_decision else None
    activity = str(getattr(decision, "activity", None) or "climb")
    suit_facts = facts.live(floor=p["floor"], exact=p["exact"], applied=applied, hunting=p["hunting"],
                            activity=activity, parked=bool(getattr(state, "star_floor_active", False)),
                            strategy=policy.current(), cfg=p["cfg"],
                            paused=bool(getattr(state, "automation_paused", False)),
                            target_floor=getattr(state, "target_floor", None),
                            target_veins=bool(getattr(state, "target_veins", "")),
                            away=False,       # a floor check is not a leave
                            hold_mode=p["hold_mode"],
                            pulse_bomb=hold_pulse())
    suit_want, suit_urgent, suit_why = drone_policy.suit(suit_facts)
    # The comparison fields: `suit_interim` is the pair the live interim
    # switcher acts on for the bomb in the slot (`suit_switch` says whether
    # it is on), next to the protocol's pair and who is allowed to act.
    last_trace.update(suit_table=suit_want, suit_urgent=suit_urgent, suit_because=suit_why,
                      suit_actuate=drone_suits.protocol_actuate_enabled(),
                      suit_switch=drone_suits.switch_enabled(),
                      suit_interim=drone_suits.interim_pair(applied))
    if suit_want and p["hunting"] is not True and not getattr(state, "automation_paused", False):
        # settle journals its own status ("shadow" while SUIT_PROTOCOL_ACTUATE
        # is off, when the interim is the one acting) and opens no menu then.
        # This is the ONE suit decision per auto-fire check (audit B2): the
        # call holds the floor and the hold fact, so guard 1 (a guessed
        # floor keeps the suits) is honoured. `urgent` is the golden clear (no
        # hold). `force` is the prestige's forced bomb: a forced step never
        # opens the Drones menu, whatever the strategy's prestige rule says.
        rec = drone_suits.settle(screen, tap, sleep, log, suit_want, urgent=bool(suit_urgent),
                                 blocked=("prestige" if p["force"] or prestige_runs() else ""))
        last_trace["suit_status"] = rec["status"]
        if "not back on the mine" in str(rec.get("why") or ""):
            # A failed visit left the Drones menu open (CodeRabbit F4 on PR #13).
            log("[FLOORS] suit swap left the Drones menu open")
            return "suit swap left the mine"
    return ""


def _manage_autofire(screen, tap, sleep, log, tiers=EXP_FLOOR_TIERS, resource_bombs=True, resource_min=None,
                    force=None):
    """One check of the auto-fire slot; returns a short result. Observes the
    panel, the slot and the floor, asks the arbiter's bomb table
    (features/policy/autofire.py) and actuates its bomb. Also reads the
    deepest floor (floor panel) until World 1 is cleared and records the Exp
    charge count whenever the bomb panel is open.
    `force`: the workflow's forced bomb (the prestige's bomb, strategy
    buy.prestige_bomb), row 1's input."""
    global _applied, _last_exp_count, _panel_read_ts, last_decision, last_decision_ts, _last_vein
    global _suit_pending
    last_trace.clear()
    # Review follow-up 1 (M3): a check without a decision of its own clears
    # the decision and its timestamp - at its end (manage_autofire), not at its
    # start, so the hold keeps the previous one while this check runs.
    img = screen()
    if img is None:
        return "no screenshot"
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if not on_mine(gray):
        if close_floor_select(gray, screen, tap, sleep):
            log("[FLOORS] Floor Select was left open -> closed")
            return "closed Floor Select left open"
        return "skip (mine HUD not visible)"
    note_buffs(gray)   # this check's own frame feeds the 3x Experience buff state (and the arbiter's belief)
    # The deepest floor gates star parking (floor 19), marks "World 1 cleared"
    # (a floor above 42) and the progression climb (STAR_CHASE_FROM_FLOOR).
    # Owner 2026-12-09 21:50: no Floor Select opening for it (FLOOR_PANEL_READ
    # off): it follows the exact floors seen passively instead.
    if not getattr(s, "FLOOR_PANEL_READ", False):
        sync_max_floor(log)
    recheck = PANEL_RECHECK_S if (_max_floor or 0) < 36 else 60.0  # catch floor 42 before World 2
    climbing = active_priority() == "progression" and not climb_done()
    if getattr(s, "FLOOR_PANEL_READ", False) and not getattr(state, "star_floor_active", False) \
            and (not _world1_done or climbing) and time.time() - _floor_checked >= recheck:
        if _read_max_floor(screen, tap, sleep, log) is None:
            return "floor panel unreadable"
        img = screen()
        if img is None:
            return "no screenshot"
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    panel = _found(gray, EXP_BOMB, BOMB_ROI, 0.85)["found"]
    if not panel:
        # 2026-12-08 12:42-13:05: the panel was closed after a restart; with no
        # counts and no remembered bomb the policy had no answer, so the panel
        # was never opened and auto-fire went unmanaged for a whole run. Open
        # it to read and leave it open (its normal state: every check reads it).
        closed = _found(gray, BOMB_CLOSED, BOMB_TOGGLE_ROI, 0.85)
        if closed["found"]:
            tap(closed["cx"], closed["cy"])
            fresh, _ = _wait_template(screen, sleep, EXP_BOMB, BOMB_ROI, 1.0)
            if fresh is not None:
                img, gray = fresh, cv2.cvtColor(fresh, cv2.COLOR_BGR2GRAY)
                panel = _found(gray, EXP_BOMB, BOMB_ROI, 0.85)["found"]
                log(f"[FLOORS] bomb panel was closed -> opened to read the counts"
                    + ("" if panel else " (still not visible)"))
    exp_count = _bomb_count(img, "exp") if panel else None
    floor = current_floor()
    guess = floor
    try:
        from features import detect_floor
        exact = detect_floor.known_floor()
    except Exception:
        exact = None
    if not exact:
        # Owner rule: only safer actions on a guessed floor. The guess (parked
        # star floor or the deepest floor reached) is wrong after an unseen
        # contract jump: it must not start the Exp Bomb (tiers), destructive
        # bombs or Chain on a shallow floor. Keep what is applied until the
        # floor is read (found by the shadow arbiter, 2026-12-05).
        floor = None
    # slot_first: this legacy reads the slot before deciding and keeps it on a
    # guess (tools/arbiter_journal.py --ready no longer excuses those differences)
    last_trace.update(floor=floor, exact=exact, panel=panel, applied_before=_applied, slot_first=True)
    if panel:
        from features import drone_pause
        from features.policy import chain as chain_policy, drones as drone_policy, facts, mine_holds
        hunting = grainbow_hunting()   # fresh floor only; None = a guess: change nothing
        table_cfg = _table_cfg()
        try:
            table_facts = facts.live(floor=floor, exact=bool(exact), applied=_applied, hunting=hunting,
                                     strategy=policy.current(), cfg=table_cfg,
                                     paused=bool(getattr(state, "automation_paused", False)),
                                     target_floor=getattr(state, "target_floor", None),
                                     target_veins=bool(getattr(state, "target_veins", "")),
                                     away=False,       # a floor check is not a leave
                                     hold_mode=hold_fact(exact, force),
                                     auto_floor=claim_auto_floor())
            chain_want, chain_why = chain_policy.decide(table_facts)
            pause_want, pause_why = drone_policy.pause_mode(table_facts)
            fixed, fixed_why = drone_policy.fixed_toggles(table_facts)
            right_want, right_why = drone_policy.right_toggle(table_facts)
            # Design 7.5: the one field the mine-hold worker reads. Published on
            # every floor check, also while the arbiter is in shadow only.
            state.mine_holds_allowed = mine_holds.allowed(table_facts)
            state.mine_holds_floor = table_facts.floor
        except Exception as exc:
            # The tables are pure, but a malformed strategy or belief must not
            # break the floor check: keep the pre-cutover answers rather than
            # freezing the controls (owner review of the 2026-12-13 cleanup,
            # P2). The Chain keeps the run-floor rule from the strategy and the
            # pause mode is forced off (or to the rainbow mode while hunting);
            # the right toggle is left as it is.
            reason = f"table error: {type(exc).__name__}: {exc}"
            fallback_chain, fallback_drone = _table_fallback(floor, exact, hunting)
            chain_want, chain_why = fallback_chain, reason
            pause_want, pause_why = fallback_drone, reason
            right_want, right_why = None, reason
            fixed, fixed_why = {"cherry": "paused"}, reason
            state.mine_holds_allowed = None
            state.mine_holds_floor = None
            last_trace["table_error"] = reason
        last_trace.update(chain=chain_want, hunting=hunting,
                          chain_table=chain_want, chain_because=chain_why,
                          drone_table=pause_want, drone_because=pause_why,
                          toggles=fixed, toggles_because=fixed_why,
                          right=right_want, right_because=right_why)
        want = {"chain": chain_want, **fixed, "right": right_want}
        if getattr(state, "automation_paused", False):
            want["cherry"] = None      # guard 6: no toggle is tapped while paused
        drone_pause.fix_toggles(screen, tap, sleep, img, log, want=want)
        fresh = screen()
        _note_drones(fresh)
        _note_chain(fresh)
        _manage_drone_mode(screen, tap, sleep, img if fresh is None else fresh, hunting, log,
                           want=pause_want, why=pause_why)
        if _chain_held and not _hand_pressing():
            # a Chain the inverted hold paused, not put back when it stopped
            # (no lock, or the toggle not verified): this check selects the
            # Chain, resumes it and selects back (coordinator 2026-12-12, PR #11)
            restore_held_chain(screen, tap, sleep, log, "auto-fire check")
        for name in DESTRUCT_BOMBS:
            n = _bomb_count(img, name)
            if n is not None:
                _last_destruct[name] = n
        n = vein_count(img, gray)
        if n is not None:
            _last_vein = n
            # 2026-12-07: kept per check (like bombs.exp) so Veinmorpher
            # spending and time at the cap can be audited from metrics.csv.
            from features import metrics
            metrics.record("bombs.veinmorph", n, log=False)
        _panel_read_ts = time.time()
        on_now = _found(gray, AF_STOP, AF_ROI, 0.85)["found"]
        seen = slot_bomb(gray) if on_now else "off"
        last_trace.update(slot=seen, slot_ts=_panel_read_ts)
        # Trust the screen, not the memory, before deciding (as the arbiter
        # does): auto-fire switched by hand (2026-12-04 19:06: _applied
        # claimed Mega) or a restart (memory empty) must not drive the
        # hysteresis, nor be re-applied on a guessed floor (2026-12-05: Exp
        # re-applied over an observed Founders). None: slot icon unsure.
        if seen is not None and seen != _applied and _applied != "pulse":
            if _applied is not None:
                log(f"[FLOORS] auto-fire shows {seen}, expected {_applied} -> following the screen")
            _applied = seen
        # Phase 4d suits: settled by manage_autofire after the bomb decision
        # (owner 2026-12-18), from these inputs and the slot the check ends with.
        _suit_pending = {"floor": floor, "exact": bool(exact), "hunting": hunting, "cfg": table_cfg,
                         "hold_mode": hold_fact(exact, force), "force": force,
                         "applied": _applied, "decided": False}
    if exp_count is not None:
        from features import metrics
        metrics.record("bombs.exp", exp_count, log=False)
    # Review follow-up 2 (F2): the "early" pick compares the two stocks and the
    # table can pick it with resource_min None (no saving, no target floor), so
    # the counts are read whenever resource bombs are enabled.
    if panel and (resource_bombs or resource_min is not None or getattr(state, "target_floor", None)):
        for name in EARLY_BOMBS:
            n = _bomb_count(img, name)
            if n is not None:
                _last_early[name] = n
                from features import metrics
                metrics.record(f"bombs.{name}", n, log=False)     # with its own time (Resources tab)
    saving = ""
    if resource_min is not None:
        from features import targets
        saving = targets.saving()
    parked = getattr(state, "star_floor_active", False)
    farming = getattr(state, "target_floor", None)
    vein_farm = bool(farming and getattr(state, "target_veins", ""))
    if farming and getattr(s, "BOMB_FARM_PULSE", False) and not vein_farm:
        # Targeted upgrade (features/targets.py): one Transmuter (bars) and
        # one Plenty (ores) per check instead of continuous auto-fire. This is
        # an actuation pattern, not a bomb decision; the table's farm row says
        # which bomb auto-fire would hold otherwise.
        if _applied == "pulse":
            _applied = None
        last_trace["autofire"] = "pulse"
        return farm_pulse(screen, tap, sleep, log, farming)
    hunting = grainbow_hunting()
    if exp_count is not None:
        _last_exp_count = exp_count
    # Phase 3c: the legacy chain runs as the reverse shadow on this check's
    # own observations (journaled as `legacy_bomb`), then the arbiter's table
    # decides. No bomb decision (a table error or an unreadable state) leaves
    # the slot exactly as it is.
    legacy_bomb(exact, guess, exp_count, saving, tiers, resource_bombs, resource_min, hunting,
                farming, vein_farm)
    want = _decide_bomb(exact, guess, exp_count, saving, tiers, resource_bombs, resource_min, force, log)
    if _suit_pending is not None:
        _suit_pending["decided"] = True
    if want is None:
        return _settled("no bomb decision (slot kept)")
    _log_decide(last_decision[0] if last_decision else None, want, log)
    empty = _applied in EARLY_BOMBS and _last_early.get(_applied) == 0  # swap to the other stock
    if want == _applied and not empty or (want == "early" and _applied in EARLY_BOMBS and not farming
                                          and not empty):
        return _settled("unchanged")
    opened = False
    closed = _found(gray, BOMB_CLOSED, BOMB_TOGGLE_ROI, 0.85)
    if closed["found"]:
        tap(closed["cx"], closed["cy"])
        img, _ = _wait_template(screen, sleep, EXP_BOMB, BOMB_ROI, 1.0)
        opened = True
    try:
        img = img if opened else screen()
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img is not None else None
        if gray is None or not _found(gray, EXP_BOMB, BOMB_ROI, 0.85)["found"]:
            return _settled("bomb panel not visible")
        if want == "off":
            stop = _found(gray, AF_STOP, AF_ROI, 0.85)
            if stop["found"]:
                tap(stop["cx"], stop["cy"])
                # The Auto face is the positive "switched off" signal; the stop
                # template missing on a transition frame is not.
                img, off = _wait_template(screen, sleep, AF_AUTO, AF_ROI, 0.8)
                # Auto appearing is the fast path; if it never does within the
                # old 0.8 s, fall back to the old check (Stop gone on the last
                # frame) so a slow draw is not reported as unconfirmed.
                gone = img is not None and not _found(_gray(img), AF_STOP, AF_ROI, 0.85)["found"]
                if img is None or not (off or gone):
                    return _settled("switch off not confirmed")
                why = off_reason(floor, parked, hunting, resource_bombs, saving)
                log(f"[FLOORS] auto-fire: off ({why}, floor {floor}, Exp charges {_last_exp_count})")
            _applied = "off"
            return _settled("switched off" if stop["found"] else "already off")
        if want == "early":
            counts = {name: _bomb_count(img, name) for name in EARLY_BOMBS}
            known = {name: n for name, n in counts.items() if n is not None}
            if not known:
                # Review follow-up 1 (M4): "early" stands for the larger stock
                # and both were unreadable, so a tie would have put Plenty on
                # with nothing known. Keep the slot instead.
                return _settled("resource bomb counts unknown (slot kept)")
            want = max(known, key=lambda n: known[n])
        else:
            counts = None
        stop = _found(gray, AF_STOP, AF_ROI, 0.85)
        if stop["found"] and slot_bomb(gray) == want:
            _applied = want
            return _settled(f"{want} already on auto-fire")
        if stop["found"]:  # turn it off first: the slot only follows the selection while off
            tap(stop["cx"], stop["cy"])
            _wait_template(screen, sleep, AF_AUTO, AF_ROI, 0.7)
        tap(*AF_BOMBS[want])
        img, _ = _wait_template(screen, sleep, AF_AUTO, AF_ROI, 0.6)
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        auto = _found(gray, AF_AUTO, AF_ROI, 0.85)
        if not auto["found"]:
            return _settled("Auto button not found")
        tap(auto["cx"], auto["cy"])
        # `img` is the frame the Auto button was tapped on: kept as the
        # fallback so a run of failed captures cannot make the veinmorph slot
        # debug write skip (review P3-d on PR #72).
        seen = {"img": img, "ok": False}

        def _confirmed(frame):
            # The slot icon brightens a moment after the tap (up to 2.4 s in all
            # before the change; polled).
            if frame is None:
                return False
            seen["img"] = frame
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            shown = slot_bomb(gray)
            seen["ok"] = _found(gray, AF_STOP, AF_ROI, 0.85)["found"] and (
                shown == want or (want == "veinmorph" and shown is None))
            return seen["ok"]

        poll_frames(screen, _confirmed, 2.4, step_s=0.15, sleep=sleep)
        img, ok = seen["img"], seen["ok"]
        if want == "veinmorph" and img is not None:
            try:   # live slot frames to cut the real slot template from
                cv2.imwrite(str(s.TEMP_DIR / "veinmorph_autofire_slot.png"), img)
            except Exception:
                pass
        if ok:
            _applied = want
            why = _switch_why(want, floor, counts)
            if want == "plenty" and last_trace.get("transmute_hold"):
                why += ", " + last_trace["transmute_hold"]
            log(f"[FLOORS] auto-fire: {AF_NAMES[want]} ({why})")
            return _settled(f"switched to {want}")
        if img is not None:   # 2026-12-11: Veinmorpher -> Exp switches went unconfirmed for 2.5 min
            try:
                g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                scores = {n: round(_found(g, tpl, AF_SLOT_ROI, 0.0)["score"], 2) for n, tpl in AF_SLOT.items()}
                stop_sc = round(_found(g, AF_STOP, AF_ROI, 0.0)["score"], 2)
                log(f"[FLOORS] auto-fire switch to {want} not confirmed: Stop {stop_sc}, slot scores {scores}")
                cv2.imwrite(str(s.TEMP_DIR / f"autofire_unconfirmed_{want}.png"), img)
            except Exception:
                pass
        return _settled("switch not confirmed")
    finally:
        if opened:
            img = screen()
            if img is not None:
                m = _found(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), BOMB_OPENED, BOMB_TOGGLE_ROI, 0.85)
                if m["found"]:
                    tap(m["cx"], m["cy"])
                    _wait_template(screen, sleep, BOMB_CLOSED, BOMB_TOGGLE_ROI, 0.4)


def farm_pulse(screen, tap, sleep, log, farming, force=False):
    """While farming a target: keep the game's auto-fire off and, at most
    every FARM_PULSE_EVERY_S, fire one Transmuter and one Plenty by switching
    auto-fire on for FARM_PULSE_ON_S each (the slot follows the selected
    bomb while auto-fire is off). `force` fires now (Grainbow: a paused
    Golden Rainbow floor); `farming` is only used in the log. Returns a
    short result. Its repeated auto-fire toggles are excluded from the
    stuck guard's counts (scope "farm_pulse")."""
    with stuck_guard.scope("farm_pulse"):
        return _farm_pulse(screen, tap, sleep, log, farming, force)


def _farm_pulse(screen, tap, sleep, log, farming, force):
    global _applied, _last_pulse
    img = screen()
    if img is None:
        return "no screenshot"
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    due = force or time.time() - _last_pulse >= FARM_PULSE_EVERY_S
    stop = _found(gray, AF_STOP, AF_ROI, 0.85)
    if not due and not stop["found"]:
        return "farm pulse not due"
    opened = False
    closed = _found(gray, BOMB_CLOSED, BOMB_TOGGLE_ROI, 0.85)
    if closed["found"]:
        tap(closed["cx"], closed["cy"])
        img, _ = _wait_template(screen, sleep, EXP_BOMB, BOMB_ROI, 1.0)
        opened = True
    try:
        img = img if opened else screen()
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img is not None else None
        if gray is None or not _found(gray, EXP_BOMB, BOMB_ROI, 0.85)["found"]:
            return "bomb panel not visible"
        if not _auto_fire_off(screen, tap, sleep):
            return "auto-fire switch off not confirmed"
        _applied = "pulse"
        if not due:
            return "auto-fire switched off (farm pulse mode)"
        counts = {name: _bomb_count(img, name) for name in EARLY_BOMBS}
        fired = []
        for name in ("transmuter", "plenty"):
            if counts[name] == 0:
                continue
            tap(*AF_BOMBS[name])
            img, _ = _wait_template(screen, sleep, AF_AUTO, AF_ROI, 0.6)
            auto = _found(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), AF_AUTO, AF_ROI, 0.85) if img is not None else None
            if not auto or not auto["found"]:
                continue
            tap(auto["cx"], auto["cy"])
            sleep(FARM_PULSE_ON_S)
            if not _auto_fire_off(screen, tap, sleep):
                log(f"[FLOORS] farm pulse: auto-fire did not switch off after {AF_NAMES[name]}")
                return "auto-fire switch off not confirmed"
            fired.append(name)
        _last_pulse = time.time()
        if fired:
            log(f"[FLOORS] farm pulse: {' + '.join(AF_NAMES[n] for n in fired)} fired once "
                f"(floor {farming}, charges before {counts})")
        return f"farm pulse: {', '.join(fired) or 'no charges'}"
    finally:
        if opened:
            img = screen()
            if img is not None:
                m = _found(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), BOMB_OPENED, BOMB_TOGGLE_ROI, 0.85)
                if m["found"]:
                    tap(m["cx"], m["cy"])
                    _wait_template(screen, sleep, BOMB_CLOSED, BOMB_TOGGLE_ROI, 0.4)


def _auto_fire_off(screen, tap, sleep):
    """Tap Stop while it shows (up to twice); True once auto-fire is off."""
    for _ in range(3):
        img = screen()
        if img is None:
            return False
        stop = _found(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), AF_STOP, AF_ROI, 0.85)
        if not stop["found"]:
            return True
        tap(stop["cx"], stop["cy"])
        _img, off = _wait_template(screen, sleep, AF_AUTO, AF_ROI, 0.7)
        if off:
            return True
    return False


def _floor_select_closed(frame):
    """Floor Select is gone from `frame`: its title is no longer there - the
    done condition this function had before 2026-12-14. The mine HUD back is
    not used as a second signal: while the panel is open the HUD can still be
    matched behind it, which would report a panel that is still up as closed,
    and a frame the HUD is not matched on would keep the wait running and cause
    a second close tap on a closed screen (review P3-b on PR #72)."""
    gray = _gray(frame)
    if gray is None:
        return False
    return not _found(gray, PANEL_TITLE, PANEL_TITLE_ROI, 0.85)["found"]


def close_floor_select(gray, screen, tap, sleep):
    """Floor Select open (its title at the top): tap its X; True when it
    was open and is closed now (one retry for a dropped tap)."""
    if gray is None or not _found(gray, PANEL_TITLE, PANEL_TITLE_ROI, 0.85)["found"]:
        return False
    for _ in range(2):
        tap(*PANEL_CLOSE)
        # The title gone is the old done condition and stays the one that ends
        # the wait, so a frame the HUD is not matched on can never cause a
        # second tap on an already closed panel (review P3-b).
        _img, closed = poll_frames(screen, _floor_select_closed, 0.8, sleep=sleep)
        if closed:
            return True
    return False


def _open_panel(screen, tap, sleep):
    """Open Floor Select: the door to every bot floor move (star parks, the
    hold floor, climb floors, Floor Select reads; floors, targets and the
    floor_confirm step). The inverted hold is stopped and what it paused put
    back first (coordinator 2026-12-12, PR #11): the acquire hook exempts
    floor_manager, so its moves need this; Floor Select is not in the
    leave-the-mine tap boxes (core.tapper.LEAVE_MINE_BOXES)."""
    restore_for_hold("opening Floor Select", screen, tap, sleep)
    tap(*PANEL_BUTTON)
    # 2026-12-14: poll the panel title (1.2 s in all before); timeout unchanged.
    img, opened = _wait_template(screen, sleep, PANEL_TITLE, PANEL_TITLE_ROI, 1.2)
    if img is None or not opened:
        # 2026-12-20: a slow frame let the panel open after the timeout and it
        # stayed open (mine hidden, drones left paused, ~80 s until another
        # workflow closed the menu). One more look; a late panel is closed.
        late_img, late = _wait_template(screen, sleep, PANEL_TITLE, PANEL_TITLE_ROI, 1.5)
        if late_img is not None and late:
            tap(*PANEL_CLOSE)
            sleep(0.5)
        return None
    return img


def _note_panel(img):
    """Report the current floor (green button) to the floor tracker."""
    try:
        from features import detect_floor
        detect_floor.note_panel(img)
    except Exception:
        pass


def _note_move(floor):
    try:
        from features import detect_floor
        detect_floor.note(floor, "move")
    except Exception:
        pass


def _note_climb_done(log):
    global _climb_logged
    _climb_logged = True
    log(f"[FLOORS] floor {climb_floor()} reached (STAR_CHASE_FROM_FLOOR): progression mode follows stars from here")


def _mark_world1_done(log):
    """World 1 done: floor 42 reached (owner 2026-12-03: clearing it is
    optional). Logged once per run with the minutes since the prestige
    (metric world1_reached_min)."""
    global _world1_done
    _world1_done = True
    minutes = None
    try:
        from features import run_tracker
        run_s = run_tracker.snapshot().get("run_s")
        minutes = round(run_s / 60.0, 1) if run_s else None
    except Exception:
        pass
    if minutes is not None:
        from features import metrics
        metrics.record("world1_reached_min", minutes)
    log(f"[FLOORS] World 1 floor 42 reached ({minutes} min after the prestige)")


def parse_range(text):
    """"19-24" -> (19, 24); blank or bad -> None."""
    try:
        a, b = (int(x) for x in str(text).split("-", 1))
        return (min(a, b), max(a, b))
    except (TypeError, ValueError):
        return None


class StarPrefer(tuple):
    """A star preference that keeps its direction through the tuple-based
    helpers (`bomb_policy.prefer_ranges`): lowest means the first floor inside
    the ranges instead of the deepest. Plain tuples and lists stay deepest."""
    def __new__(cls, ranges, lowest=False):
        obj = super().__new__(cls, ranges)
        obj.lowest = bool(lowest)
        return obj


def sign_note():
    """ ' (59 sagittarius, 22 ?)' for the log: the signs of the last read."""
    if not _sign_names:
        return ""
    from features import zodiac
    maxed = zodiac.maxed_signs()
    return " (" + ", ".join(f"{f} {n or '?'}" + (" maxed" if n in maxed else "")
                            for f, n in sorted(_sign_names.items())) + ")"


def sign_floors_of(sign, usable):
    """The floors in `usable` whose last read sign is `sign`."""
    return [f for f in usable if _sign_names.get(int(f)) == sign]


def sign_maxed(floor):
    """True when the last read sign on `floor` is at its level cap (from the
    stats export; zodiac.maxed_signs). Never raises."""
    try:
        from features import zodiac
        return floor is not None and _floor_maxed(int(floor), zodiac.maxed_signs())
    except Exception:
        return False


def _floor_maxed(floor, maxed):
    """True when the star on `floor` is at its cap. An unread glyph (None,
    "?") counts as maxed when every sign the panel did not name is maxed: the
    star floors carry the twelve signs once each (2026-12-22: floors 5, 9 and
    46 read "?" while the named nine lacked exactly the maxed Gemini,
    Capricorn and Sagittarius, and the bot parked on 46)."""
    if floor not in _sign_names:
        return False
    name = _sign_names[floor]
    if name is not None:
        return name in maxed
    from features import zodiac
    unnamed = set(zodiac.SIGNS) - {n for n in _sign_names.values() if n}
    unnamed = {n for n in unnamed if floor in zodiac.SIGHTING_FLOORS.get(n, (floor,))}
    return bool(unnamed) and unnamed <= set(maxed)


def star_rank_mode():
    """settings STAR_PREFER_ZONE when it ranks star floors by the star's own
    level instead of by floor range (owner 2026-12-25): "most_left" (the sign
    with the most levels still to gain) or "least_level" (the lowest level).
    None for every other choice, which keeps the zone rules."""
    zone = str(getattr(s, "STAR_PREFER_ZONE", "auto") or "auto").strip().lower()
    return zone if zone in ("most_left", "least_level") else None


def _rank_by_level(usable, mode):
    """The star floor in `usable` whose sign has the most levels left to gain
    ("most_left") or sits at the lowest level ("least_level"); the deepest
    floor breaks a tie. None when no usable floor carries a readable sign with
    a known cap, or when no export has been read: the caller then falls back
    to the zone and deepest rules."""
    from features import zodiac
    levels = zodiac.levels()
    if not levels:
        return None
    bonus = zodiac.cap_bonus()
    best = None
    for floor in usable:
        name = _sign_names.get(int(floor))
        if not name or name not in zodiac.BASE_CAPS:
            continue
        level = levels.get(name)
        if level is None:
            continue
        left = zodiac.BASE_CAPS[name] + bonus - level
        key = left if mode == "most_left" else -level
        if best is None or (key, int(floor)) > best[:2]:
            best = (key, int(floor))
    return best[1] if best else None


def pick_sign(usable, prefer=None, maxed_ok=False):
    """The star floor to park on: the deepest one inside `prefer` (owner
    2026-12-04: the Virtual zone 19-24 first, for its veins), else the
    deepest. Several ranges (STAR_PREFER_ZONE "virtual+cloud"): the deepest
    inside any of them. A `StarPrefer(lowest=True)` (Stone-lowest, platinize)
    takes the first inside instead.

    STAR_SIGN (owner 2026-12-13: "chases a particular star. In this case
    scorpio") comes first: a usable floor with that sign wins (the deepest
    of them), whatever the zone; when no usable floor has it, the rules
    above pick as before.

    Owner 2026-12-18: a star at its level cap (zodiac.maxed_signs, from the
    stats export) is not a star floor here, unless it is the STAR_SIGN
    choice. None when only maxed star floors are left, unless `maxed_ok`
    (STAR_CHASE_MAXED, owner 2026-12-27, for super stars): then the rules here
    pick among the maxed ones.

    Owner 2026-12-25: STAR_PREFER_ZONE "most_left" / "least_level" rank the
    usable floors by the star's own level (star_rank_mode), after STAR_SIGN
    and instead of the zone; the deepest floor breaks a tie. A floor whose
    glyph is unread is skipped by the ranking, and only when NO usable floor
    can be ranked do the rules above pick instead. An explicit `prefer`
    (platinize, stone_lowest) wins over the level order."""
    from features import zodiac
    maxed = zodiac.maxed_signs()
    if maxed:
        left = [f for f in usable if not _floor_maxed(int(f), maxed)]
        if not left and not maxed_ok:
            return None
        usable = left or usable
    sign = zodiac.wanted()
    if sign:
        mine = sign_floors_of(sign, usable)
        if mine:
            return mine[-1]
    mode = star_rank_mode()
    if mode and not prefer:
        # Only when nothing stronger asked for a range. platinize returns its
        # own StarPrefer(lowest=True) from star_prefer() whatever the setting
        # says, and the level order must not drag it off the Stone floors.
        ranked = _rank_by_level(usable, mode)
        if ranked is not None:
            return ranked
    if prefer:
        inside = [f for f in usable if bp.in_prefer(prefer, f)]
        if inside:
            return inside[0] if getattr(prefer, "lowest", False) else inside[-1]
    return usable[-1]


def star_prefer(default=None):
    """The star tracking preference: ((first, last) or None, log note).
    settings STAR_PREFER_ZONE names the zone outright (owner 2026-12-05);
    with "auto", the zone a waiting target is short of (owner 2026-12-04
    23:10), else the deepest star floor (owner 2026-12-12; was `default`,
    the floor manager's prefer_floors, "19-24").
    The platinize mode always asks for the LOWEST Stone floor (owner
    2026-12-12: "more time on 2 and less on 5").
    Also the Veinmorpher's range below the excess count (owner 2026-12-06)."""
    prefer = parse_range(default)
    note = ""
    vein = None
    mode = policy.current().floor_mode
    if mode == "platinize":
        from features import ore_map
        rng = ore_map.zone_floors("stone") or (1, 8)
        return StarPrefer(rng, lowest=True), " (lowest Stone floor: platinize)"
    try:
        from features import targets
        vein = targets.vein_prefer()
        if vein:
            prefer, note = vein, f" (prefer {vein[0]}-{vein[1]}: {targets.vein_short_zone()} veins short)"
    except Exception:
        pass
    zone = str(getattr(s, "STAR_PREFER_ZONE", "auto") or "auto").strip().lower()
    if zone == "auto" and not vein:
        # Owner 2026-12-12: "Make auto fallback deepest" (was `default`, 19-24).
        return None, " (deepest star floor: STAR_PREFER_ZONE auto, no target short of veins)"
    if zone == "deepest":
        # Owner 2026-12-10: "Set star chasing target to simply the highest":
        # no zone, no waiting target's zone; the deepest star floor (<= STAR_MAX_FLOOR).
        return None, " (deepest star floor: STAR_PREFER_ZONE deepest)"
    if zone in ("most_left", "least_level"):
        # Owner 2026-12-25: rank by the star's own level, not by a zone;
        # pick_sign() does the ranking, so no range is preferred here.
        return None, f" (star level order: STAR_PREFER_ZONE {zone})"
    if zone == "stone_lowest":
        # Owner 2026-12-12: Stone's cheap floors, but start at the LOWEST.
        from features import ore_map
        rng = ore_map.zone_floors("stone") or (1, 8)
        return StarPrefer(rng, lowest=True), " (lowest Stone floor: STAR_PREFER_ZONE stone_lowest)"
    if zone == "stone_2_7":
        # Owner 2026-12-13 (replaces the strict stone_2_6): "change the 2-6
        # stone target to 2-7 ... Outside of 2-7 just fall back as usual":
        # the deepest star floor 2-7, else the deepest (like any zone).
        return (2, 7), " (prefer 2-7: STAR_PREFER_ZONE stone_2_7)"
    if zone != "auto":
        from features import ore_map
        rngs = [ore_map.zone_floors(z) for z in zone.split("+")]
        if rngs and all(rngs):
            rng = rngs[0] if len(rngs) == 1 else tuple(sorted(rngs))
            prefer, note = rng, f" (prefer {bp.prefer_text(rng)}: STAR_PREFER_ZONE {zone})"
    return prefer, note


def star_max_floor():
    """settings.STAR_MAX_FLOOR (owner 2026-12-06: star floors only up to the
    last zone with unlocked veins), or None when 0 (no limit)."""
    try:
        cap = int(getattr(s, "STAR_MAX_FLOOR", 0) or 0)
    except (TypeError, ValueError):
        cap = 0
    return cap if cap > 0 else None


def _show_tab(screen, tap, sleep, world):
    """Tap a Floor Select world tab and return a frame that shows that tab
    (one more tap if the first did not take), or None. 2026-12-20 (owner:
    "Star chasing might be confused with w3 tab"): the panel opens on the
    current floor's world, World 3 since the climb, and the sign read took
    whatever was shown 0.8 s after the tap, so a slow or dropped tab switch
    read World 3 signs as World 1 (or World 2) floors."""
    for _attempt in range(2):
        tap(*WORLD_TABS[world - 1])
        img, ok = poll_frames(screen, lambda im: panel_world(im) == world, 0.8, sleep=sleep)
        if ok:
            return img
    return None


def _world_signs(screen, tap, sleep, world, names=None):
    """On the open floor panel: switch to the World 2 or 3 tab and read its
    sign floors. [] when the world is locked, None when the tab did not show
    (the caller keeps the remembered list). Owner 2026-12-06: star tracking
    in World 2 (the Deepsea veins for the Beach unlock); World 3 since Orion
    (2026-12-25: floors 65, 67, 69, 73 and 75). The tabs have World 1's row
    layout (tests/data/floors/floor_panel_world2_current_44)."""
    img = _show_tab(screen, tap, sleep, world)
    if img is None:
        return None
    img = settled_sign_frame(screen, sleep, img)
    if not world_has_floors(img):
        return []
    try:   # the latest panel, for checking the sign read by eye
        cv2.imwrite(str(s.TEMP_DIR / f"floor_panel_world{world}_last.png"), img)
    except Exception:
        pass
    offset = world_offset(world)
    if names is not None:
        names.update(sign_map(img, offset))
    return [f + offset for f in sign_floors(img)]


def _world3_signs_wanted():
    """World 3 is reached this run and star chasing may go there. Unlike World
    2 it is not tried while the deepest floor is unknown: a tab that does not
    open would throw the other worlds' read away. After a restart
    `_read_sign_panel` restores that floor first."""
    first, cap = world_offset(3) + 1, star_max_floor()
    return _max_floor is not None and _max_floor >= first and (cap is None or cap >= first)


SIGN_REREADS = 2           # more passes over the open panel when a star is missing
SIGN_REREAD_WAIT_S = 1.0   # ... each after this wait (a popup over the panel goes away)


def _missing_signs(names):
    """The stars that must be on the panel but are not in `names` ({floor:
    sign or None}): discovered, below the cap, and every floor they rotate
    through (zodiac.SIGHTING_FLOORS) is reached and read. A sign box covered
    by a popup leaves no trace, not even an unread glyph (live 2026-12-27
    15:17: Orion on 67 was lost and the bot parked on a maxed star). An unread
    glyph on one of the star's floors counts as the star."""
    if not _world3_signs_wanted():
        return []
    from features import zodiac
    levels, maxed = zodiac.levels(), zodiac.maxed_signs()
    return [sign for sign, at in zodiac.SIGHTING_FLOORS.items()
            if levels.get(sign, 0) > 0 and sign not in maxed and max(at) <= _max_floor
            and sign not in names.values()
            and not any(f in names and names[f] is None for f in at)]


def _keep_missing_panels():
    """Keep the World 2 and 3 tabs of a read that lacked a star, to see what
    covered it (the *_last.png files are overwritten by the next pass)."""
    if os.environ.get("OBELISK_NO_DEVICE"):
        return
    for world in (2, 3):
        try:
            shutil.copyfile(str(s.TEMP_DIR / f"floor_panel_world{world}_last.png"),
                            str(s.TEMP_DIR / f"floor_panel_world{world}_missing.png"))
        except Exception:
            pass


def _read_sign_tabs(screen, tap, sleep):
    """One pass over the world tabs of the open floor panel: `(floors, names,
    tab)`, or None when a tab did not show."""
    img = _show_tab(screen, tap, sleep, 1)
    if img is None:
        return None
    img = settled_sign_frame(screen, sleep, img)
    floors = sign_floors(img)
    names = sign_map(img)
    # World 2 too, unless it is known not to be reached (a locked tab reads as
    # no floors; _max_floor is unknown in a run without any floor read).
    tab = 1
    if _max_floor is None or _max_floor > WORLD1_LAST:
        for world in (2, 3) if _world3_signs_wanted() else (2,):
            more = _world_signs(screen, tap, sleep, world, names)
            tab = world
            if more is None:
                return None
            floors = floors + more
    return floors, names, tab


def _read_sign_panel(screen, tap, sleep):
    """Open the floor panel once and record the star sign floors.

    Returns `(floors, tab)` with the panel still open (the caller closes it),
    or `(None, 1)` when the panel did not open. `_open_panel` validates the
    panel title and `sign_floors`/`_world_signs` validate their frames, so a
    failed capture never clears or replaces the remembered list.
    """
    global _sign_floors, _sign_floors_ts, _sign_names, _sign_read_max, _sign_missing
    # A restart forgets the deepest floor, and without it World 3 is skipped
    # (Orion on 73 was lost twice on 2026-12-27); the run state has it.
    sync_max_floor(lambda m: bot_log(m, "TXT"))
    opened = _open_panel(screen, tap, sleep)
    if opened is None:
        return None, 1
    _note_panel(opened)
    read = _read_sign_tabs(screen, tap, sleep)
    if read is None:
        # A failed capture, or a tab never showed: the remembered star floors
        # stay.
        tap(*PANEL_CLOSE)
        sleep(0.5)
        return None, 1
    missing = _missing_signs(read[1])
    if missing:
        _keep_missing_panels()
        for _ in range(SIGN_REREADS):
            sleep(SIGN_REREAD_WAIT_S)
            again = _read_sign_tabs(screen, tap, sleep)
            if again is not None:
                read = again
                if not _missing_signs(read[1]):
                    break
        still = _missing_signs(read[1])
        bot_log(f"[FLOORS] sign read without {', '.join(missing)} (all its floors are reached): "
                + (f"still missing after {SIGN_REREADS} more passes, next look in {SIGN_RETRY_S:.0f}s"
                   if still else "found on another pass"), "TXT")
        missing = still
    floors, names, tab = read
    # The activities read the star floors from the beliefs; this is a record
    # of the panel look. A verified read replaces the remembered list, even
    # when it found no star floor.
    _sign_floors = tuple(sorted({int(f) for f in floors if f is not None}))
    _sign_floors_ts = time.time()
    _sign_names = {int(f): names.get(int(f)) for f in _sign_floors}
    _sign_read_max = _max_floor or 0
    _sign_missing = bool(missing)
    _hud_sign.update(floor=None, ref=None, cand=None, misses=0, rotated=False)   # a fresh read: start over
    return floors, tab


def refresh_sign_floors(screen, tap, sleep, log=None):
    """One panel visit that refreshes `_sign_floors` without moving (4b).

    The star step calls this every SIGN_RECHECK_S while a star claim is due;
    without it the activity claims would never learn a deeper star floor
    after the last look. Returns the floors read, or None when the panel did
    not open; the remembered list is left untouched on a failed read.

    The old star step checked the mine HUD and skipped a possibly
    drone-paused rainbow (Grainbow) floor before it opened the panel. Keep
    both guards here because `_open_panel` taps PANEL_BUTTON before it can
    validate the title: off the mine, or on a Grainbow floor, any tap could
    open the wrong screen or end the pause before the Grainbow marks.
    """
    global _sign_looked
    try:
        from features import catcher, drone_pause
        if drone_pause._last_mode not in (None, "off") and catcher.rainbow_lasting() > 0:
            if log:
                log("[FLOORS] star floor panel skip (paused rainbow floor)")
            return None
    except Exception:
        pass
    img = screen()
    if img is None:
        if log:
            log("[FLOORS] star floor panel skip (no screenshot)")
        return None
    if not on_mine(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)):
        if log:
            log("[FLOORS] star floor panel skip (mine HUD not visible)")
        return None
    _sign_looked = time.time()
    floors, _tab = _read_sign_panel(screen, tap, sleep)
    if floors is None:
        if log:
            log(f"[FLOORS] star floor panel did not open: signs not read, retry in {SIGN_RETRY_S:.0f}s")
        return None
    tap(*PANEL_CLOSE)
    sleep(0.5)
    if log:
        log(f"[FLOORS] star floor panel refreshed: signs on {floors}{sign_note()}")
    return tuple(floors)


_super_tpl = {"ts": 0.0, "exists": False, "warned": False}


def super_star_template_exists(now=None):
    """True when the 3x Super Star icon template is on disk (re-checked once a
    minute). Logs once while it is missing; the super star then counts as absent."""
    now = time.time() if now is None else now
    if not _super_tpl["ts"] or now - _super_tpl["ts"] > 60.0:
        _super_tpl["ts"] = now
        _super_tpl["exists"] = os.path.exists(os.path.join(IMG_DIR, SUPER_STAR_BUFF))
    if not _super_tpl["exists"] and not _super_tpl["warned"]:
        _super_tpl["warned"] = True
        bot_log(f"[FLOORS] super star buff template missing ({SUPER_STAR_BUFF}); "
                "only the telescope buff counts as the star buff until it is cut", "TXT")
    return bool(_super_tpl["exists"])


def telescope_buff(gray):
    """The star generation (telescope "2x") buff shows in the HUD buff column."""
    return _found(gray, STAR_BUFF, STAR_BUFF_ROI, STAR_BUFF_THR)["found"]


def super_star_buff(gray):
    """The 3x Super Star buff shows in the HUD buff column (False without its template)."""
    if not super_star_template_exists():
        return False
    return _found(gray, SUPER_STAR_BUFF, SUPER_STAR_BUFF_ROI, SUPER_STAR_BUFF_THR)["found"]


def star_buff(gray):
    """A star buff is on: the telescope 2x OR the 3x Super Star icon."""
    return bool(telescope_buff(gray) or super_star_buff(gray))


_exp_tpl = {"ts": 0.0, "exists": False, "warned": False}


def exp_buff_template_exists(now=None):
    """True when the 3x Experience icon template is on disk (re-checked once a
    minute). Logs once while it is missing; the buff then counts as absent."""
    now = time.time() if now is None else now
    if not _exp_tpl["ts"] or now - _exp_tpl["ts"] > 60.0:
        _exp_tpl["ts"] = now
        _exp_tpl["exists"] = os.path.exists(os.path.join(IMG_DIR, EXP_BUFF))
    if not _exp_tpl["exists"] and not _exp_tpl["warned"]:
        _exp_tpl["warned"] = True
        bot_log(f"[FLOORS] 3x Experience buff template missing ({EXP_BUFF}); the buff counts as absent", "TXT")
    return bool(_exp_tpl["exists"])


def exp_buff(gray):
    """The Elixir "3x Experience" buff shows in the HUD buff column (False without its template)."""
    if gray is None or not exp_buff_template_exists():
        return False
    return _found(gray, EXP_BUFF, EXP_BUFF_ROI, EXP_BUFF_THR)["found"]


def starburst_buff(gray):
    """The Starburst drone fuel buff shows in the HUD buff column."""
    if gray is None:
        return False
    return _found(gray, STARBURST_BUFF, STARBURST_BUFF_ROI, STARBURST_BUFF_THR)["found"]


def note_buffs(gray, now=None):
    """Look at the buff column of one mine frame and keep when the 3x
    Experience buff and a star buff were last seen (state.exp_buff_seen_ts,
    state.star_buff_seen_ts, state.buff_frame_ts). Callers: the buff_zone
    watcher on star stream frames, manage_autofire on its own frame, the
    prestige hold on a fresh screenshot. Returns (exp, star) for this frame."""
    now = time.time() if now is None else now
    exp, star = bool(exp_buff(gray)), bool(star_buff(gray))
    state.buff_frame_ts = now
    if exp:
        state.exp_buff_seen_ts = now
    if star:
        state.star_buff_seen_ts = now
    return exp, star


def buff_frame_fresh(now=None, max_age=BUFF_SEEN_S):
    """A mine frame's buff column was looked at within `max_age` seconds."""
    now = time.time() if now is None else now
    ts = float(getattr(state, "buff_frame_ts", 0.0) or 0.0)
    return bool(ts) and now - ts <= max_age


def exp_buff_active(now=None):
    """The 3x Experience buff was seen within BUFF_SEEN_S (a missed frame or
    two does not end it; no frame for longer counts as not active)."""
    now = time.time() if now is None else now
    ts = float(getattr(state, "exp_buff_seen_ts", 0.0) or 0.0)
    return bool(ts) and now - ts <= BUFF_SEEN_S


def star_buff_active(now=None):
    """A star buff (telescope 2x or 3x Super Star) was seen within BUFF_SEEN_S."""
    now = time.time() if now is None else now
    ts = float(getattr(state, "star_buff_seen_ts", 0.0) or 0.0)
    return bool(ts) and now - ts <= BUFF_SEEN_S


def exp_buff_autofire():
    """settings.EXP_BUFF_AUTOFIRE (live, default on)."""
    return bool(getattr(s, "EXP_BUFF_AUTOFIRE", True))


BUFF_WATCH_EVERY_S = 4.0   # legacy star_buff_end cadence (BUFF_ZONE_MODE off)
BUFF_WATCH_MISSES = 3      # legacy: misses in a row (>= 8 s) before it queues the floor manager
BUFF_FAST_MISSES = 4       # BUFF_ZONE_MODE observe/act: stream frames without the icon ...
BUFF_FAST_MIN_S = 1.5      # ... spanning at least this long (a banner hides it for a frame or two)
_buff_miss_since = 0.0
_buff_eval_ts = 0.0


def buff_parked():
    """Parked on a star floor only because of the star buff (prestige-run
    buff park, or the buff_only / immediate modes); not the final follow."""
    return bool(_buff_parked) or (bool(getattr(state, "star_floor_active", False)) and not _parked_final)


def release_buff_park(log, why="star buff ended"):
    """Leave a buff park at once (owner 2026-12-11: "immediately leaving the
    floor when buff is done"): clear the park and wake the floor Auto guard,
    which switches Auto back on as soon as it gets the action lock (before:
    its next 30 s check, up to ~45 s after the buff ended). The final follow
    (_parked_final) is not a buff park and is left alone."""
    global _buff_parked
    if not buff_parked():
        return False
    _buff_parked = False
    state.star_floor_active = False
    # Owner 2026-12-20 ("drone unpause is happening too slowly"): the watcher
    # has seen the icon missing over several frames, so the buff is over now.
    # Without this the BUFF_SEEN_S grace kept `star_buff` true for the floor
    # check the end queued, which kept the park, and the climb (floor Auto on,
    # drones running) waited for the next 30 s check.
    state.star_buff_seen_ts = 0.0
    log(f"[FLOORS] {why} -> leaving the star floor (floor Auto guard woken)")
    try:
        from features import floor_auto
        floor_auto.wake()
    except Exception:
        pass
    return True


def star_buff_end_detect(frame):
    """Watcher (owner 2026-12-10: the buff end was noticed 1-2 min late by the
    30 s floor manager): while parked for the buff, a frame without the buff
    icon counts as a miss (shared with the floor manager's count, so the
    triggered run leaves at once). It runs on every star stream frame
    (Watcher.fast): BUFF_FAST_MISSES misses spanning BUFF_FAST_MIN_S is a hit.
    BUFF_ZONE_MODE off keeps the old pace: one look per BUFF_WATCH_EVERY_S,
    BUFF_WATCH_MISSES in a row."""
    global _buff_misses, _buff_miss_since, _buff_eval_ts
    img, gray, now = frame.img, frame.gray, frame.ts
    if not buff_parked():
        _buff_miss_since = 0.0
        return None
    fast = str(getattr(s, "BUFF_ZONE_MODE", "act")).strip().lower() != "off"
    if not fast and now - _buff_eval_ts < BUFF_WATCH_EVERY_S:
        return None
    _buff_eval_ts = now
    if gray is None:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if star_buff(gray):
        _buff_misses = 0
        _buff_miss_since = 0.0
        return None
    if not _buff_miss_since:
        _buff_miss_since = now
    _buff_misses += 1
    need = BUFF_FAST_MISSES if fast else BUFF_WATCH_MISSES
    if _buff_misses < need or (fast and now - _buff_miss_since < BUFF_FAST_MIN_S):
        return None
    release_buff_park(bot_log, f"star buff gone ({_buff_misses} checks)")
    return f"star buff gone ({_buff_misses} checks)"


def log_line(msg):
    bot_log(msg, "FULL")
