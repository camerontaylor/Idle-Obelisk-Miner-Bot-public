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

import config.app_state as state
import config.settings as s
from config import registry
from core import stuck_guard
from core.file_logger import bot_log
from core.poll import poll_frames
from game.bombs import BOMB_NAMES
from game.zones import MIN_SIGN_FLOOR, WORLD1_LAST, world_offset
from features import bomb_policy as bp
from features import floor_view
from features.policy import strategy as policy
from features import floor_slot
from features import floor_panel
from features import floor_drones
from features.floor_base import (  # noqa: F401 (moved; kept importable from here)
    _State, S, _found, _gray, HUD_UP, HUD_UP_TOP, HUD_ROI, BOMB_CLOSED, BOMB_OPENED,
    BOMB_TOGGLE_ROI, EXP_BOMB, BOMB_ROI, on_mine,
)
from features import floor_buffs

TELESCOPE = "workflows/hud/star_floor_telescope_tpl.png"  # HUD box on a zodiac floor
TELESCOPE_ROI = (0, 480, 140, 620)
AUTOCATCH = "workflows/hud/autocatch_buff_tpl.png"  # no longer used for parking (2026-12-08)
AUTOCATCH_ROI = (0, 480, 150, 1000)
PANEL_BUTTON = (840, 660)        # opens Floor Select
PANEL_TITLE = "workflows/hud/floor_select_title_tpl.png"
PANEL_TITLE_ROI = (60, 100, 400, 170)
PANEL_CLOSE = (450, 1296)

AF_STOP = "workflows/bomb_interface/autofire_stop_tpl.png"
AF_AUTO = "workflows/bomb_interface/autofire_auto_tpl.png"
AF_ROI = (60, 1040, 200, 1110)
                                                          # cut with auto-fire on (icon dimmed when off);
                                                          # veinmorph: from the live slot frame of 2026-12-06
                                                          # 23:56 (1.00; other bombs' templates <= 0.46 on it)
AF_NAMES = BOMB_NAMES
EARLY_BOMBS = bp.EARLY                  # Plenty and the Transmuter
DESTRUCT_BOMBS = bp.DESTRUCT            # Mega and Infinity

S.add(_applied=None)        # bomb this bot put on auto-fire (None = unknown)
S.add(_max_floor=None)      # deepest floor reached in this run (floor panel)
S.add(_floor_checked=0.0)
PANEL_RECHECK_S = 120.0
S.add(_world1_done=False)   # World 1 cleared in this run
S.add(_climb_logged=False)  # climb_floor() reached was logged this run


def park_follows():
    """The strategy's "Keep moving during a buff" (activities.star_park.follow):
    a buff follows the deepest star floor from floor 1. Off: a buff is a park
    on floor 19 or deeper. It replaced the star floor modes' branch (store
    version 9, docs/SIMPLIFY_PLAN.md S3b)."""
    return bool(policy.current().star_park_follow)


def climbs_first():
    """The strategy's "Climb first, then stars" (activities.star_follow.after_climb)."""
    return bool(policy.current().star_after_climb)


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
    if floor_buffs.star_buff_active() and star_floor_ready():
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
    usable = [f for f in S._sign_floors if cap is None or f <= cap]
    if not park_follows():
        usable = [f for f in usable if f >= 19]     # a buff park's floor minimum (activities.star_park)
    return pick_sign(usable, None, maxed_ok) if usable else None


def signs_outgrown():
    """Only maxed stars are known and the run is deeper than when they were
    read: a better star floor may show by now (the panel lists reached floors)."""
    return bool(S._sign_floors) and (S._max_floor or 0) > S._sign_read_max and star_target() is None


def signs_incomplete():
    """The last read lacks a star that must be on a reached floor
    (`_missing_signs`), and nothing else on it is worth going to."""
    return S._sign_missing and star_target() is None


def star_floor_ready():
    """During a star buff a star floor can take the miner: one to go to (a
    maxed one with STAR_CHASE_MAXED), or the current park (kept with an empty
    list, activities.star_park)."""
    if star_target(chase_maxed()) is not None:
        return True
    return floor_view.star_active() and floor_view.parked_floor() is not None \
        and not S._sign_floors


def star_sign_possible():
    """A sign below its cap may show on a floor reached this run. False saves
    the panel visits that could only find maxed stars: Orion, the last sign
    with levels left, shows on floors 65-75 only (zodiac.SIGHTING_FLOORS).
    With STAR_CHASE_MAXED a maxed star is worth finding during a star buff."""
    if chase_maxed() and floor_buffs.star_buff_active():
        return True
    from features import zodiac
    cap = star_max_floor()
    top = min((v for v in (S._max_floor, cap) if v is not None), default=None)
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
    if STAR_ACTIVITIES & active and floor_buffs.star_buff_active():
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
    return (S._max_floor or 0) >= climb_floor()
S.add(_last_exp_count=None)     # last Exp charge count read (kept across prestiges)
S.add(_last_early={})           # last Plenty / Transmuter charge counts read
S.add(_last_destruct={})        # last Mega / Infinity charge counts read
S.add(_last_vein=None)          # last Veinmorpher charge count read
S.add(_delve_live=False)        # Deep Delve past its resource threshold (hysteresis)
# What the last manage_autofire() decided (features/arbiter.py shadow mode
# compares it with the arbiter). Record only: nothing here reads it back.
S.add(last_trace={})
S.add(_panel_read_ts=0.0)       # when the bomb counts were last read (record only, for beliefs)
# Phase 3c: the Decision whose bomb manage_autofire actuated in its last check
# (None: the check made no decision, e.g. a table error).
# arbiter.shadow_check journals it with the trace of that check.
S.add(_decision_check=0)            # manage_autofire calls so far
S.add(_decision_published=-1)       # the check whose decision `last_decision` holds
S.add(last_decision=None)           # (Decision, beliefs) or None
S.add(_mine_unseen=False)           # the running check ended because a menu hid the mine
S.add(last_decision_ts=0.0)         # when that decision was made (a consumer on
                               # its own thread waits on a stale one: features
                               # /transmute_hold.py's HAND_MAX_AGE_S)
ARBITER_FALLBACK_LOG_S = 600.0
S.add(_arbiter_fallback_logged=0.0)
S.add(_hold_seen=(None, 0.0))        # (the last published decision's hold hand or None, when)
HOLD_RUNNING_MAX_AGE_S = 90.0   # = transmute_hold.HAND_MAX_AGE_S: older counts as not running


def hold_running(now=None):
    """The Transmuter pulse already runs (owner 2026-12-13, stocks.start):
    the last published decision carried its hand, at most
    HOLD_RUNNING_MAX_AGE_S ago. A check that publishes no decision does not
    touch it (review P3, PR #27): one skipped check must not end a pulse that
    spends its stock below stocks.start. Read before this check decides."""
    hand, ts = S._hold_seen
    now = time.time() if now is None else now
    return bool(hand) and now - ts <= HOLD_RUNNING_MAX_AGE_S


DELVE_WORKFLOW = "contracts_delve"


def excess():
    """(stocks.excess, stocks.band): the owner's "we have excess" count and
    the hysteresis below it."""
    return int(registry.read(s, "stocks.excess")), int(registry.read(s, "stocks.band"))
S.add(_sign_looked=0.0)     # last floor panel look for star floors
S.add(_sign_floors=())      # the star floors on the last panel read (shadow beliefs)
S.add(_sign_floors_ts=0.0)  # when that read happened
S.add(_sign_read_max=0)     # the deepest floor reached when the signs were read
S.add(_sign_missing=False)  # that read lacked a star that must be there (_missing_signs)
S.add(_sign_names={})       # {star floor: zodiac sign or None} from the same read (the sign tags of STAR_PRIORITY)
SIGN_RECHECK_S = 600.0
# A look whose panel did not open is retried after this, not SIGN_RECHECK_S:
# 2026-12-18 the first look after a restart failed silently and the next was
# not due for 10 min, so a star buff ran out with no star floor known.
SIGN_RETRY_S = 60.0


def reset_after_prestige():
    """A prestige puts the miner back on floor 1: re-evaluate everything."""
    S._applied = None
    S._hold_seen = (None, 0.0)
    S.last_decision = None
    S.last_decision_ts = 0.0
    S._last_decide_line = ""
    S.last_trace.clear()
    S._max_floor = None
    S._floor_checked = 0.0
    S._world1_done = False
    S._climb_logged = False
    S._buff_misses = 0
    S._sign_looked = 0.0
    S._sign_floors = ()
    S._sign_floors_ts = 0.0
    S._sign_names = {}
    S._sign_missing = False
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
    return S._world1_done or floor_view.parked_final()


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
S.add(_hud_sign={"floor": None, "ref": None, "cand": None, "misses": 0, "frame_ts": 0.0, "rotated": False})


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
    st = S._hud_sign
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
    return bool(S._hud_sign["rotated"])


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
        was = S._hud_sign["rotated"]
        if note_hud_sign(frame.img, parked, float(frame.ts)) and not was:
            bot_log(f"[FLOORS] the sign on floor {parked} changed (rotation seen on the HUD) "
                    "-> floor_manager hit", "TXT")
            return f"sign rotation on floor {parked}"
    except Exception:
        pass
    return None


def _wait_template(screen, sleep, tpl, roi, timeout_s, want=True, thr=0.85):
    """Fresh frames until `tpl` is (want) or is no longer (not want) in `roi`,
    at most `timeout_s` - the old fixed wait, so a slow game is no slower.
    READ ONLY: never taps, never fails. Returns (last frame, matched)."""
    def state(img):
        gray = _gray(img)
        return gray is not None and bool(_found(gray, tpl, roi, thr)["found"]) == bool(want)
    return poll_frames(screen, state, timeout_s, sleep=sleep)


def settled_sign_frame(screen, sleep, first=None):
    """A frame of the open floor panel tab whose sign columns are unchanged
    from the frame before, so its boxes are fully drawn.

    Falls back to the last frame seen (or `first`) when nothing settles within
    SIGN_SETTLE_S, so a panel that never stands still is read exactly as it
    was before this wait existed. READ ONLY: never taps."""
    last = [first]

    def same(img):
        before, last[0] = last[0], img
        return floor_panel.sign_columns_same(before, img)
    img, settled = poll_frames(screen, same, floor_panel.SIGN_SETTLE_S, step_s=floor_panel.SIGN_SETTLE_STEP_S, sleep=sleep)
    if settled:
        return img
    bot_log(f"[FLOORS] the panel's sign columns were still being drawn after "
            f"{floor_panel.SIGN_SETTLE_S:.1f}s; reading them anyway", "TXT")
    return last[0] if last[0] is not None else first


def _read_max_floor(screen, tap, sleep, log=lambda m: None):
    S._floor_checked = time.time()
    img = _open_panel(screen, tap, sleep)
    if img is None:
        return None
    _note_panel(img)
    value = floor_panel.panel_max_floor(img)
    # The panel opens on the current floor's world; a full tab with the next
    # world's tab open means the run went deeper (2026-12-20: on floor 55 the
    # World 2 tab read 72 while 74 was reached).
    world = floor_panel.panel_world(img)
    while value is not None and world is not None and world < len(floor_panel.WORLD_TABS) \
            and value >= world_offset(world + 1) and floor_panel.tab_open(img, world + 1):
        tap(*floor_panel.WORLD_TABS[world])
        nxt, _ = poll_frames(screen, lambda im, w=world + 1: floor_panel.panel_world(im) == w and floor_panel.world_has_floors(im),
                             0.8, sleep=sleep)
        deeper = floor_panel.panel_max_floor(nxt) if nxt is not None else None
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
        S._max_floor = max(S._max_floor or 0, value)
        if S._max_floor >= WORLD1_LAST and not S._world1_done:
            _mark_world1_done(log)
        if climb_done() and not S._climb_logged:
            _note_climb_done(log)
    return value


def sync_max_floor(log=lambda m: None):
    """Passive deepest floor (FLOOR_PANEL_READ off): the deepest exact floor
    of this run (floor banners, Floor Select reads by other steps, floor taps;
    features/econ.py keeps it with the run, so it survives a restart)."""
    try:
        from features import econ
        deepest = int(econ.deepest_floor() or 0)
    except Exception:
        return S._max_floor
    if deepest > (S._max_floor or 0):
        S._max_floor = deepest
        if S._max_floor >= WORLD1_LAST and not S._world1_done:
            _mark_world1_done(log)
        if climb_done() and not S._climb_logged:
            _note_climb_done(log)
    return S._max_floor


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
    return S._max_floor


def delve_on():
    """Owner 2026-12-04: the Contracts: Deep Delve workflow is switched on
    (deep delves while overflowing with resource bombs) and the larger of
    Plenty / Transmuter is at stocks.excess; it stays live down to
    stocks.excess - stocks.band."""
    S._delve_live = bp.delve_next("delve" in policy.current().activities, S._delve_live, S._last_early, *excess())
    return S._delve_live


# The Golden Rainbow hunting workflow is gone (docs/COMBO_ROWS_PLAN.md PR 1):
# the pause mode is kept off and such a floor is cleared like any other.
AF_BUTTON = (120, 1073)     # auto-fire Auto / Stop (same spot)

# Names for the stuck guard (core/stuck_guard.py): these helpers tap fixed
# points positionally through a caller's tap(x, y).
stuck_guard.register_points({PANEL_BUTTON: "floors:panel_button", PANEL_CLOSE: "floors:panel_close",
                             floor_panel.WORLD1_TAB: "floors:world1_tab", floor_panel.WORLD2_TAB: "floors:world2_tab",
                             AF_BUTTON: "floors:autofire_button",
                             **{xy: f"floors:select_{name}" for name, xy in floor_slot.AF_BOMBS.items()}})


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


def deep_hold_floor():
    """The strategy's hold floor (activities.hold.floor, the old setting
    DEEP_HOLD_FLOOR; owner 2026-12-11: "we have delved to the end of W2 ...
    the resources for the 20 levels of triple contract upgrade. That means
    floor 65"): in runs without prestige the miner holds this floor instead
    of delving or climbing. 0 / None = off."""
    try:
        return int(policy.current().hold_floor or 0) or None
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


S.add(_last_decide_line="")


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
        return (f"floor {floor}, Exp charges {S._last_exp_count}"
                + (", 3x Experience buff" if S.last_trace.get("exp_buff") else ""))
    if want in DESTRUCT_BOMBS + ("founders",):
        return f"floor {floor}, charges {S._last_destruct}"
    if want == "veinmorph":
        return f"floor {floor}, Veinmorpher charges {S._last_vein}"
    return f"floor {floor}, charges {S._last_early.get(want)}"


def _log_decide(decision, bomb, log):
    """One `[DECIDE]` line per changed decision (design section 8)."""
    line = decide_line(decision, bomb)
    if line and line != S._last_decide_line:
        S._last_decide_line = line
        log("[DECIDE] " + line)


def _settled(result):
    """Record the slot this check ended with (review follow-up 2, F1). The
    arbiter compares `last_trace["autofire"]` with the decision to catch a
    switch that did not take, so the trace must carry the actuated slot, not
    the request (the request lives in `last_decision` and the `[DECIDE]`
    line). A check without a decision records nothing."""
    if S.last_decision is not None and S._decision_published == S._decision_check:
        S.last_trace["autofire"] = S._applied
    return result


def _decide_bomb(exact, guess, exp_count, force, log, now=None):
    """The bomb arbiter.decide() picks on the beliefs this check observed:
    the floor detect_floor knew (exact) or the guess, the Exp count read now,
    the slot seen on screen (last_trace), the workflow's forced bomb (`force`,
    the prestige's). Any failure or no choice: None, logged at most every
    ARBITER_FALLBACK_LOG_S, and the slot is kept."""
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
        if decision.bomb != "off" and decision.bomb not in floor_slot.AF_BOMBS:
            raise ValueError(f"bomb {decision.bomb!r} cannot be actuated here")
    except Exception as exc:
        S.last_trace["decision_error"] = f"{type(exc).__name__}: {exc}"
        if now - S._arbiter_fallback_logged >= ARBITER_FALLBACK_LOG_S:
            S._arbiter_fallback_logged = now
            log(f"[DECIDE] no bomb decision, slot kept: {type(exc).__name__}: {exc}")
        S.last_decision, S.last_decision_ts = None, 0.0       # this check has no decision
        return None
    S.last_decision = (decision, snap)                       # replaced in one assignment
    S._hold_seen = (dict(decision.hand) if decision.hand else None, now)
    S.last_decision_ts = now
    S._decision_published = S._decision_check
    if decision.hand:
        S.last_trace["hand"] = dict(decision.hand)
    if decision.bomb_because:
        S.last_trace["decision_because"] = decision.bomb_because
    if force:
        S.last_trace["forced"] = force
    return decision.bomb


def check_decision():
    """The (Decision, beliefs) the last auto-fire check made itself, or None.
    `last_decision` may be an earlier check's, kept while a menu hid the mine."""
    return S.last_decision if S._decision_published == S._decision_check else None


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
    S._decision_check += 1
    S._suit_pending = None
    S._mine_unseen = False
    try:
        result = _manage_autofire(screen, tap, sleep, log, force=force)
    finally:
        if S._decision_published != S._decision_check and (force or not S._mine_unseen):
            S.last_decision, S.last_decision_ts = None, 0.0
    pending, S._suit_pending = S._suit_pending, None
    if pending is not None:
        # Owner 2026-12-18: the suits follow the bomb this check chose, not the
        # one it found (before: one check of lag, and a swap undone 4-5 s later
        # when the decision changed the bomb).
        stop = _settle_suits(screen, tap, sleep, log, pending)
        if stop:
            return stop
    return result


S.add(_suit_pending=None)   # the check's suit inputs, settled after its bomb decision


def claim_auto_floor():
    """The published floor claim delves or has floor Auto on
    (features/beliefs.claim_auto_floor): the drones run on any floor then."""
    from features import beliefs
    return beliefs.claim_auto_floor()


CONTROLS = (("Chain", "chain", "chain"), ("drone pause mode", "drone_table", "drone_mode"),
            ("fixed toggles", "toggles", "toggles"), ("right toggle", "right", "right_toggle"))


def _decision_controls():
    """(chain, pause mode, its reason, fixed toggles, right toggle) of this
    check's own Decision, or None: the setting is off, the check made no
    Decision, or the Decision's tables failed (its answers are fallbacks)."""
    if not getattr(s, "FLOOR_CHECK_USES_DECISION", False):
        return None
    if S.last_decision is None or S._decision_published != S._decision_check:
        return None
    decision = S.last_decision[0]
    if str(getattr(decision, "chain_because", "") or "").startswith("table error"):
        return None
    return (decision.chain, decision.drone_mode, decision.drone_because,
            dict(decision.toggles or {}), decision.right_toggle)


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
    decision = S.last_decision[0] if (S.last_decision and p["decided"]) else None
    want = tuple(decision.suit) if decision is not None and decision.suit else None
    S.last_trace.update(suit_table=want,
                      suit_because=getattr(decision, "suit_because", None))
    if want and not getattr(state, "automation_paused", False):
        # The ONE suit decision per auto-fire check (audit B2). `blocked` is
        # the prestige's forced bomb or a prestiging run: neither opens the
        # Drones menu.
        rec = drone_suits.settle(screen, tap, sleep, log, want,
                                 blocked=("prestige" if p["force"] or prestige_runs() else ""))
        S.last_trace["suit_status"] = rec["status"]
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
    S.last_trace.clear()
    # Review follow-up 1 (M3): a check without a decision of its own clears
    # the decision and its timestamp - at its end (manage_autofire), not at its
    # start, so the hold keeps the previous one while this check runs.
    img = screen()
    if img is None:
        return "no screenshot"
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if not on_mine(gray):
        closed = close_floor_select(gray, screen, tap, sleep)
        S._mine_unseen = True        # only now: an error in the close clears the decision
        if closed:
            log("[FLOORS] Floor Select was left open -> closed")
            return "closed Floor Select left open"
        return "skip (mine HUD not visible)"
    floor_buffs.note_buffs(gray)   # this check's own frame feeds the 3x Experience buff state (and the arbiter's belief)
    # The deepest floor gates star parking (floor 19), marks "World 1 cleared"
    # (a floor above 42) and the progression climb (STAR_CHASE_FROM_FLOOR).
    # Owner 2026-12-09 21:50: no Floor Select opening for it (FLOOR_PANEL_READ
    # off): it follows the exact floors seen passively instead.
    if not getattr(s, "FLOOR_PANEL_READ", False):
        sync_max_floor(log)
    recheck = PANEL_RECHECK_S if (S._max_floor or 0) < 36 else 60.0  # catch floor 42 before World 2
    climbing = climbs_first() and not climb_done()
    if getattr(s, "FLOOR_PANEL_READ", False) and not floor_view.star_active() \
            and (not S._world1_done or climbing) and time.time() - S._floor_checked >= recheck:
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
    exp_count = floor_slot._bomb_count(img, "exp") if panel else None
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
    S.last_trace.update(floor=floor, exact=exact, panel=panel, applied_before=S._applied)
    if panel:
        from features import drone_pause
        from features.policy import chain as chain_policy, drones as drone_policy, facts, mine_holds
        table_cfg = _table_cfg()
        try:
            table_facts = facts.live(floor=floor, exact=bool(exact), applied=S._applied,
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
            S.last_trace["table_error"] = reason
        S.last_trace.update(chain=chain_want,
                          chain_table=chain_want, chain_because=chain_why,
                          drone_table=pause_want, drone_because=pause_why,
                          toggles=fixed, toggles_because=fixed_why,
                          right=right_want, right_because=right_why)
        # The reads below are all of this check's first frame; the toggles and
        # the pause mode are actuated after the decision (S5b), in the same
        # order of taps as before: toggles, pause mode, then the bomb.
        for name in DESTRUCT_BOMBS:
            n = floor_slot._bomb_count(img, name)
            if n is not None:
                S._last_destruct[name] = n
        n = floor_slot.vein_count(img, gray)
        if n is not None:
            S._last_vein = n
            # 2026-12-07: kept per check (like bombs.exp) so Veinmorpher
            # spending and time at the cap can be audited from metrics.csv.
            from features import metrics
            metrics.record("bombs.veinmorph", n, log=False)
        S._panel_read_ts = time.time()
        on_now = _found(gray, AF_STOP, AF_ROI, 0.85)["found"]
        seen = floor_slot.slot_bomb(gray) if on_now else "off"
        S.last_trace.update(slot=seen, slot_ts=S._panel_read_ts)
        # Trust the screen, not the memory, before deciding (as the arbiter
        # does): auto-fire switched by hand (2026-12-04 19:06: _applied
        # claimed Mega) or a restart (memory empty) must not drive the
        # hysteresis, nor be re-applied on a guessed floor (2026-12-05: Exp
        # re-applied over an observed Founders). None: slot icon unsure.
        if seen is not None and seen != S._applied:
            if S._applied is not None:
                log(f"[FLOORS] auto-fire shows {seen}, expected {S._applied} -> following the screen")
            S._applied = seen
        # The suits are settled by manage_autofire after the bomb decision
        # (owner 2026-12-18).
        S._suit_pending = {"force": force, "decided": False}
    if exp_count is not None:
        from features import metrics
        metrics.record("bombs.exp", exp_count, log=False)
    if panel:
        for name in EARLY_BOMBS:
            n = floor_slot._bomb_count(img, name)
            if n is not None:
                S._last_early[name] = n
                from features import metrics
                metrics.record(f"bombs.{name}", n, log=False)     # with its own time (Resources tab)
    if exp_count is not None:
        S._last_exp_count = exp_count
    if panel:
        # Shadow (SIMPLIFY_PLAN S6): would the passive record have told this
        # check the same slot and counts? Nothing is decided from it.
        try:
            from features import hud_record
            own_counts = {"exp": exp_count, **{n: floor_slot._bomb_count(img, n) for n in ("plenty", "transmuter", "mega", "infinity")}}
            diffs = hud_record.shadow({"slot": S.last_trace.get("slot"), "counts": own_counts}, now=S._panel_read_ts)
            if diffs is not None:
                S.last_trace["record_vs_read"] = diffs
        except Exception:
            pass
    # The arbiter decides on this check's own observations. No bomb decision
    # (no rows, a row error, an unreadable state) leaves the slot exactly as
    # it is.
    want = _decide_bomb(exact, guess, exp_count, force, log)
    if S._suit_pending is not None:
        S._suit_pending["decided"] = True
    if panel and S.last_decision is not None and S._decision_published == S._decision_check:
        differs = decision_vs_live(S.last_decision[0], S.last_trace,
                                   getattr(state, "mine_holds_allowed", None))
        if differs:
            S.last_trace["decision_vs_live"] = differs
    if panel:
        # S5b of docs/SIMPLIFY_PLAN.md: with FLOOR_CHECK_USES_DECISION the
        # Chain, the fixed toggles, the right toggle, the pause mode and the
        # mine-hold permission are the Decision's, made once above. The
        # check's own table answers (still computed, still compared and
        # journaled as decision_vs_live) are used with the setting off, when
        # this check has no Decision, or when the Decision's tables failed.
        used = _decision_controls()
        if used is not None:
            chain_want, pause_want, pause_why, fixed, right_want = used
            state.mine_holds_allowed = S.last_decision[0].mine_holds
        S.last_trace["controls_from"] = "decision" if used is not None else "tables"
        toggle_want = {"chain": chain_want, **fixed, "right": right_want}
        if getattr(state, "automation_paused", False):
            toggle_want["cherry"] = None      # guard 6: no toggle is tapped while paused
        drone_pause.fix_toggles(screen, tap, sleep, img, log, want=toggle_want)
        fresh = screen()
        floor_drones._note_drones(fresh)
        floor_drones._manage_drone_mode(screen, tap, sleep, img if fresh is None else fresh, log,
                           want=pause_want, why=pause_why)
    if want is None:
        return _settled("no bomb decision (slot kept)")
    _log_decide(S.last_decision[0] if S.last_decision else None, want, log)
    if want == S._applied or want == "off":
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
        if stop["found"] and floor_slot.slot_bomb(gray) == want:
            S._applied = want
            return _settled(f"{want} already on auto-fire")
        if stop["found"]:  # turn it off first: the slot only follows the selection while off
            tap(stop["cx"], stop["cy"])
            _wait_template(screen, sleep, AF_AUTO, AF_ROI, 0.7)
        tap(*floor_slot.AF_BOMBS[want])
        img, _ = _wait_template(screen, sleep, AF_AUTO, AF_ROI, 0.6)
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        auto = _found(gray, AF_AUTO, AF_ROI, 0.85)
        if not auto["found"]:
            return _settled("Auto button not found")
        tap(auto["cx"], auto["cy"])
        # `img` is the frame the Auto button was tapped on: kept as the
        # fallback so a run of failed captures cannot make the veinmorph slot
        # debug write skip (review P3-d on PR #72).
        seen = {"img": img, "ok": False, "hidden": False}

        def _confirmed(frame):
            # The slot icon brightens a moment after the tap (up to 2.4 s in all
            # before the change; polled).
            if frame is None:
                return False
            seen["img"] = frame
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            shown = floor_slot.slot_bomb(gray)
            on = _found(gray, AF_STOP, AF_ROI, 0.85)["found"]
            seen["ok"] = on and (shown == want or (want == "veinmorph" and shown is None))
            seen["hidden"] = on and shown is None and floor_slot.slot_hidden(frame)
            return seen["ok"]

        poll_frames(screen, _confirmed, 2.4, step_s=0.15, sleep=sleep)
        img, ok = seen["img"], seen["ok"]
        if want == "veinmorph" and img is not None:
            try:   # live slot frames to cut the real slot template from
                cv2.imwrite(str(s.TEMP_DIR / "veinmorph_autofire_slot.png"), img)
            except Exception:
                pass
        if ok:
            S._applied = want
            log(f"[FLOORS] auto-fire: {AF_NAMES[want]} ({_switch_why(want, floor)})")
            return _settled(f"switched to {want}")
        if seen["hidden"]:
            # Auto-fire is on and the icon is under a game message: the bomb
            # was selected and Auto tapped, only the proof is hidden. Taking
            # it as switched stops the next checks from switching auto-fire
            # off and on again while the message is up (2026-12-31: three
            # "not confirmed" in a row). The first check that sees the icon
            # follows the screen, whatever it shows.
            S._applied = want
            log(f"[FLOORS] auto-fire: {AF_NAMES[want]} ({_switch_why(want, floor)}); "
                f"the slot icon is hidden by a game message, read again at the next check")
            return _settled(f"switched to {want} (slot hidden)")
        if img is not None:   # 2026-12-11: Veinmorpher -> Exp switches went unconfirmed for 2.5 min
            try:
                g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                scores = {n: round(_found(g, tpl, floor_slot.AF_SLOT_ROI, 0.0)["score"], 2) for n, tpl in floor_slot.AF_SLOT.items()}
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
    S._climb_logged = True
    log(f"[FLOORS] floor {climb_floor()} reached (STAR_CHASE_FROM_FLOOR): progression mode follows stars from here")


def _mark_world1_done(log):
    """World 1 done: floor 42 reached (owner 2026-12-03: clearing it is
    optional). Logged once per run with the minutes since the prestige
    (metric world1_reached_min)."""
    S._world1_done = True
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


def sign_note():
    """ ' (59 sagittarius, 22 ?)' for the log: the signs of the last read."""
    if not S._sign_names:
        return ""
    from features import zodiac
    maxed = zodiac.maxed_signs()
    return " (" + ", ".join(f"{f} {n or '?'}" + (" maxed" if n in maxed else "")
                            for f, n in sorted(S._sign_names.items())) + ")"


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
    if floor not in S._sign_names:
        return False
    name = S._sign_names[floor]
    if name is not None:
        return name in maxed
    from features import zodiac
    unnamed = set(zodiac.SIGNS) - {n for n in S._sign_names.values() if n}
    unnamed = {n for n in unnamed if floor in zodiac.SIGHTING_FLOORS.get(n, (floor,))}
    return bool(unnamed) and unnamed <= set(maxed)


def bomb_penalty_floor(floor):
    """settings.STAR_AVOID_BOMB_PENALTY (live; owner 2026-12-30) is on and the
    floor has an ore with a bomb recharge penalty (ore_map.bomb_recharge_factor
    below 1: floors 67-68 and 79-82). An unknown floor is not one."""
    if not getattr(s, "STAR_AVOID_BOMB_PENALTY", True):
        return False
    from features import ore_map
    factor = ore_map.bomb_recharge_factor(int(floor))
    return factor is not None and factor < 1


def pick_sign(usable, priority=None, maxed_ok=False):
    """The star floor to go to, by the tag list `priority` (None: the live
    one, star_priority()); docs/STAR_PRIORITY.md has the rule.

    Two filters come before the list. With STAR_AVOID_BOMB_PENALTY (owner
    2026-12-30) a star on a floor whose ore slows the bomb recharge
    (bomb_penalty_floor) is not a star floor at all: None when only such
    floors are left. A star at its level cap (zodiac.maxed_signs, owner
    2026-12-18) is none either, also when the list names its sign: None when
    only maxed star floors are left, unless `maxed_ok` (STAR_CHASE_MAXED,
    owner 2026-12-27, for super stars), and then the list picks among them.

    Then features/star_priority.py `choose` walks the tags: a filter (zone,
    world, sign, target_veins) keeps its floors when it has any, an order
    (cheapest, most_left, least_level, shallowest) keeps the best, and the
    deepest floor still in is the answer."""
    from features import star_priority as sp, zodiac
    usable = [int(f) for f in usable if not bomb_penalty_floor(f)]
    if not usable:
        return None
    maxed = zodiac.maxed_signs()
    if maxed:
        left = [f for f in usable if not _floor_maxed(f, maxed)]
        if not left and not maxed_ok:
            return None
        usable = left or usable
    tags = star_priority() if priority is None else tuple(priority)
    target = None
    if sp.TARGET_VEINS in tags:
        try:
            from features import targets
            target = targets.vein_prefer()
        except Exception:
            target = None
    bonus = zodiac.cap_bonus()
    caps = {name: base + bonus for name, base in zodiac.BASE_CAPS.items()}
    return sp.choose(usable, tags, signs=S._sign_names, levels=zodiac.levels(), caps=caps, target=target)


# With the strategy's "Lowest Stone floor" (the Platinize preset) star chasing
# always asks for the LOWEST Stone floor (owner 2026-12-12: "more time on 2 and
# less on 5"), whatever the setting says.
PLATINIZE_PRIORITY = ("stone", "shallowest")


def star_priority():
    """The tag list star chasing picks its floor by: the setting
    STAR_PRIORITY (live; owner 2026-12-30, replaces STAR_PREFER_ZONE and
    STAR_SIGN), or PLATINIZE_PRIORITY with the strategy's "Lowest Stone floor"."""
    if policy.current().lowest_stone:
        return PLATINIZE_PRIORITY
    from features import star_priority as sp
    return sp.clean(getattr(s, "STAR_PRIORITY", ()))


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
        tap(*floor_panel.WORLD_TABS[world - 1])
        img, ok = poll_frames(screen, lambda im: floor_panel.panel_world(im) == world, 0.8, sleep=sleep)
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
    if not floor_panel.world_has_floors(img):
        return []
    try:   # the latest panel, for checking the sign read by eye
        cv2.imwrite(str(s.TEMP_DIR / f"floor_panel_world{world}_last.png"), img)
    except Exception:
        pass
    offset = world_offset(world)
    if names is not None:
        names.update(floor_panel.sign_map(img, offset))
    return [f + offset for f in floor_panel.sign_floors(img)]


def _world3_signs_wanted():
    """World 3 is reached this run and star chasing may go there. Unlike World
    2 it is not tried while the deepest floor is unknown: a tab that does not
    open would throw the other worlds' read away. After a restart
    `_read_sign_panel` restores that floor first."""
    first, cap = world_offset(3) + 1, star_max_floor()
    return S._max_floor is not None and S._max_floor >= first and (cap is None or cap >= first)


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
            if levels.get(sign, 0) > 0 and sign not in maxed and max(at) <= S._max_floor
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
    floors = floor_panel.sign_floors(img)
    names = floor_panel.sign_map(img)
    # World 2 too, unless it is known not to be reached (a locked tab reads as
    # no floors; _max_floor is unknown in a run without any floor read).
    tab = 1
    if S._max_floor is None or S._max_floor > WORLD1_LAST:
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
    S._sign_floors = tuple(sorted({int(f) for f in floors if f is not None}))
    S._sign_floors_ts = time.time()
    S._sign_names = {int(f): names.get(int(f)) for f in S._sign_floors}
    S._sign_read_max = S._max_floor or 0
    S._sign_missing = bool(missing)
    S._hud_sign.update(floor=None, ref=None, cand=None, misses=0, rotated=False)   # a fresh read: start over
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
    img = screen()
    if img is None:
        if log:
            log("[FLOORS] star floor panel skip (no screenshot)")
        return None
    if not on_mine(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)):
        if log:
            log("[FLOORS] star floor panel skip (mine HUD not visible)")
        return None
    S._sign_looked = time.time()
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


def log_line(msg):
    bot_log(msg, "FULL")
