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
import time

import cv2
import numpy as np

import config.app_state as state
import config.settings as s
from core import stuck_guard
from core.file_logger import bot_log
from core.vision import IMG_DIR, find_template
from game.bombs import BOMB_NAMES
from game.zones import MIN_SIGN_FLOOR, WORLD1_LAST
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
BUFF_SEEN_S = 10.0     # a buff seen this recently counts as on (a banner hides the column for a frame or two)
AUTOCATCH_ROI = (0, 480, 150, 1000)
PANEL_BUTTON = (840, 660)        # opens Floor Select
PANEL_TITLE = "workflows/hud/floor_select_title_tpl.png"
PANEL_TITLE_ROI = (60, 100, 400, 170)
WORLD1_TAB = (582, 134)
WORLD2_TAB = (658, 134)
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


def pets_mode():
    """Owner 2026-12-10, FLOOR_PRIORITY "pets": progression floors with short
    runs that level the Happy-Bot pet (any level-up at level 100+ may level
    it) and the Dwarf pet quest (World 2+ base upgrade buys): the prestige at
    PETS_PRESTIGE_LEVEL (features/workflows._prestige_check_xp), Buy All
    without the BUY_ALL_PASSES limit (features/econ.buy_all_spent) and once
    more before the prestige (workflow prestige, condition pets_mode).
    True in happybot mode too (its runs buy the same way)."""
    from features.policy import strategy
    return strategy.current().buy.buy_all_unlimited


def happybot_mode():
    """Owner 2026-12-11, FLOOR_PRIORITY "happybot": pets mode tuned for
    Happy-Bot level-ups at 100+ (tools/happybot_model.py): progression floors
    (no floor cap: World 2 is reached when the run gets there), the prestige
    at HAPPYBOT_PRESTIGE_LEVEL, and the Exp Bomb from a World 1 floor
    (happybot_tiers) instead of after Exp Gain."""
    from features.policy import strategy
    return strategy.current().floor_mode == "happybot"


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
    return econ.exp_gain_ready()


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
    the shadow beliefs use (no latch move, no log)."""
    if policy.current().floor_mode != "delve_stars":
        return False
    return vein_excess_peek() if peek else _vein_excess()


def target_yield():
    """Why a targeted upgrade gives up its farm floor now, or "": the star
    buff runs (owner 2026-12-12, "apply fix as standard": star tracking goes
    before target farming while the buff is on, every floor mode), or the
    Veinmorpher is in excess in "delve_stars" (vein_yield)."""
    if star_buff_active():
        return "the star buff is on"
    if vein_yield():
        return "the Veinmorpher is in excess"
    return ""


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
_sign_checked_floor = None  # deepest floor at the last "no star floor >= 19 yet" look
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
_hold_seen = (False, 0.0)       # (the last published decision carried a hold hand, when)
HOLD_RUNNING_MAX_AGE_S = 90.0   # = transmute_hold.HAND_MAX_AGE_S: older counts as not running


def hold_running(now=None):
    """The transmute hold already runs (owner 2026-12-13, stocks.start): the
    last published decision carried a hold hand, at most
    HOLD_RUNNING_MAX_AGE_S ago. A check that publishes no decision does not
    touch it (review P3, PR #27): one skipped check must not end a hold that
    spends its stock below stocks.start. Read before this check decides."""
    running, ts = _hold_seen
    now = time.time() if now is None else now
    return bool(running) and now - ts <= HOLD_RUNNING_MAX_AGE_S


DELVE_WORKFLOW = "contracts_delve"


def excess():
    """(BOMB_EXCESS, BOMB_EXCESS_RANGE): the owner's "we have excess" count."""
    return int(getattr(s, "BOMB_EXCESS", 1050)), int(getattr(s, "BOMB_EXCESS_RANGE", 100))
_parked_floor = None   # star floor the bot moved to
_sign_looked = 0.0     # last floor panel look for star floors
_sign_prefer = None    # the floor preference of the last star-floor pick
_sign_floors = ()      # the star floors on the last panel read (shadow beliefs)
_sign_floors_ts = 0.0  # when that read happened
_sign_names = {}       # {star floor: zodiac sign or None} from the same read (STAR_SIGN)
_tele_misses = 0
SIGN_RECHECK_S = 600.0


def reset_after_prestige():
    """A prestige puts the miner back on floor 1: re-evaluate everything."""
    global _applied, _max_floor, _floor_checked, _world1_done, _parked_final, _buff_misses, _sign_checked_floor
    global _parked_floor, _sign_looked, _tele_misses, _climb_logged, _buff_parked
    global _sign_floors, _sign_floors_ts, _sign_names
    global last_decision, last_decision_ts, _last_decide_line, _hold_seen
    _applied = None
    _hold_seen = (False, 0.0)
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
    _sign_checked_floor = None
    _parked_floor = None
    _sign_looked = 0.0
    _sign_floors = ()
    _sign_floors_ts = 0.0
    _sign_names = {}
    # The phase 4a claim memory belongs to the run: a contract hold from the
    # old run must not claim a floor in the new one.
    state.policy_claims = {}
    _tele_misses = 0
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


def offer_hud_frame(img_bgr, ts):
    """Star stream frames (every ~0.43 s, features/star_stream.py): while
    parked on an exactly read star floor, watch its HUD sign box; on the
    first frame that marks a rotation queue an urgent floor check, whose
    sign read is then due (workflows._star_signs_due). Never raises."""
    try:
        if not getattr(state, "star_floor_active", False) or _parked_floor is None:
            return
        from features import detect_floor
        here = detect_floor.known_floor()
        if here is None or int(here) != int(_parked_floor):
            return
        was = _hud_sign["rotated"]
        if note_hud_sign(img_bgr, int(_parked_floor), float(ts)) and not was:
            bot_log(f"[FLOORS] the sign on floor {_parked_floor} changed (rotation seen on the HUD) "
                    "-> floor check queued to read the signs", "TXT")
            from features import workflows
            workflows.queue_run("floor_manager", priority="urgent", expires_s=60,
                                source="a star sign rotation")
    except Exception:
        pass


def _found(gray, tpl, roi, thr):
    return find_template(gray, tpl, roi=roi, threshold=thr)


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
    adds 42 (World 1 is floors 1-42)."""
    b, g, r = (img_bgr[..., i].astype(int) for i in range(3))
    green = ((g > 150) & (g > r + 60) & (g > b + 60)).astype(np.uint8)
    red = ((r > 130) & (r > g + 70) & (r > b + 70)).astype(np.uint8)
    sel = _blobs(green, (540, 115, 860, 155), w=(25, 70), h=(25, 45), area=500)
    buttons = _blobs(red, (280, 160, 780, 1270)) + _blobs(green, (280, 160, 780, 1270))
    if not sel or not buttons:
        return None
    floors = [2 * int(round((y - FLOOR_ROW0_Y) / FLOOR_PITCH)) + 1 + (1 if x > 500 else 0) for x, y in buttons]
    world = 1 + int(round((sel[0][0] - WORLD1_TAB[0]) / float(WORLD2_TAB[0] - WORLD1_TAB[0])))
    return max(floors) + 42 * (world - 1)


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
    world = 1 + int(round((sel[0][0] - WORLD1_TAB[0]) / float(WORLD2_TAB[0] - WORLD1_TAB[0])))
    return floor + 42 * (world - 1)


def _read_max_floor(screen, tap, sleep, log=lambda m: None):
    global _max_floor, _floor_checked
    _floor_checked = time.time()
    img = _open_panel(screen, tap, sleep)
    if img is None:
        return None
    _note_panel(img)
    value = panel_max_floor(img)
    tap(*PANEL_CLOSE)
    sleep(0.6)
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
    legacy = None if hunting is None else (
        str(getattr(s, "BOMB_GRAINBOW_PAUSE_MODE", "grainbow")) if hunting else "off")
    if want is _UNSET:
        want = legacy
    last_trace.update(drone=want, legacy_drone=legacy, drone_because=why)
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


def chain_kept_running():
    """Owner 2026-12-09: while upgrade buying is off (CRAFT_BUY_UPGRADES false,
    the "reach floor 46 without upgrades" challenge) the Chain bomb stays
    unpaused on every floor. Phase 1 delegate to strategy.chain.always_running."""
    from features.policy import strategy
    return strategy.current().chain.always_running


def destruct_floor():
    return int(getattr(s, "BOMB_DESTRUCT_FLOOR", 60))


def drones_wanted(floor, exact, applied=None, forced=None):
    """The right drone toggle's wanted look (owner 2026-12-12, strategy
    `drones.pause_below_floor`): "paused" on a read floor below the setting while
    Grainbow is off (drones interfere with the auto bomber, and bombs clear
    those floors alone), "running" from it or with Grainbow on; None (leave
    it) on a guessed floor. With the setting 0 the toggle keeps its old
    rule: always running. `forced`: the prestige workflow's forced bomb on
    this check; the inverted hold's exception does not apply then.

    Phase 6: this is the reverse shadow only. The old key is gone; a missing
    value reads as its old default 0, so the shadow keeps answering what the
    pre-phase-6 code would have done. The live toggle is the table's
    (features/policy/drones.py)."""
    try:
        below = int(getattr(s, "DRONE_PAUSE_BELOW_FLOOR", 0) or 0)
    except (TypeError, ValueError):
        below = 0
    if below <= 0 or "rainbow" in policy.current().activities:
        return "running"
    if applied == "transmuter" and not inverted_hold_here(floor if exact else None, forced):
        # Owner 2026-12-12: the Transmuter does no damage (game setting); with it
        # on auto-fire and no hand-fired clear, paused drones would clear nothing.
        # Not on an inverted-hold floor: there the hand-pressed Plenty clears and
        # the drones stay paused (docs/INVERTED_HOLD.md section 6).
        return "running"
    if not exact or floor is None:
        return None
    return "paused" if floor < below else "running"


_drones_paused = False   # the right drone toggle was last seen paused (DRONE_PAUSE_BELOW_FLOOR)


def drones_paused():
    """True when the right drone toggle was last seen paused (set by the
    auto-fire step's DRONE_PAUSE_BELOW_FLOOR rule, cleared when the leave-mine
    hook switches it back on). For the transmute hold worker (3f9bee80)."""
    return bool(_drones_paused)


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
    drones_wanted takes over again on the next auto-fire check on the mine.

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
    global _drones_paused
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
    pressing = _hand_pressing()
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


def _acquire_hook():
    """state.ingame_action_lock acquire hook (config.app_state.ActionLock;
    coordinator 2026-12-12, PR #11: "unpause prior to another workflow getting
    the lock"). Runs in the thread that just took the lock, before its own
    body: `restore_for_hold`. The hold's own drone / Chain decider
    (HOLD_DECIDERS, floor_manager) is exempt; its floor moves go through
    `_open_panel`, which restores first. Never raises (ActionLock swallows
    it too)."""
    if not (_chain_held or _hand_pressing()):
        return
    if state.acquiring_slug() in HOLD_DECIDERS:
        return       # the hold's own drone / Chain decision (see HOLD_DECIDERS)
    restore_for_hold("another feature took the action lock")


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
    global _repause_pending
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


def chain_floor():
    """The Chain floor: the strategy's `chain.run_floor` (0 = the destruct
    floor), the same row the table reads through `features/beliefs.py`.
    Phase 6 retired the old `CHAIN_RUN_FLOOR` attribute; reading it here made
    the reverse shadow answer the destruct floor after every migration."""
    try:
        run_floor = int(policy.current().chain.run_floor or 0)
    except (AttributeError, TypeError, ValueError):
        # A legacy adapter or a partially built test record may not carry the
        # row; the old default is 0 (the destruct floor), as before phase 6.
        run_floor = 0
    return run_floor or destruct_floor()


def chain_wanted(floor, exact, hunting, forced=None):
    """The Chain bomb toggle's wanted state: "running" | "paused" | None
    (leave it). Running deep (from `chain.run_floor`) or while Grainbow hunts
    (owner: the pause stops it too), paused otherwise on a read floor; the
    no-upgrades challenge keeps it running on every floor (owner 2026-12-09).
    On an inverted-hold floor paused (docs/INVERTED_HOLD.md 6, fast tests
    2026-12-12: the Chain bomb clears rock sets on its own, so the
    hand-pressed bomb, Plenty or the Veinmorpher, would no longer be the only
    clear). Precedence (coordinator 2026-12-12): Grainbow hunting beats the
    inverted pause, the inverted pause beats the challenge (its preset is
    deferred), and while the prestige's forced bomb decides (`forced`) the
    inverted pause does not apply, so something always clears.
    `floor` is the read floor or None, `exact` the detector's floor."""
    deep = (floor >= chain_floor() if floor is not None else None) if exact else None
    chain = "running" if deep or hunting else ("paused" if hunting is False and deep is False else None)
    if policy.current().chain.always_running:   # owner 2026-12-09: no-upgrades challenge
        chain = "running"
    if hunting is False and exact and floor is not None and inverted_hold_here(floor, forced):
        chain = "paused"
    return chain


def pick_destruct():
    """Owner 2026-12-04: Mega or Infinity, whichever has more charges; it
    stays on until it is below BOMB_DESTRUCT_MIN (no flip-flop); both below:
    the Founders bomb, back to Mega/Infinity from DESTRUCT_RESUME x the min."""
    return bp.pick_destruct(_applied, _last_destruct, int(getattr(s, "BOMB_DESTRUCT_MIN", 50)))


def _resource_rest(parked, resource_bombs, resource_min, saving):
    """'early' or 'off' for when the Exp Bomb is not wanted. Deep delve: a
    resource bomb fires while either has charges (restarting from BOMB_EXCESS_RANGE), whatever the excess count
    or a queued target's saving. An armed target owns the charges; a queued
    one (saving for ...) only needs the bank (min_charges 1700 total), so
    from the excess count on (1050 per bomb) the threshold rule decides
    (owner 2026-12-04 17:30: a capped bomb only wastes its recharge)."""
    return bp.resource_rest(parked, resource_bombs, resource_min, saving, delve_on, _last_early, _applied,
                            *excess())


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


def deep_run():
    """Owner 2026-12-04: on a deep run (no prestige rule, World 1 cleared this
    run) Plenty / Transmuter come before the Exp Bomb. Missing means never
    (plan 2.2 item 4): a missing auto_prestige entry reads as no prestige.
    """
    from features.policy import strategy
    return bool(_world1_done) and strategy.current().prestige.rule == "never"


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
    return str(getattr(s, "TRANSMUTE_HOLD", "off")).strip().lower() in hold_bands.MODES


def transmute_hold_mode(exact):
    """The hold mode on this floor: off | long | pulse | alternate | inverted
    (features/policy/hold_bands.py, the resolver the bomb table uses too).
    `exact` is the read floor or None. TRANSMUTE_HOLD_BANDS picks the mode
    per floor; with no bands TRANSMUTE_HOLD applies from
    TRANSMUTE_HOLD_MIN_FLOOR (owner 2026-12-12, 60: "60:long")."""
    from features.policy import hold_bands
    return hold_bands.hold_mode_for(exact, exact is not None, _hold_cfg())


def transmute_hold_here(exact):
    """The hold's slot swap applies on this floor: the floor's band names a
    mode (owner 2026-12-12, TRANSMUTE_HOLD_MIN_FLOOR 60 == band "60:long").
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


def restore_held_chain(screen, tap, sleep, log=None, why="the inverted hold stopped"):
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
    return {"grainbow_pause_mode": str(getattr(s, "BOMB_GRAINBOW_PAUSE_MODE", "grainbow")),
            "farm_pulse": bool(getattr(s, "BOMB_FARM_PULSE", False)),
            "destruct_floor": destruct_floor(),
            "grainbow_max_floor": int(getattr(s, "BOMB_GRAINBOW_MAX_FLOOR", 30)),
            "mine_holds": mine_holds_on(), "mine_holds_min_floor":
                int(getattr(s, "MINE_HOLDS_MIN_FLOOR", 0) or 0)}


def hold_table_wants(floor, applied="transmuter", assume_ready=False):
    """(chain, right): what the #6 Chain and drone tables want on this read
    floor (None = leave it), with the hold fact as the floor check feeds it.
    The inverted worker asks this, not the legacy chain_wanted /
    drones_wanted, so its own Chain pause and drone gate agree with what the
    floor check actuates (else the actuator would undo the hold's pause on
    every check: merge onto saturn-autoplay, PR #11). `assume_ready`: the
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
        decision = arbiter.decide(snap, arbiter.intents_from(snap, now), now)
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
    _hold_seen = (bool(decision.hand), now)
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
        farm_pulse=bool(getattr(s, "BOMB_FARM_PULSE", False)), strategy=record)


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
    global _decision_check, last_decision, last_decision_ts
    _decision_check += 1
    try:
        return _manage_autofire(screen, tap, sleep, log, tiers=tiers, resource_bombs=resource_bombs,
                                resource_min=resource_min, force=force)
    finally:
        if _decision_published != _decision_check:
            last_decision, last_decision_ts = None, 0.0


def _manage_autofire(screen, tap, sleep, log, tiers=EXP_FLOOR_TIERS, resource_bombs=True, resource_min=None,
                    force=None):
    """One check of the auto-fire slot; returns a short result. Observes the
    panel, the slot and the floor, asks the arbiter's bomb table
    (features/policy/autofire.py) and actuates its bomb. Also reads the
    deepest floor (floor panel) until World 1 is cleared and records the Exp
    charge count whenever the bomb panel is open.
    `force`: the workflow's forced bomb (the prestige's Transmuter, settings
    PRESTIGE_TRANSMUTER), row 1's input."""
    global _applied, _last_exp_count, _panel_read_ts, last_decision, last_decision_ts, _last_vein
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
            sleep(1.0)
            fresh = screen()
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
        deep = (floor >= chain_floor() if floor is not None else None) if exact else None   # Chain only
        hunting = grainbow_hunting()   # fresh floor only; None = a guess: change nothing
        # Reverse shadow: the legacy Chain answer (`chain.run_floor`, the
        # buying coupling) next to the table's (owner decision f).
        legacy_chain = "running" if deep or hunting else (
            "paused" if hunting is False and deep is False else None)
        if policy.current().chain.always_running:   # the legacy coupling; the strategy row now
            legacy_chain = "running"
        # Reverse shadow: the old right-toggle rule (DRONE_PAUSE_BELOW_FLOOR).
        legacy_right = drones_wanted(floor, exact, _applied, forced=force)
        legacy_drone = None if hunting is None else (
            str(getattr(s, "BOMB_GRAINBOW_PAUSE_MODE", "grainbow")) if hunting else "off")
        table_cfg = _table_cfg()
        try:
            table_facts = facts.live(floor=floor, exact=bool(exact), applied=_applied, hunting=hunting,
                                     strategy=policy.current(), cfg=table_cfg,
                                     paused=bool(getattr(state, "automation_paused", False)),
                                     target_floor=getattr(state, "target_floor", None),
                                     target_veins=bool(getattr(state, "target_veins", "")),
                                     away=False,       # a floor check is not a leave
                                     hold_mode=hold_fact(exact, force))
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
            # break the floor check: fall back to the legacy answers computed
            # above and leave the right toggle alone.
            reason = f"table error: {type(exc).__name__}: {exc}"
            chain_want, chain_why = legacy_chain, reason
            pause_want, pause_why = legacy_drone, reason
            right_want, right_why = None, reason
            fixed, fixed_why = {"cherry": "paused"}, reason
            state.mine_holds_allowed = None
            state.mine_holds_floor = None
            last_trace["table_error"] = reason
        last_trace.update(chain=legacy_chain, legacy_chain=legacy_chain, hunting=hunting,
                          chain_table=chain_want, chain_because=chain_why,
                          drone_table=pause_want, drone_because=pause_why,
                          toggles=fixed, toggles_because=fixed_why, legacy_suit=None,
                          right=right_want, right_because=right_why, legacy_right=legacy_right)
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
        # Phase 4d suits: the protocol row for the bomb in use, after the
        # slot read so the bomb is the screen's answer. The Grainbow run owns
        # the suits while hunting (its golden clear row acts there, urgent),
        # and a paused bot changes nothing.
        suit_facts = facts.live(floor=floor, exact=bool(exact), applied=_applied, hunting=hunting,
                                strategy=policy.current(), cfg=table_cfg,
                                paused=bool(getattr(state, "automation_paused", False)),
                                target_floor=getattr(state, "target_floor", None),
                                target_veins=bool(getattr(state, "target_veins", "")),
                                away=False,       # a floor check is not a leave
                                hold_mode=hold_fact(exact, force))
        suit_want, suit_urgent, suit_why = drone_policy.suit(suit_facts)
        from features import drone_suits
        # The comparison fields: `suit_interim` is the pair the live interim
        # switcher acts on for the bomb in the slot (`suit_switch` says whether
        # it is on), next to the protocol's pair and who is allowed to act.
        last_trace.update(suit_table=suit_want, suit_urgent=suit_urgent, suit_because=suit_why,
                          suit_actuate=drone_suits.protocol_actuate_enabled(),
                          suit_switch=drone_suits.switch_enabled(),
                          suit_interim=drone_suits.PAIRS.get(_applied))
        if suit_want and hunting is not True and not getattr(state, "automation_paused", False):
            # settle journals its own status ("shadow" while SUIT_PROTOCOL_ACTUATE
            # is off, when the interim is the one acting) and opens no menu then.
            # This is the ONE suit decision per auto-fire step (audit B2): the
            # call holds the floor and the hold fact, so guard 1 (a guessed
            # floor keeps the suits) is honoured; the workflow step no longer
            # settles a second time. `urgent` is the golden clear (no hold).
            # `force` is the prestige's forced bomb: a forced step never opens the
            # Drones menu, whatever the strategy's prestige rule says.
            rec = drone_suits.settle(screen, tap, sleep, log, suit_want, urgent=bool(suit_urgent),
                                     blocked=("prestige" if force or prestige_runs() else ""))
            last_trace["suit_status"] = rec["status"]
            if "not back on the mine" in str(rec.get("why") or ""):
                # A failed visit left the Drones menu open: the panel reads and the
                # auto-fire taps below would land on it (CodeRabbit F4 on PR #13).
                log("[FLOORS] suit swap left the Drones menu open -> floor check stops")
                return "suit swap left the mine"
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
        sleep(1.0)
        opened = True
    try:
        img = screen()
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img is not None else None
        if gray is None or not _found(gray, EXP_BOMB, BOMB_ROI, 0.85)["found"]:
            return _settled("bomb panel not visible")
        if want == "off":
            stop = _found(gray, AF_STOP, AF_ROI, 0.85)
            if stop["found"]:
                tap(stop["cx"], stop["cy"])
                sleep(0.8)
                img = screen()
                if img is None or _found(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), AF_STOP, AF_ROI, 0.85)["found"]:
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
            sleep(0.7)
        tap(*AF_BOMBS[want])
        sleep(0.6)
        img = screen()
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        auto = _found(gray, AF_AUTO, AF_ROI, 0.85)
        if not auto["found"]:
            return _settled("Auto button not found")
        tap(auto["cx"], auto["cy"])
        ok = False
        for _ in range(3):  # the slot icon brightens a moment after the tap
            sleep(0.8)
            img = screen()
            if img is None:
                continue
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            shown = slot_bomb(gray)
            # Veinmorpher: an unsure slot read is accepted too (its template is
            # from one live frame); no other bomb's icon is.
            ok = _found(gray, AF_STOP, AF_ROI, 0.85)["found"] and (
                shown == want or (want == "veinmorph" and shown is None))
            if ok:
                break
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
                    sleep(0.4)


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
        sleep(1.0)
        opened = True
    try:
        img = screen()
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
            sleep(0.6)
            img = screen()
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
                    sleep(0.4)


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
        sleep(0.7)
    return False


def close_floor_select(gray, screen, tap, sleep):
    """Floor Select open (its title at the top): tap its X; True when it
    was open and is closed now (one retry for a dropped tap)."""
    if gray is None or not _found(gray, PANEL_TITLE, PANEL_TITLE_ROI, 0.85)["found"]:
        return False
    for _ in range(2):
        tap(*PANEL_CLOSE)
        sleep(0.8)
        img = screen()
        if img is not None and not _found(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), PANEL_TITLE,
                                          PANEL_TITLE_ROI, 0.85)["found"]:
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
    sleep(1.2)
    img = screen()
    if img is None or not _found(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), PANEL_TITLE, PANEL_TITLE_ROI, 0.85)["found"]:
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
    return " (" + ", ".join(f"{f} {n or '?'}" for f, n in sorted(_sign_names.items())) + ")"


def sign_floors_of(sign, usable):
    """The floors in `usable` whose last read sign is `sign`."""
    return [f for f in usable if _sign_names.get(int(f)) == sign]


def pick_sign(usable, prefer=None):
    """The star floor to park on: the deepest one inside `prefer` (owner
    2026-12-04: the Virtual zone 19-24 first, for its veins), else the
    deepest. Several ranges (STAR_PREFER_ZONE "virtual+cloud"): the deepest
    inside any of them. A `StarPrefer(lowest=True)` (Stone-lowest, platinize)
    takes the first inside instead.

    STAR_SIGN (owner 2026-12-13: "chases a particular star. In this case
    scorpio") comes first: a usable floor with that sign wins (the deepest
    of them), whatever the zone; when no usable floor has it, the rules
    above pick as before."""
    from features import zodiac
    sign = zodiac.wanted()
    if sign:
        mine = sign_floors_of(sign, usable)
        if mine:
            return mine[-1]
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
    if zone == "stone_lowest":
        # Owner 2026-12-12: Stone's cheap floors, but start at the LOWEST.
        from features import ore_map
        rng = ore_map.zone_floors("stone") or (1, 8)
        return StarPrefer(rng, lowest=True), " (lowest Stone floor: STAR_PREFER_ZONE stone_lowest)"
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


def _world2_signs(screen, tap, sleep, names=None):
    """On the open floor panel: switch to the World 2 tab and read its sign
    floors (+42). [] when World 2 is locked or unreadable. Owner 2026-12-06:
    star tracking in World 2 (the Deepsea veins for the Beach unlock). The tab
    has World 1's row layout (tests/data/floors/floor_panel_world2_current_44)."""
    tap(*WORLD2_TAB)
    sleep(0.8)
    img = screen()
    if img is None or not world_has_floors(img):
        return []
    try:   # the latest World 2 panel, for checking the sign read by eye
        cv2.imwrite(str(s.TEMP_DIR / "floor_panel_world2_last.png"), img)
    except Exception:
        pass
    if names is not None:
        names.update(sign_map(img, WORLD1_LAST))
    return [f + WORLD1_LAST for f in sign_floors(img)]


def _hold_floor(screen, tap, sleep, log, target):
    """Prestige runs (owner 2026-12-08): stay on the climb floor `target` for
    the rest of the run (the deepest floor that still insta-clears; 49 has
    Super crit+ only and mined ~17-57x slower). One panel visit to move
    there; afterwards only when the floor reading shows another floor.
    Returns (result, target or None)."""
    global _parked_floor
    from features import detect_floor
    here = detect_floor.known_floor()
    if getattr(state, "star_floor_active", False) and _parked_final and _parked_floor == target \
            and here in (None, target):
        return f"holding floor {target}", target
    opened = _open_panel(screen, tap, sleep)
    if opened is None:
        return "floor panel did not open", None
    _note_panel(opened)
    world = 2 if target > WORLD1_LAST else 1
    tap(*(WORLD2_TAB if world == 2 else WORLD1_TAB))
    sleep(0.8)
    tap(*floor_button(target - WORLD1_LAST * (world - 1)))
    sleep(1.5)
    _parked_floor = target
    _note_move(target)
    log((f"[FLOORS] prestige run: holding the climb floor {target} until the prestige" if policy.current().prestige.rule != "never"
         else f"[FLOORS] holding floor {target} (DEEP_HOLD_FLOOR)")
        + (f" (was on {here})" if here is not None else ""))
    return f"moved to floor {target}", target


def _off_park():
    """The exact floor read is not the parked star floor: something else moved
    the miner (2026-12-12 20:21: a test session left it on floor 2 while the
    follower still counted itself parked on 46 and stayed)."""
    try:
        from features import detect_floor
        here = detect_floor.known_floor()
    except Exception:
        return False
    return here is not None and _parked_floor is not None and int(here) != int(_parked_floor)


def _read_sign_panel(screen, tap, sleep):
    """Open the floor panel once and record the star sign floors.

    Returns `(floors, tab)` with the panel still open (the caller closes it),
    or `(None, 1)` when the panel did not open. `_open_panel` validates the
    panel title and `sign_floors`/`_world2_signs` validate their frames, so a
    failed capture never clears or replaces the remembered list.
    """
    global _sign_floors, _sign_floors_ts, _sign_names
    opened = _open_panel(screen, tap, sleep)
    if opened is None:
        return None, 1
    _note_panel(opened)
    tap(*WORLD1_TAB)
    sleep(0.8)
    img = screen()
    if img is None:
        # A failed capture must not wipe the remembered star floors.
        tap(*PANEL_CLOSE)
        sleep(0.5)
        return None, 1
    floors = sign_floors(img)
    names = sign_map(img)
    # World 2 too, unless it is known not to be reached (a locked tab reads as
    # no floors; _max_floor is unknown after a restart).
    tab = 1
    if _max_floor is None or _max_floor > WORLD1_LAST:
        floors = floors + _world2_signs(screen, tap, sleep, names)
        tab = 2
    # The activities read the star floors from the beliefs; this is a record
    # of the panel look. A verified read replaces the remembered list, even
    # when it found no star floor.
    _sign_floors = tuple(sorted({int(f) for f in floors if f is not None}))
    _sign_floors_ts = time.time()
    _sign_names = {int(f): names.get(int(f)) for f in _sign_floors}
    _hud_sign.update(floor=None, ref=None, cand=None, misses=0, rotated=False)   # a fresh read: start over
    return floors, tab


def refresh_sign_floors(screen, tap, sleep, log=None):
    """One panel visit that refreshes `_sign_floors` without moving (4b).

    Phase 4b replaced the live `manage_star_floor` call, so without this the
    activity claims would never learn a deeper star floor after the last
    look. Returns the floors read, or None when the panel did not open; the
    remembered list is left untouched on a failed read.

    The live star step checked the mine HUD and skipped a possibly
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
        return None
    tap(*PANEL_CLOSE)
    sleep(0.5)
    if log:
        log(f"[FLOORS] star floor panel refreshed: signs on {floors}{sign_note()}")
    return tuple(floors)


def _move_to_deepest_sign(screen, tap, sleep, log, min_floor, reason, prefer=None):
    """Open the floor panel, read the sign floors on the World 1 tab (and the
    World 2 tab once a World 2 floor was reached), tap the deepest sign floor
    >= min_floor (inside `prefer` first). Returns (result, target or None)."""
    global _parked_floor, _sign_looked
    _sign_looked = time.time()
    floors, tab = _read_sign_panel(screen, tap, sleep)
    if floors is None:
        return "floor panel did not open", None
    cap = star_max_floor()
    usable = [f for f in floors if f >= min_floor and (cap is None or f <= cap)]
    if not usable:
        tap(*PANEL_CLOSE)
        sleep(0.5)
        return (f"no star floor >= {min_floor}" + (f" and <= STAR_MAX_FLOOR {cap}" if cap else "")
                + f" reached yet (signs on {floors})"), None
    target = pick_sign(usable, prefer)
    if target == _parked_floor and getattr(state, "star_floor_active", False) and not _off_park():
        tap(*PANEL_CLOSE)
        sleep(0.5)
        return f"still the deepest star floor ({target})", target
    world = 2 if target > WORLD1_LAST else 1
    if world != tab:
        tap(*(WORLD2_TAB if world == 2 else WORLD1_TAB))
        sleep(0.8)
    tap(*floor_button(target - WORLD1_LAST * (world - 1)))
    sleep(1.5)
    _parked_floor = target
    _note_move(target)
    log(f"[FLOORS] {reason} -> moved to star floor {target} (signs on {floors}){sign_note()}")
    return f"moved to floor {target}", target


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
    log(f"[FLOORS] {why} -> leaving the star floor (floor Auto guard woken)")
    try:
        from features import floor_auto
        floor_auto.wake()
    except Exception:
        pass
    return True


def star_buff_end_detect(img, gray=None, _now=None):
    """Watcher (owner 2026-12-10: the buff end was noticed 1-2 min late by the
    30 s floor manager): while parked for the buff, a frame without the buff
    icon counts as a miss (shared with the floor manager's count, so the
    triggered run leaves at once). It runs on every star stream frame
    (Watcher.fast): BUFF_FAST_MISSES misses spanning BUFF_FAST_MIN_S is a hit.
    BUFF_ZONE_MODE off keeps the old pace: one look per BUFF_WATCH_EVERY_S,
    BUFF_WATCH_MISSES in a row."""
    global _buff_misses, _buff_miss_since, _buff_eval_ts
    now = time.time() if _now is None else _now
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


def _star_buff_park(gray, on_sign, screen, tap, sleep, log, min_sign_floor, prefer):
    """Prestige runs (owner 2026-12-08): while the star generation buff runs,
    park on the deepest star floor reached (>= min_sign_floor, `prefer` zone
    first), ahead of the climb, the climb-floor hold and Deep Delve jumps.
    Two checks without the buff end it. Returns a result, or None to let the
    climb / hold rules run."""
    global _buff_misses, _buff_parked, _parked_final, _sign_checked_floor, _tele_misses
    if star_buff(gray):
        _buff_misses = 0
    else:
        _buff_misses += 1
        if not _buff_parked:
            return None
        if _buff_misses < 2:   # a notice banner can hide the buff column
            return "star buff not seen once; staying on the star floor"
        release_buff_park(log)
        _parked_final = False
        return None
    active = getattr(state, "star_floor_active", False)
    _tele_misses = 0 if on_sign else _tele_misses + 1
    if _buff_parked and active and (on_sign or _tele_misses < 2):
        return "star buff: on a star floor"
    if _max_floor is None or _max_floor < min_sign_floor:
        return None
    if not _buff_parked and _sign_checked_floor == _max_floor and time.time() - _sign_looked < SIGN_RECHECK_S:
        return None   # no star floor deep enough on the last look
    result, target = _move_to_deepest_sign(screen, tap, sleep, log, min_sign_floor,
                                           "star buff active (prestige run)", prefer=prefer)
    if target is None:
        _sign_checked_floor = _max_floor
        if _buff_parked:
            _buff_parked = False
            state.star_floor_active = False
        return None
    _buff_parked = True
    _parked_final = False
    _tele_misses = 0
    state.star_floor_active = True
    return result


def manage_star_floor(screen, tap, sleep, log, mode="immediate", min_sign_floor=MIN_SIGN_FLOOR, prefer=None):
    """One check; returns a short result.

    Mode "after_world1" (owner, 2026-12-03):
      - climb: while the star generation buff runs (Auto-catch until 2026-12-08), park on the deepest star floor
        reached so far if it is at least `min_sign_floor` (19), until the
        buff ends (floor Auto then resumes the climb);
      - once floor 42 is reached: follow the deepest World 1 star floor for
        the rest of the run, buff or not (the bot's own catcher taps the
        stars); re-pick when the HUD loses the telescope (the signs move
        between floors) and look for a deeper one every SIGN_RECHECK_S.
    Mode "buff_only" (owner, 2026-12-04, for progression): the climb rule
    for the whole run: park on the deepest star floor >= `min_sign_floor`
    only while the star generation buff runs; without the buff the floor is free
    for floor Auto and the contract floor jumps.
    Mode "immediate": park on the deepest sign floor while the buff runs.
    Owner 2026-12-05 (settings FLOOR_PRIORITY): "after_world1" waits for
    climb_floor() (STAR_CHASE_FROM_FLOOR, 48) instead of floor 42; mode
    "always" follows the star floors from the start, buff or not; mode
    "off" (leveling) never parks."""
    global _buff_misses, _parked_final, _sign_checked_floor, _tele_misses, _sign_prefer
    if mode == "off":
        if getattr(state, "star_floor_active", False):
            state.star_floor_active = False
            _parked_final = False
            log("[FLOORS] leveling mode -> leaving the star floor to floor Auto")
        return "leveling mode: no star floor"
    if getattr(state, "target_hold", "") and star_buff_active():
        # Owner 2026-12-12: the star buff goes first; the target re-arms after it.
        from features import targets
        targets.yield_floor(log, f"{state.target_hold}: the star buff is on -> star floors first")
    if getattr(state, "target_hold", ""):
        # A targeted upgrade owns the floor (features/targets.py).
        if getattr(state, "star_floor_active", False):
            state.star_floor_active = False
            _parked_final = False
            log("[FLOORS] targeted upgrade armed -> leaving the star floor")
        return "paused for a targeted upgrade"
    img = screen()
    if img is None:
        return "no screenshot"
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if not on_mine(gray):
        return "skip (mine HUD not visible)"
    on_sign = on_star_floor(gray)
    active = getattr(state, "star_floor_active", False)
    following = mode == "always" or (mode == "after_world1" and climb_done())
    if mode == "after_world1" and policy.current().prestige.rule != "never":
        parked = _star_buff_park(gray, on_sign, screen, tap, sleep, log, min_sign_floor, prefer)
        if parked is not None:
            return parked
        if not following:
            return "climbing (prestige run)"
    if following and mode == "after_world1" and policy.current().prestige.rule != "never":
        result, target = _hold_floor(screen, tap, sleep, log, climb_floor())
        if target is not None:
            state.star_floor_active = True
            _parked_final = True
        return result
    if following:
        _tele_misses = 0 if on_sign else _tele_misses + 1
        # A new floor preference (a gild short of another zone's veins) re-picks at once.
        due = time.time() - _sign_looked >= SIGN_RECHECK_S or prefer != _sign_prefer
        if active and _parked_final and (on_sign or _tele_misses < 2) and not due and not _off_park():
            return "following star floors: on a star floor"
        result, target = _move_to_deepest_sign(
            screen, tap, sleep, log, 1,
            "star mode, following stars" if mode == "always" else f"floor {climb_floor()} reached, following stars",
            prefer=prefer)
        _sign_prefer = prefer
        if target is not None:
            state.star_floor_active = True
            _parked_final = True
            _tele_misses = 0
        return result
    buff = star_buff(gray)
    hold_to = deep_hold_floor()
    if hold_to and policy.current().prestige.rule == "never" and not buff and not buff_parked():
        # Owner 2026-12-11: hold DEEP_HOLD_FLOOR (no delving, no climb); a star
        # buff park or the "veinmorph" star follow (mode "always") leaves it and
        # comes back here when it ends.
        _buff_misses = 0
        result, target = _hold_floor(screen, tap, sleep, log, hold_to)
        if target is not None:
            state.star_floor_active = True
            _parked_final = True
        return result
    if _parked_final:
        # The follow ended while parked (floor priority "veinmorph" flipped to
        # contracts when the Veinmorpher left excess, 2026-12-11 18:55: the
        # miner stayed on floor 59 because release_buff_park leaves a final
        # follow alone). The park becomes a plain buff park: kept while the
        # buff runs, left at once without it.
        _parked_final = False
        if active and not buff:
            release_buff_park(log, f"star following ended (star mode {mode})")
            return "star following ended"
    if not buff:
        _buff_misses += 1
        # A notice banner can hide the buff column for a moment: two misses.
        if active and _buff_misses >= 2:
            release_buff_park(log)
            return "buff ended"
        return "no star buff"
    _buff_misses = 0
    if active and on_sign:
        return "on a star floor"
    climbing = mode in ("after_world1", "buff_only")
    if on_sign and not climbing:
        state.star_floor_active = True
        log("[FLOORS] star buff running on a star floor -> staying")
        return "on a star floor"
    if climbing:
        # Passing a low star floor on the climb must not lock the miner there.
        if _max_floor is None or _max_floor < min_sign_floor:
            return f"star buff running; no floor >= {min_sign_floor} reached yet"
        if _sign_checked_floor == _max_floor and time.time() - _sign_looked < SIGN_RECHECK_S:
            return f"star buff running; no star floor >= {min_sign_floor} reached yet"
    result, target = _move_to_deepest_sign(screen, tap, sleep, log, min_sign_floor if climbing else 1,
                                           "star buff active" + (" (climb)" if climbing else ""), prefer=prefer)
    if target is None:
        if climbing:
            _sign_checked_floor = _max_floor
        return result
    state.star_floor_active = True
    return result


def log_line(msg):
    bot_log(msg, "FULL")
