# features/floors.py - floor-aware helpers: Exp Bomb auto-fire and star floors
"""Two owner requests (2026-12-03), run as workflow steps under the action
lock (features/workflows.py: `exp_autofire`, `star_floor`):

Auto-fire bomb
    `manage_autofire` observes the bomb panel, the slot and the floor, asks
    `features/arbiter.py` for the decision and puts its bomb on auto-fire.
    Which bomb is the combo row's answer (features/policy/combos.py, the
    Home card "Bombs & drones", docs/COMBO_ROWS_PLAN.md): one editable row
    per situation (star floor, target ore, target veins, everything else).
    The stock, floor-tier and excess rules that used to pick it are gone.
    Measured 2026-12-03: supply about 20-30 Exp charges/min, auto-fire burns
    about 40/min. The slot takes the selected bomb only while auto-fire is
    off (red Auto); slot icons are dimmed while off.

Star floors
    While the star generation buff (telescope "2x" in the left buff column;
    the Auto-catch buff until 2026-12-08) runs, move
    to a World 1 floor with a zodiac sign (teal icon beside the floor in the
    floor panel) and stay: the buff catches the falling sign stars. The floor
    Auto guard is suspended meanwhile (`floor_view.star_active()`, and only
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
from config import registry
from core import stuck_guard
from core.file_logger import bot_log
from core.poll import poll_frames
from core.vision import IMG_DIR, find_template
from game.bombs import BOMB_NAMES
from game.zones import MIN_SIGN_FLOOR, WORLD1_LAST, world_offset
from features import bomb_policy as bp
from features import floor_view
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
BUFF_LAST_LOOK_S = 2.0      # the last look "still showed" it: at most this long without the icon before it
BUFF_HIDDEN_MAX_S = 600.0   # a star buff the last look still showed stays on this long while a menu hides the column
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
EARLY_BOMBS = bp.EARLY                  # Plenty and the Transmuter
DESTRUCT_BOMBS = bp.DESTRUCT            # Mega and Infinity
AF_SLOT_ROI = (60, 970, 160, 1050)
AF_SLOT_THR = 0.7   # the slot's spark animates: the Exp slot scored 0.799 (2026-12-04), others <= 0.52

_applied = None        # bomb this bot put on auto-fire (None = unknown)
_max_floor = None      # deepest floor reached in this run (floor panel)
_floor_checked = 0.0
PANEL_RECHECK_S = 120.0
_buff_misses = 0
_world1_done = False   # World 1 cleared in this run
# Floor priority modes (owner 2026-12-05, settings FLOOR_PRIORITY): the
# step's internal mode for each setting value.
_climb_logged = False  # climb_floor() reached was logged this run
FLOOR_PRIORITY_MODES = {"progression": "after_world1", "stars": "always", "contracts": "buff_only",
                        "leveling": "off", "veinmorph": None, "pets": "after_world1",
                        "happybot": "after_world1", "delve_stars": None, "platinize": "always"}
def floor_priority():
    """settings.FLOOR_PRIORITY as the strategy's floor mode (progression |
    stars | contracts | leveling | veinmorph | pets | happybot | delve_stars);
    active_priority() resolves veinmorph, pets, happybot and delve_stars."""
    from features.policy import strategy
    return strategy.current().floor_mode




def active_priority(log=None):
    """The floor priority in force: the strategy's floor mode, with the modes
    that only differ elsewhere folded in. `pets` and `happybot` are
    `progression` (they differ in the prestige and the buys). `veinmorph` and
    `delve_stars` are `stars`: they used to follow stars only while the
    Veinmorpher was in excess and delve otherwise, and that excess rule went
    with the old bomb rules (docs/COMBO_ROWS_PLAN.md section 7), so they
    follow stars. Deep Delve is its own activity switch now."""
    mode = policy.current().floor_mode
    if mode in ("pets", "happybot"):
        return "progression"
    if mode in ("veinmorph", "delve_stars"):
        return "stars"
    return mode


def target_yield():
    """Why a targeted upgrade gives up its farm floor now, or "": the star
    buff runs (owner 2026-12-12, "apply fix as standard": star tracking goes
    before target farming while the buff is on, every floor mode).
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
    known, all above veins_unlocked_to, or every one at its level cap (unless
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
    return floor_view.star_active() and floor_view.parked_floor() is not None \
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
    is armed (also before it reaches its farm floor) or the star buff waits to
    park. A running hold is not cut (contracts_delve checks this before it
    jumps)."""
    from features import targets
    from features.policy.activities import STAR_ACTIVITIES
    # An activity that is switched off never takes the floor, so nothing waits
    # for it (the same rule as activities._higher_claim_waiting).
    active = policy.current().activities
    if "target_farm" in active and (getattr(state, "target_hold", "") or targets._armed):
        return f"target {getattr(state, 'target_hold', '') or 'armed'} waits for its floor"
    if STAR_ACTIVITIES & active and star_buff_active():
        return "the star buff waits for a star floor"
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
# (None: the check made no decision, e.g. a table error).
# arbiter.shadow_check journals it with the trace of that check.
_decision_check = 0            # manage_autofire calls so far
_decision_published = -1       # the check whose decision `last_decision` holds
last_decision = None           # (Decision, beliefs) or None
_mine_unseen = False           # the running check ended because a menu hid the mine
last_decision_ts = 0.0         # when that decision was made (a consumer on
                               # its own thread waits on a stale one: features
                               # /transmute_hold.py's HAND_MAX_AGE_S)
ARBITER_FALLBACK_LOG_S = 600.0
_arbiter_fallback_logged = 0.0
_hold_seen = (None, 0.0)        # (the last published decision's hold hand or None, when)
HOLD_RUNNING_MAX_AGE_S = 90.0   # = transmute_hold.HAND_MAX_AGE_S: older counts as not running


def hold_running(now=None):
    """The Transmuter pulse already runs (owner 2026-12-13, stocks.start):
    the last published decision carried its hand, at most
    HOLD_RUNNING_MAX_AGE_S ago. A check that publishes no decision does not
    touch it (review P3, PR #27): one skipped check must not end a pulse that
    spends its stock below stocks.start. Read before this check decides."""
    hand, ts = _hold_seen
    now = time.time() if now is None else now
    return bool(hand) and now - ts <= HOLD_RUNNING_MAX_AGE_S


DELVE_WORKFLOW = "contracts_delve"


def excess():
    """(stocks.excess, stocks.band): the owner's "we have excess" count and
    the hysteresis below it."""
    return int(registry.read(s, "stocks.excess")), int(registry.read(s, "stocks.band"))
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
    global _applied, _max_floor, _floor_checked, _world1_done, _buff_misses
    global _sign_looked, _climb_logged
    global _sign_floors, _sign_floors_ts, _sign_names, _sign_missing
    global last_decision, last_decision_ts, _last_decide_line, _hold_seen
    _applied = None
    _hold_seen = (None, 0.0)
    last_decision = None
    last_decision_ts = 0.0
    _last_decide_line = ""
    last_trace.clear()
    _max_floor = None
    _floor_checked = 0.0
    _world1_done = False
    _climb_logged = False
    _buff_misses = 0
    _sign_looked = 0.0
    _sign_floors = ()
    _sign_floors_ts = 0.0
    _sign_names = {}
    _sign_missing = False
    # The phase 4a claim memory belongs to the run: a contract hold from the
    # old run must not claim a floor in the new one.
    state.policy_claims = {}
    # The old run's park is over. Without this the floor Auto guard stayed
    # suspended on floor 1 after a prestige until the buff ran out (8 minutes
    # lost, 2026-12-03 11:42).
    floor_view.reset()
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
        return climb_done() or floor_view.parked_final()
    return _world1_done or floor_view.parked_final()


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
        parked = floor_view.parked_floor()
        if not floor_view.star_active() or parked is None:
            return None
        from features import detect_floor
        here = detect_floor.known_floor()
        if here is None or int(here) != parked:
            return None
        was = _hud_sign["rotated"]
        if note_hud_sign(frame.img, parked, float(frame.ts)) and not was:
            bot_log(f"[FLOORS] the sign on floor {parked} changed (rotation seen on the HUD) "
                    "-> floor_manager hit", "TXT")
            return f"sign rotation on floor {parked}"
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


CHERRY_STACK_ROI = (170, 1104, 268, 1132)      # over the Cherry's icon, right-aligned


def cherry_stack(img):
    """How many free charges are pending: the green number over the Cherry's
    icon, None when there is none or it is unreadable. Only its green pixels
    are read; the icon's sparks behind it are white and yellow."""
    from core.digit_reader import read_text
    x1, y1, x2, y2 = CHERRY_STACK_ROI
    area = img[y1:y2, x1:x2].copy()
    b, g, r = (area[..., i].astype(int) for i in range(3))
    area[~((g >= 110) & (g > r + 60) & (g > b + 60))] = 0
    # drawn a little thinner than the counts: a "4" scores 0.79
    text = read_text(area, (0, 0, x2 - x1, y2 - y1), "cnt", min_score=0.75)
    return int(text) if text and text.isdigit() else None


def vein_count(img, gray=None):
    """Veinmorpher charges on an open bomb panel, None when its icon is not
    at its slot or the count is unreadable."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if gray is None else gray
    if not _found(gray, VEIN_ICON, VEIN_ICON_ROI, VEIN_ICON_THR)["found"]:
        return None
    return _bomb_count(img, "veinmorph")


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
    if floor_view.star_active() and floor_view.parked_floor():
        return floor_view.parked_floor()
    return _max_floor


def delve_on():
    """Owner 2026-12-04: the Contracts: Deep Delve workflow is switched on
    (deep delves while overflowing with resource bombs) and the larger of
    Plenty / Transmuter is at stocks.excess; it stays live down to
    stocks.excess - stocks.band."""
    global _delve_live
    _delve_live = bp.delve_next("delve" in policy.current().activities, _delve_live, _last_early, *excess())
    return _delve_live


# The Golden Rainbow hunting workflow is gone (docs/COMBO_ROWS_PLAN.md PR 1):
# the pause mode is kept off and such a floor is cleared like any other.
AF_BUTTON = (120, 1073)     # auto-fire Auto / Stop (same spot)

# Names for the stuck guard (core/stuck_guard.py): these helpers tap fixed
# points positionally through a caller's tap(x, y).
stuck_guard.register_points({PANEL_BUTTON: "floors:panel_button", PANEL_CLOSE: "floors:panel_close",
                             WORLD1_TAB: "floors:world1_tab", WORLD2_TAB: "floors:world2_tab",
                             AF_BUTTON: "floors:autofire_button",
                             **{xy: f"floors:select_{name}" for name, xy in AF_BOMBS.items()}})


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


def _manage_drone_mode(screen, tap, sleep, img, log, want=_UNSET, why=None):
    """Keep the pause mode off (owner 2026-12-04: never leave a pause mode on
    unless the bot handles it; the hunting workflow that did went with PR 1 of
    docs/COMBO_ROWS_PLAN.md). Phase 4c: `want` is the drone table's answer
    (features/policy/drones); without one the legacy rule stands, "off",
    recorded for the shadow."""
    from features import drone_pause
    if want is _UNSET:
        want = "off"
    last_trace.update(drone=want, drone_because=why)
    if want is None:
        return   # the floor is a guess: leave the pause mode as it is
    mode, _dist = drone_pause.classify(img)
    if mode is None or mode == want:
        return
    last_trace["drone_set_ts"] = time.time()   # record only: the shadow arbiter lets the switch settle
    ok = drone_pause.set_mode(screen, tap, sleep, want, log)
    log(f"[DRONE] drone pause mode {mode} -> {want} ({why or 'kept off'})"
        + ("" if ok else " NOT confirmed"))


def _table_fallback(floor, exact):
    """(Chain, pause mode) used only when a decision table raised.

    Kept so a malformed strategy or belief does not freeze the controls (owner
    review of the 2026-12-13 cleanup, P2): `chain.always_running` wins first;
    with a `chain.run_floor` the Chain runs at or above it and pauses below
    it on an exact floor; otherwise the Chain is left as it is. The drone
    pause mode is "off". The tables decide every normal check."""
    try:
        chain = policy.current().chain
        if bool(chain.always_running):
            return "running", "off"
        run_floor = int(chain.run_floor or 0)
    except Exception:
        return None, "off"
    if run_floor <= 0 or not exact or floor is None:
        return None, "off"
    return ("running" if floor >= run_floor else "paused"), "off"


_drones_paused = False   # the right drone toggle was last seen paused (DRONE_PAUSE_BELOW_FLOOR)


def drones_paused():
    """True when the right drone toggle was last seen paused (set by the
    auto-fire step's pause-below-floor row, cleared when the leave-mine hook
    switches it back on)."""
    return bool(_drones_paused)


def note_drones_look(look):
    """Record the right drone toggle's look after an unverified tap
    (drone_pause TOGGLES "verify": False); the next frame that shows the
    toggle (`_note_drones`) corrects it if the tap did not land."""
    global _drones_paused
    _drones_paused = look == "paused"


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


def resume_drones_for_leaving(log=None, screen=None, tap=None, sleep=time.sleep, why="leaving the mine"):
    """Owner 2026-12-12: "We must turn on drones when any workflow needs to
    move away from the mine screen. Otherwise it does nothing but waste
    transmute while away." Runs before a tap that leaves the mine
    (core.tapper leave hook) while the drones were paused by the
    pause-below-floor row: on a fresh mine frame, opens the bomb panel if
    needed, switches the right toggle to running (verified), and closes the
    panel again if it opened it. Never while the owner's pause is on.
    The auto-fire check's drone row takes over again on the mine. Returns
    True when it switched the toggle and verified it (False also when there
    was nothing to do)."""
    global _drones_paused
    if not _drones_paused:
        return False
    if getattr(state, "automation_paused", False):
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
        leave_want, leave_why = drone_policy.right_toggle(policy_facts.live(
            floor=None, exact=False, away=True, strategy=policy.current(),
            paused=bool(getattr(state, "automation_paused", False))))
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
    look = drone_pause.right_state(img)
    ok = look == "running" or (look == "paused" and drone_pause.fix_toggle(
        "right", screen, tap, sleep, img, log, want="running"))
    if ok:
        _drones_paused = False
        log(f"[FLOORS] {why} -> drones on (the pause-below-floor row resumes on the mine)")
    if opened:
        img = screen()
        if img is not None:
            button = _found(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), BOMB_OPENED, BOMB_TOGGLE_ROI, 0.85)
            if button["found"]:
                tap(button["cx"], button["cy"])
                sleep(0.5)
    return ok


def _leave_mine_hook(_x, _y):
    resumed = resume_drones_for_leaving()
    try:
        from features import leave_stats
        leave_stats.note_leave(bool(resumed))
    except Exception:
        pass


try:
    from core import tapper as _tapper
    _tapper.set_leave_mine_hook(_leave_mine_hook)
except Exception:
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


def prestige_runs():
    """The strategy prestiges (prestige.rule is not never). Phase 1 delegate;
    auto_prestige on is the only source today."""
    from features.policy import strategy
    return strategy.current().prestige.rule != "never"


def mine_holds_on():
    """settings.MINE_HOLDS is "on" (features/mine_holds.py)."""
    return str(getattr(s, "MINE_HOLDS", "off")).strip().lower() == "on"


def _table_cfg():
    """The settings the Chain, drone and mine-hold tables read (facts.live cfg)."""
    return {"mine_holds": mine_holds_on(),
            "mine_holds_min_floor": int(getattr(s, "MINE_HOLDS_MIN_FLOOR", 90) or 0)}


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


def _switch_why(want, floor):
    """The "(...)" of the "[FLOORS] auto-fire: <bomb>" switch line: the floor
    and the switched-to bomb's last-read count."""
    if want == "exp":
        return (f"floor {floor}, Exp charges {_last_exp_count}"
                + (", 3x Experience buff" if last_trace.get("exp_buff") else ""))
    if want in DESTRUCT_BOMBS + ("founders",):
        return f"floor {floor}, charges {_last_destruct}"
    if want == "veinmorph":
        return f"floor {floor}, Veinmorpher charges {_last_vein}"
    return f"floor {floor}, charges {_last_early.get(want)}"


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


def _decide_bomb(exact, guess, exp_count, force, log, now=None):
    """The bomb arbiter.decide() picks on the beliefs this check observed:
    the floor detect_floor knew (exact) or the guess, the Exp count read now,
    the slot seen on screen (last_trace), the workflow's forced bomb (`force`,
    the prestige's). Any failure or no choice: None, logged at most every
    ARBITER_FALLBACK_LOG_S, and the slot is kept."""
    global last_decision, last_decision_ts, _arbiter_fallback_logged
    now = time.time() if now is None else now
    try:
        from features import arbiter, beliefs
        from features.policy import activities as claims_policy
        snap = beliefs.snapshot(now, remember=False, slot_from_screen=True)
        b = beliefs.Belief
        floor_ts = getattr(state, "current_floor_ts", 0.0) or now
        snap["floor"] = b(int(exact) if exact else None, "detect_floor.known_floor (manage_autofire)",
                          floor_ts if exact else now, bool(exact))
        snap["floor_guess"] = (snap["floor"] if exact else
                               b(guess, "floors.current_floor() (guess)", now if guess is not None else None, False))
        if exp_count is not None:
            snap["bombs.exp"] = b(exp_count, "bomb panel (this check)", now, True)
        if force:
            snap["forced"] = b(force, "workflow step (forced bomb)", now, True)
        decision = arbiter.decide(snap, now, claim_memory=claims_policy.memory())
        if decision is None or decision.bomb is None:
            raise ValueError((decision.bomb_because if decision is not None else "") or "no bomb decision")
        if decision.bomb != "off" and decision.bomb not in AF_BOMBS:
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


def check_decision():
    """The (Decision, beliefs) the last auto-fire check made itself, or None.
    `last_decision` may be an earlier check's, kept while a menu hid the mine."""
    return last_decision if _decision_published == _decision_check else None


def manage_autofire(screen, tap, sleep, log, force=None):
    """One auto-fire check (`_manage_autofire`). The previous decision stays
    readable while the check runs and is replaced when the new one is made
    (2026-12-13: clearing it at the start left the pulse without a decision
    for the ~2 s of every check). A check that ends without a decision of its
    own (an early return, a decide failure, an exception) clears it, so no
    stale decision or timestamp outlives a check (review follow-up 1, M3).
    Exception (owner 2026-12-29): a check that only found the mine hidden by a
    menu learned nothing against the decision, so it stays with its own
    timestamp and expires by HAND_MAX_AGE_S. Clearing it kept the transmute
    pulse off until the next check, ~30 s after the menu closed. A forced
    check (prestige) still clears it."""
    global _decision_check, last_decision, last_decision_ts, _suit_pending, _mine_unseen
    _decision_check += 1
    _suit_pending = None
    _mine_unseen = False
    try:
        result = _manage_autofire(screen, tap, sleep, log, force=force)
    finally:
        if _decision_published != _decision_check and (force or not _mine_unseen):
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
    """The published floor claim delves or has floor Auto on
    (features/beliefs.claim_auto_floor): the drones run on any floor then."""
    from features import beliefs
    return beliefs.claim_auto_floor()


CONTROLS = (("Chain", "chain", "chain"), ("drone pause mode", "drone_table", "drone_mode"),
            ("fixed toggles", "toggles", "toggles"), ("right toggle", "right", "right_toggle"))


def decision_vs_live(decision, trace, mine_holds_allowed):
    """Where the decision's Chain, pause mode, toggles, right toggle and
    mine-hold field differ from what this check decided itself and actuated
    (`trace`), as journal lines. Empty when they agree, when the check's own
    tables raised, or when the decision has no table answer to compare.
    Shadow only (docs/SIMPLIFY_PLAN.md S5): nothing actuates from it."""
    if decision is None or trace.get("table_error") or "chain_table" not in trace:
        return []
    if str(getattr(decision, "chain_because", "") or "").startswith("table error"):
        return []
    out = []
    for label, key, field in CONTROLS:
        live, want = trace.get(key), getattr(decision, field, None)
        if live != want:
            out.append(f"{label} live={live} decision={want}")
    if mine_holds_allowed != decision.mine_holds:
        out.append(f"mine holds live={mine_holds_allowed} decision={decision.mine_holds}")
    return out


def _settle_suits(screen, tap, sleep, log, p):
    """The suits of this check's decision (the combo row's drones), settled
    once the bomb is done. A check that made no decision, a row that leaves
    the suits alone and a paused bot change nothing. Returns "suit swap left
    the mine" when a failed visit left the Drones menu open, else ""."""
    from features import drone_suits
    decision = last_decision[0] if (last_decision and p["decided"]) else None
    want = tuple(decision.suit) if decision is not None and decision.suit else None
    last_trace.update(suit_table=want,
                      suit_because=getattr(decision, "suit_because", None))
    if want and not getattr(state, "automation_paused", False):
        # The ONE suit decision per auto-fire check (audit B2). `blocked` is
        # the prestige's forced bomb or a prestiging run: neither opens the
        # Drones menu.
        rec = drone_suits.settle(screen, tap, sleep, log, want,
                                 blocked=("prestige" if p["force"] or prestige_runs() else ""))
        last_trace["suit_status"] = rec["status"]
        if "not back on the mine" in str(rec.get("why") or ""):
            # A failed visit left the Drones menu open (CodeRabbit F4 on PR #13).
            log("[FLOORS] suit swap left the Drones menu open")
            return "suit swap left the mine"
    return ""


def _manage_autofire(screen, tap, sleep, log, force=None):
    """One check of the auto-fire slot; returns a short result. Observes the
    panel, the slot and the floor, asks the arbiter (the combo row,
    features/policy/combos.py) and actuates its bomb. Also reads the
    deepest floor (floor panel) until World 1 is cleared and records the
    charge counts whenever the bomb panel is open.
    `force`: the workflow's forced bomb (the prestige's bomb, strategy
    buy.prestige_bomb)."""
    global _applied, _last_exp_count, _panel_read_ts, last_decision, last_decision_ts, _last_vein
    global _suit_pending, _mine_unseen
    last_trace.clear()
    # Review follow-up 1 (M3): a check without a decision of its own clears
    # the decision and its timestamp - at its end (manage_autofire), not at its
    # start, so the hold keeps the previous one while this check runs.
    img = screen()
    if img is None:
        return "no screenshot"
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if not on_mine(gray):
        closed = close_floor_select(gray, screen, tap, sleep)
        _mine_unseen = True        # only now: an error in the close clears the decision
        if closed:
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
    if getattr(s, "FLOOR_PANEL_READ", False) and not floor_view.star_active() \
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
        # contract jump: it must not start a floor step's bomb or the Chain on
        # a shallow floor. Keep what is applied until the floor is read (found
        # by the shadow arbiter, 2026-12-05).
        floor = None
    last_trace.update(floor=floor, exact=exact, panel=panel, applied_before=_applied)
    if panel:
        from features import drone_pause
        from features.policy import chain as chain_policy, drones as drone_policy, facts, mine_holds
        table_cfg = _table_cfg()
        try:
            table_facts = facts.live(floor=floor, exact=bool(exact), applied=_applied,
                                     strategy=policy.current(), cfg=table_cfg,
                                     paused=bool(getattr(state, "automation_paused", False)),
                                     target_veins=bool(getattr(state, "target_veins", "")),
                                     away=False,       # a floor check is not a leave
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
            # pause mode is forced off; the right toggle is left as it is.
            reason = f"table error: {type(exc).__name__}: {exc}"
            fallback_chain, fallback_drone = _table_fallback(floor, exact)
            chain_want, chain_why = fallback_chain, reason
            pause_want, pause_why = fallback_drone, reason
            right_want, right_why = None, reason
            fixed, fixed_why = {"cherry": "paused"}, reason
            state.mine_holds_allowed = None
            state.mine_holds_floor = None
            last_trace["table_error"] = reason
        last_trace.update(chain=chain_want,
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
        _manage_drone_mode(screen, tap, sleep, img if fresh is None else fresh, log,
                           want=pause_want, why=pause_why)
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
        if seen is not None and seen != _applied:
            if _applied is not None:
                log(f"[FLOORS] auto-fire shows {seen}, expected {_applied} -> following the screen")
            _applied = seen
        # The suits are settled by manage_autofire after the bomb decision
        # (owner 2026-12-18).
        _suit_pending = {"force": force, "decided": False}
    if exp_count is not None:
        from features import metrics
        metrics.record("bombs.exp", exp_count, log=False)
    if panel:
        for name in EARLY_BOMBS:
            n = _bomb_count(img, name)
            if n is not None:
                _last_early[name] = n
                from features import metrics
                metrics.record(f"bombs.{name}", n, log=False)     # with its own time (Resources tab)
    if exp_count is not None:
        _last_exp_count = exp_count
    if panel:
        # Shadow (SIMPLIFY_PLAN S6): would the passive record have told this
        # check the same slot and counts? Nothing is decided from it.
        try:
            from features import hud_record
            own_counts = {"exp": exp_count, **{n: _bomb_count(img, n) for n in ("plenty", "transmuter", "mega", "infinity")}}
            diffs = hud_record.shadow({"slot": last_trace.get("slot"), "counts": own_counts}, now=_panel_read_ts)
            if diffs is not None:
                last_trace["record_vs_read"] = diffs
        except Exception:
            pass
    # The arbiter decides on this check's own observations. No bomb decision
    # (no rows, a row error, an unreadable state) leaves the slot exactly as
    # it is.
    want = _decide_bomb(exact, guess, exp_count, force, log)
    if _suit_pending is not None:
        _suit_pending["decided"] = True
    if panel and last_decision is not None and _decision_published == _decision_check:
        differs = decision_vs_live(last_decision[0], last_trace,
                                   getattr(state, "mine_holds_allowed", None))
        if differs:
            last_trace["decision_vs_live"] = differs
    if want is None:
        return _settled("no bomb decision (slot kept)")
    _log_decide(last_decision[0] if last_decision else None, want, log)
    if want == _applied or want == "off":
        # "off" is only ever the slot as it was found: no row switches
        # auto-fire off, so there is nothing to tap for it.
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
            log(f"[FLOORS] auto-fire: {AF_NAMES[want]} ({_switch_why(want, floor)})")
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
    floor_confirm step)."""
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


# STAR_PREFER_ZONE choices that order the star floors by floor band: the
# deepest usable floor inside the first band that has one, then the deepest
# outside every band. Owner 2026-12-29, "roman_or_w2w1": floors 79 and deeper
# (Roman on) first, then 66 and shallower, and 67-78 last (the lower bound was
# 72 until the owner moved it on 2026-12-30).
STAR_FLOOR_TIERS = {
    "roman_or_w2w1": ((79, 10 ** 6), (1, 66)),
}


def star_floor_tiers():
    """The floor bands of the STAR_PREFER_ZONE choice, in order, or None when
    the choice is not one of STAR_FLOOR_TIERS."""
    zone = str(getattr(s, "STAR_PREFER_ZONE", "auto") or "auto").strip().lower()
    return STAR_FLOOR_TIERS.get(zone)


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


def bomb_penalty_floor(floor):
    """settings.STAR_AVOID_BOMB_PENALTY (live; owner 2026-12-30) is on and the
    floor has an ore with a bomb recharge penalty (ore_map.bomb_recharge_factor
    below 1: floors 67-68 and 79-82). An unknown floor is not one."""
    if not getattr(s, "STAR_AVOID_BOMB_PENALTY", True):
        return False
    from features import ore_map
    factor = ore_map.bomb_recharge_factor(int(floor))
    return factor is not None and factor < 1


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
    (platinize, stone_lowest) wins over the level order.

    Owner 2026-12-29: a STAR_PREFER_ZONE in STAR_FLOOR_TIERS ("roman_or_w2w1")
    orders the floors by band: the deepest inside the first band that has a
    usable floor, else the deepest. After STAR_SIGN, and an explicit `prefer`
    wins over it too.

    Owner 2026-12-30: with STAR_AVOID_BOMB_PENALTY a star on a floor whose ore
    slows the bomb recharge (bomb_penalty_floor) is not a star floor at all:
    it is dropped first, before STAR_SIGN and `maxed_ok`. None when only such
    floors are left."""
    from features import zodiac
    usable = [f for f in usable if not bomb_penalty_floor(f)]
    if not usable:
        return None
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
    elif star_floor_tiers():
        for first, last in star_floor_tiers():
            inside = [f for f in usable if first <= int(f) <= last]
            if inside:
                return inside[-1]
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
        # no zone, no waiting target's zone; the deepest star floor (<= veins_unlocked_to).
        return None, " (deepest star floor: STAR_PREFER_ZONE deepest)"
    if zone in ("most_left", "least_level"):
        # Owner 2026-12-25: rank by the star's own level, not by a zone;
        # pick_sign() does the ranking, so no range is preferred here.
        return None, f" (star level order: STAR_PREFER_ZONE {zone})"
    if zone in STAR_FLOOR_TIERS:
        # Owner 2026-12-29: floor bands in order; pick_sign() does the
        # ordering. No range here, so the Veinmorpher saves as with deepest.
        return None, f" (floor bands {bp.prefer_text(STAR_FLOOR_TIERS[zone])}, in that order: STAR_PREFER_ZONE {zone})"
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
    """Setting veins_unlocked_to (owner 2026-12-06: star floors only up to the
    last zone with unlocked veins), or None when 0 (no limit)."""
    try:
        cap = int(registry.read(s, "veins_unlocked_to") or 0)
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

    The mine HUD guard stays because `_open_panel` taps PANEL_BUTTON before
    it can validate the title: off the mine any tap could open the wrong
    screen. The paused-rainbow skip that used to precede it went with Grainbow
    hunting (PR 1 of docs/COMBO_ROWS_PLAN.md): the pause mode is kept off.
    """
    global _sign_looked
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


def star_buff_seen_recently(now=None):
    """A star buff (telescope 2x or 3x Super Star) was seen within BUFF_SEEN_S."""
    now = time.time() if now is None else now
    ts = float(getattr(state, "star_buff_seen_ts", 0.0) or 0.0)
    return bool(ts) and now - ts <= BUFF_SEEN_S


def star_buff_active(now=None):
    """A star buff is on: seen within BUFF_SEEN_S, or still there at the last
    look at the buff column while a menu has hidden it since (at most
    BUFF_HIDDEN_MAX_S). Not looking is no sign that the buff ended: on
    2026-12-29 every menu open for over 10 s dropped the star park to `climb`,
    floor Auto came back on and the miner left the star floor. A move to a
    star floor needs `star_buff_seen_recently`."""
    now = time.time() if now is None else now
    if star_buff_seen_recently(now):
        return True
    seen = float(getattr(state, "star_buff_seen_ts", 0.0) or 0.0)
    looked = float(getattr(state, "buff_frame_ts", 0.0) or 0.0)
    return bool(seen and looked) and looked - seen <= BUFF_LAST_LOOK_S and now - seen <= BUFF_HIDDEN_MAX_S


BUFF_WATCH_EVERY_S = 4.0   # legacy star_buff_end cadence (BUFF_ZONE_MODE off)
BUFF_WATCH_MISSES = 3      # legacy: misses in a row (>= 8 s) before it queues the floor manager
BUFF_FAST_MISSES = 4       # BUFF_ZONE_MODE observe/act: stream frames without the icon ...
BUFF_FAST_MIN_S = 1.5      # ... spanning at least this long (a banner hides it for a frame or two)
_buff_miss_since = 0.0
_buff_eval_ts = 0.0


def buff_parked():
    """Parked on a star floor only because of the star buff (prestige-run
    buff park, or the buff_only / immediate modes); not the final follow."""
    return floor_view.buff_parked()


def release_buff_park(log, why="star buff ended"):
    """Leave a buff park at once (owner 2026-12-11: "immediately leaving the
    floor when buff is done"): clear the park and wake the floor Auto guard,
    which switches Auto back on as soon as it gets the action lock (before:
    its next 30 s check, up to ~45 s after the buff ended). The final follow
    (`floor_view.parked_final`) is not a buff park and is left alone."""
    if not floor_view.release_buff_park():
        return False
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
