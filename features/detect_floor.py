# features/detect_floor.py - track the floor the miner is on
"""
Publishes the current floor to state.current_floor, the way detect_level
publishes the level. The mine HUD shows no floor number (the box beside the
floor arrows counts the rocks left to unlock the next floor), so the floor is
tracked from three kinds of evidence:

Banner (exact)
    Every floor change - floor Auto descending, a contract floor jump, a
    floor tap - shows a banner for about a second: zone name, "Floor NN"
    and the ore split. The worker checks every fresh cached frame (about
    twice a second, no capture) for the "Floor" word and reads the number
    with the "floor" digit font (core/digit_reader.py). Over the main menu,
    the Event screen and other menu pages the same banner sits in the
    top-left corner (2026-12-15, BANNER_SITES), also for about a second.

Events (exact)
    Every helper that opens Floor Select or taps a floor button reports what
    it saw or did: note_panel(img) reads the green (current) button,
    note(floor, "move") follows a floor tap, note(1, "prestige") follows a
    prestige. Nothing here opens the panel itself.

Looks (ore pair, between banners)
    A banner can fall between two frames, so every DETECT_FLOOR_INTERVAL_S a
    hue/saturation histogram of the play area (ROI) is compared with
    per-floor profiles. It tells the zone and the ore pair apart reliably
    (119 of 122 sweep frames; Space floors, whose background scrolls, are
    the weak spot) but not the odd and even floor of one pair (80/20 vs
    50/50 mix): so looks work on pairs. A look that confirms the current
    floor's pair keeps it; a new pair that contains current + 1 (floor
    Auto's step) moves there exactly; any other new pair (seen twice) gives
    an approximate floor, published as stale. Profiles: images/floors/
    profiles.npz (2026-12-03 sweep, tools/build_floor_profiles.py) plus
    samples learned after Floor Select reads and floor taps
    (temp/floor_samples/, temp/floor_profiles.json).

Rules
    - Banners and events always win and clear the stale flag.
    - When the picture matches no pair confidently twice in a row, the
      value is kept but marked stale.
    - Workflow floor_* conditions are False while the floor is unknown or
      stale.
    - The last floor is saved in temp/floor_state.json and restored as stale
      after a restart, until a banner, an event or a look confirms it.

Read-only: the worker reuses cached screenshots (or captures its own slot
for looks) and never takes the action lock or taps.
"""
import json
import os
import threading
import time

import cv2
import numpy as np

import config.app_state as state
import config.settings as s
from core.file_logger import bot_log
from core.game_state import is_game_running
from core.image_io import read_image
from core.screen_cache import get_latest_cached_screen, get_screen

_SCR_SLOT_DEFAULT = "floor_scr"
SIGNATURE = "hs30x8-v1"         # bump when signature() changes; old profiles are ignored
SAMPLE_SCALE = 0.5              # samples keep the ROI at half size
SAMPLES_PER_FLOOR = 6           # learned samples kept per floor (newest win)
MOVE_SETTLE_S = 4.0             # floor-change banner fades before a sample
PENDING_EXPIRE_S = 45.0         # give up on a sample nobody could take
MAX_FLOOR = 999
BANNER_POLL_S = 0.5             # banner check cadence (cached frames only)
BANNER_TPL = "floors/banner_floor_word_tpl.png"   # the word "Floor" on the banner
BANNER_ROI = (300, 330, 520, 420)  # where the word sits (x 386 or 394, y 368)
BANNER_ANCHOR = (386, 368)      # the word of a two-digit banner on the mine; BANNER_BOX etc. are drawn from it
# Over the main menu, the Event screen and other menu pages the banner is
# drawn top-left, the same box shifted by (-275, -150) (word at x 111 or 119,
# y 218), for about a second as on the mine (captured 2026-12-15: menu floors
# 3-9 and 43, Event floors 2-8 and 17; fill and digits as on the mine).
BANNER_MENU_ROI = (25, 180, 245, 270)
BANNER_SITES = (BANNER_ROI, BANNER_MENU_ROI)   # searched in this order
BANNER_THRESHOLD = 0.8          # sweep banners >= 0.92, settled mine frames <= 0.33
BANNER_BOX = (320, 358, 580, 408)     # the opaque "Floor NN" box (two-digit position)
BANNER_SPLIT = (340, 412, 560, 452)   # the opaque ore-split row
BANNER_FILL = (41, 40, 52)      # BGR of the opaque "Floor NN" box fill
BANNER_FILL_TOL = 4.0           # opaque banners: within 1 (229 live, 44 sweep); fading: 7.8, 14.7
BANNER_JUMP = 2                 # a banner this far below the known floor needs a second frame
BANNER_UNUSUAL_DIFF = 8.0       # same floor: <= 2.5 (sweep vs live); see banner_diff()
BANNER_SPLIT_COVERED = 0.3      # near-black share of the split row: normal <= 0.22, notification strip 0.35-0.50
BANNER_KEEP = 300               # banner crops kept in temp/floor_banners/
LEARN_SOURCES = ("panel", "move", "contract")  # exact, and the miner stays for seconds (a tap switches Auto off; contract floors are held)
LAG_S = 15.0                    # a panel read this soon after the tracked value, and deeper, counts as "behind"
BANNER_DOUBT_S = 30.0           # a doubtful deep banner waits this long for a confirming one
NEW_FLOOR_FRAMES = 3            # full mine frames kept per floor without a shipped profile
AUDIT_KEEP = 100                # frames kept in temp/floor_audit/ (panel reads that disagreed)

_thread = None
_thread_started = False
_stop_evt = threading.Event()
_wake_evt = threading.Event()
_lock = threading.Lock()

_profiles = {}        # floor -> [np.ndarray signature]
_shipped = {}         # floor -> signatures from images/floors/profiles.npz
_learned = {}         # floor -> signatures learned on this install
_pending = None       # (floor, due_ts, expire_ts) sample to take
_candidate = None     # (ore pair, hits) visual change seen on consecutive scans
_misses = 0           # consecutive scans that did not match the current floor
_banner_tpl = None
_banner_refs = None        # floor -> (box, split) half-size crops from images/floors/banners.npz
_banner_seen = (None, 0.0)  # (floor, ts) of the last banner collected
_banner_doubt = None        # (floor, frame time) of a deep jump read once, waiting for a second frame
_last_banner_frame = 0.0   # capture time of the last frame checked for a banner
_last_mine_frame = None    # last mine frame a look or banner check saw (for audit saves)
_stream_frame = None       # (capture ts, img) newest frame the watch list offered
_banner_lock = threading.Lock()  # the worker and the star stream both read banners
STREAM_FRAME_MAX_AGE_S = 10.0    # a look uses an offered frame up to this old


def _log(msg, level=None):
    bot_log(msg, level or getattr(s, "DETECT_FLOOR_LOG_LEVEL", "TXT"))


# ------------------------------------------------------------------ signature

def _roi():
    return tuple(int(v) for v in getattr(s, "DETECT_FLOOR_ROI", (150, 250, 790, 1040)))


def crop(img_bgr, roi=None):
    """The play-area ROI at SAMPLE_SCALE (what samples store)."""
    x1, y1, x2, y2 = roi or _roi()
    h, w = img_bgr.shape[:2]
    x1, x2 = max(0, min(x1, w)), max(0, min(x2, w))
    y1, y2 = max(0, min(y1, h)), max(0, min(y2, h))
    if x2 - x1 < 8 or y2 - y1 < 8:
        return None
    part = img_bgr[y1:y2, x1:x2]
    return cv2.resize(part, None, fx=SAMPLE_SCALE, fy=SAMPLE_SCALE, interpolation=cv2.INTER_AREA)


def signature(crop_bgr):
    """Normalised 30x8 hue/saturation histogram of a ROI crop (sums to 1).
    Dark pixels (V < 40) carry no reliable hue and are left out."""
    hsv = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2HSV)
    mask = (hsv[..., 2] >= 40).astype(np.uint8)
    hist = cv2.calcHist([hsv], [0, 1], mask, [30, 8], [0, 180, 0, 256]).flatten()
    total = float(hist.sum())
    return (hist / total).astype(np.float32) if total > 0 else None


def distance(a, b):
    """Bhattacharyya distance between two signatures: 0 same, 1 disjoint."""
    return float(cv2.compareHist(a, b, cv2.HISTCMP_BHATTACHARYYA))


def match(sig, profiles=None):
    """[(distance, floor)] best first, one entry per floor (its closest sample)."""
    profiles = _profiles if profiles is None else profiles
    out = []
    for floor, sigs in profiles.items():
        if sigs:
            out.append((min(distance(sig, p) for p in sigs), int(floor)))
    out.sort()
    return out


# ------------------------------------------------------------------ profiles

def _shipped_path():
    # .npz: the repository ignores every JSON file on purpose (local data)
    return os.path.join(str(s.IMG_DIR), "floors", "profiles.npz")


def _learned_path():
    return os.path.join(str(s.TEMP_DIR), "floor_profiles.json")


def _samples_dir():
    return os.path.join(str(s.TEMP_DIR), "floor_samples")


def _read_profiles(path):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or data.get("signature") != SIGNATURE:
        return {}
    out = {}
    for floor, sigs in (data.get("floors") or {}).items():
        try:
            out[int(floor)] = [np.asarray(v, dtype=np.float32) for v in sigs]
        except (TypeError, ValueError):
            continue
    return out


def read_npz_profiles(path):
    """Shipped profiles: arrays "floors" (N,) and "sigs" (N, bins) plus a
    "signature" string; {} when missing or of another signature version."""
    try:
        with np.load(path, allow_pickle=False) as data:
            if str(data["signature"]) != SIGNATURE:
                return {}
            out = {}
            for floor, sig in zip(data["floors"], data["sigs"]):
                out.setdefault(int(floor), []).append(np.asarray(sig, dtype=np.float32))
            return out
    except (OSError, KeyError, ValueError):
        return {}


def write_npz_profiles(path, profiles):
    floors = [f for f, sigs in sorted(profiles.items()) for _ in sigs]
    sigs = [sig for _f, v in sorted(profiles.items()) for sig in v]
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    np.savez_compressed(path, signature=np.array(SIGNATURE), roi=np.array(_roi()),
                        floors=np.array(floors, dtype=np.int16),
                        sigs=np.array(sigs, dtype=np.float32))


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    os.replace(tmp, path)


def profiles_json(profiles):
    return {"signature": SIGNATURE, "roi": list(_roi()),
            "floors": {str(f): [[round(float(x), 6) for x in sig] for sig in sigs]
                       for f, sigs in sorted(profiles.items())}}


def _merge():
    merged = {f: list(v) for f, v in _shipped.items()}
    for f, sigs in _learned.items():
        merged.setdefault(f, []).extend(sigs)
    return {f: v for f, v in merged.items() if v}


def load_profiles():
    """Shipped profiles plus the ones learned on this install."""
    global _profiles, _shipped, _learned
    with _lock:
        _shipped = read_npz_profiles(_shipped_path())
        _learned = _read_profiles(_learned_path())
        _profiles = _merge()
    state.detect_floor_profiles = len(_profiles)
    return len(_profiles)


def learn(floor, img_bgr, source=""):
    """Store a mine frame as a sample of `floor`. Returns the signature or None."""
    part = crop(img_bgr)
    if part is None:
        return None
    sig = signature(part)
    if sig is None:
        return None
    global _profiles
    with _lock:
        mine = _learned.setdefault(int(floor), [])
        mine.append(sig)
        del mine[:-SAMPLES_PER_FLOOR]
        _profiles = _merge()
        data = profiles_json(_learned)
    try:
        _write_json(_learned_path(), data)
        d = _samples_dir()
        os.makedirs(d, exist_ok=True)
        name = f"f{int(floor):03d}_{time.strftime('%Y%m%d_%H%M%S')}_{source or 'event'}.png"
        ok, buf = cv2.imencode(".png", part)
        if ok:
            with open(os.path.join(d, name), "wb") as fh:
                fh.write(buf.tobytes())
        _prune_samples(int(floor))
    except OSError as e:
        _log(f"[FLOOR] could not save a sample: {e}")
    state.detect_floor_profiles = len(_profiles)
    return sig


def _prune_samples(floor):
    d = _samples_dir()
    mine = sorted(n for n in os.listdir(d) if n.startswith(f"f{floor:03d}_") and n.endswith(".png"))
    for name in mine[:-SAMPLES_PER_FLOOR]:
        try:
            os.remove(os.path.join(d, name))
        except OSError:
            pass


def rebuild_learned_from_samples():
    """Recompute temp/floor_profiles.json from temp/floor_samples/ (after a
    signature change). Returns the number of samples used."""
    d = _samples_dir()
    learned, used = {}, 0
    for name in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if not (name.startswith("f") and name.endswith(".png")):
            continue
        try:
            floor = int(name[1:4])
        except ValueError:
            continue
        part = read_image(os.path.join(d, name))
        sig = signature(part) if part is not None else None
        if sig is not None:
            learned.setdefault(floor, []).append(sig)
            used += 1
    _write_json(_learned_path(), profiles_json(learned))
    load_profiles()
    return used


# ------------------------------------------------------------------ state

def _state_path():
    return os.path.join(str(s.TEMP_DIR), "floor_state.json")


def _mark_stale():
    if not getattr(state, "current_floor_stale", False):
        state.current_floor_stale_since = time.time()
    state.current_floor_stale = True


def recheck_after_pause():
    """A pause can hide a floor change made by hand (live 2026-12-13 06:05:
    a move 60 -> 2 while paused; on resume the bot still believed 60 and the
    long hold fired the Transmuter on floor 2). Mark the floor stale and ask
    the next floor_confirm to read the panel at once."""
    _mark_stale()
    state.floor_recheck_now = True
    state.floor_recheck_failures = 0
    state.floor_recheck_warning = ""


def stale_for():
    """Seconds the floor has been unknown or stale (0 while it is exact)."""
    if getattr(state, "current_floor", None) is not None and not getattr(state, "current_floor_stale", False):
        return 0.0
    since = getattr(state, "current_floor_stale_since", 0.0) or 0.0
    return time.time() - since if since else float("inf")


def _publish(floor, source, stale=False, ts=None):
    prev = getattr(state, "current_floor", None)
    if stale and not getattr(state, "current_floor_stale", False):
        state.current_floor_stale_since = time.time()
    state.current_floor = int(floor) if floor is not None else None
    state.current_floor_source = source
    state.current_floor_stale = bool(stale)
    if not stale:
        state.current_floor_ts = time.time() if ts is None else ts
    if floor is not None and floor != prev:
        try:
            from features import metrics
            metrics.record("floor", int(floor), log=False)
        except Exception:
            pass
        try:
            _write_json(_state_path(), {"floor": int(floor), "ts": time.time(), "source": source})
        except OSError:
            pass


def _audit(panel, tracked, stale, tracked_source, age=None):
    """Score the tracker against a Floor Select read (exact, independent):
    agree / wrong, or approx-* when the tracked value was already marked
    stale or approximate. Logged, kept in temp/metrics.csv (key floor_check,
    value "outcome|tracked|panel|source") and counted in
    state.detect_floor_checks; a wrong exact value also saves the last mine
    frame the tracker saw to temp/floor_audit/."""
    if tracked is None:
        outcome = "unknown"
    elif tracked == panel:
        outcome = "approx-agree" if stale else "agree"
    elif stale:
        outcome = "approx-wrong"
    elif panel > tracked and age is not None and age <= LAG_S:
        # Floor Auto descends about a floor a second after a contract jump;
        # the open panel hides the banners in between (20:55: banner 53 at
        # 20:54:57, panel 61 at 20:55:04).
        outcome = "behind"
    else:
        outcome = "wrong"
    counts = dict(getattr(state, "detect_floor_checks", None) or {})
    counts[outcome] = counts.get(outcome, 0) + 1
    state.detect_floor_checks = counts
    try:
        from features import metrics
        age_txt = "" if age is None else f"{age:.0f}"
        metrics.record("floor_check", f"{outcome}|{tracked}|{panel}|{tracked_source}|{age_txt}", log=False)
    except Exception:
        pass
    level = "TXT" if outcome == "wrong" else "FULL"
    age_note = "" if age is None else f", {age:.0f}s old"
    _log(f"[FLOOR] panel check: {outcome} (tracked {tracked} from {tracked_source or '-'}{age_note}, panel {panel})", level)
    if outcome == "wrong" and _last_mine_frame is not None:
        try:
            d = os.path.join(str(s.TEMP_DIR), "floor_audit")
            os.makedirs(d, exist_ok=True)
            name = f"{time.strftime('%Y%m%d_%H%M%S')}_tracked{tracked}_{tracked_source or 'x'}_panel{panel}.png"
            ok, buf = cv2.imencode(".png", _last_mine_frame[1])
            if ok:
                with open(os.path.join(d, name), "wb") as fh:
                    fh.write(buf.tobytes())
            for old in sorted(n for n in os.listdir(d) if n.endswith(".png"))[:-AUDIT_KEEP]:
                os.remove(os.path.join(d, old))
        except OSError:
            pass


def note(floor, source="event", img=None):
    """An exact floor: a banner read, a Floor Select read, a floor tap or a
    prestige. For "panel" and "move" a mine frame is learned as a sample of
    the floor: `img` at once, otherwise the next mine frame the worker sees
    (after the floor-change banner for a move). Never raises: callers are
    game actions."""
    global _pending, _candidate, _misses
    try:
        floor = int(floor)
    except (TypeError, ValueError):
        return
    if not 1 <= floor <= MAX_FLOOR:
        return
    prev = getattr(state, "current_floor", None)
    was_stale = getattr(state, "current_floor_stale", False)
    if source == "panel":
        ts = getattr(state, "current_floor_ts", 0.0) or 0.0
        _audit(floor, prev, was_stale, getattr(state, "current_floor_source", ""),
               age=(time.time() - ts) if ts and prev is not None else None)
    _publish(floor, source)
    _candidate, _misses = None, 0
    if prev != floor or was_stale:
        _log(f"[FLOOR] floor {floor} ({source}; was {prev}{'?' if was_stale and prev is not None else ''})")
    if _pending is not None and _pending[0] != floor:
        _pending = None
    new_floor = source == "banner" and floor not in _shipped
    if (source not in LEARN_SOURCES and not new_floor) or not getattr(s, "DETECT_FLOOR_LEARN", True):
        # A banner shows while floor Auto may still be descending, and floor
        # 1 is left within seconds after a prestige: no samples from those,
        # except on floors without a shipped profile (deep floors take
        # minutes; _take_pending drops the sample if the floor changes).
        return
    try:
        if img is not None and _on_mine(img) and not banner_visible(img):
            learn(floor, img, source)
            _pending = None
            return
    except Exception as e:
        _log(f"[FLOOR] sample failed: {type(e).__name__}: {e}")
    now = time.time()
    settle = MOVE_SETTLE_S if source in ("move", "banner", "contract") else 0.0
    _pending = (floor, now + settle, now + PENDING_EXPIRE_S)
    _wake_evt.set()


def note_panel(img_bgr, source="panel"):
    """Read the current floor from an open Floor Select frame (green button
    on the shown world tab). Returns the floor or None. Never raises."""
    try:
        if img_bgr is None:
            return None
        from features import floors
        floor = floors.panel_current_floor(img_bgr)
    except Exception:
        return None
    if floor is not None:
        note(floor, source)
    return floor


def read_contract_button(img_bgr, cx, cy):
    """The floor number on the Contracts page's floor button (an up arrow
    and white digits on red, button centre (cx, cy), e.g. (163, 363) with
    digits at x 178-201, y 352-369). White ink only: the red button is bright
    in red. Same glyphs as the banner ("floor" font). None when unreadable."""
    try:
        from core import digit_reader as dr
        area = img_bgr[int(cy) - 18:int(cy) + 22, int(cx) + 9:int(cx) + 62]
        if area.size == 0:
            return None
        # Colour: white = every channel bright. Grayscale (workflow frames):
        # the red button is about 80, its pink edges up to 175, digits 199+.
        ink = area.min(axis=2) >= 170 if area.ndim == 3 else area >= 190
        glyphs = dr._glyphs(ink, 14, 24)
        if not 1 <= len(glyphs) <= 3:
            return None
        text = ""
        for glyph in glyphs:
            ch, score = dr._classify(glyph, dr._templates("floor"))
            if ch is None or score < 0.85 or not ch.isdigit():
                return None
            text += ch
        floor = int(text)
        return floor if 1 <= floor <= MAX_FLOOR else None
    except Exception:
        return None


def note_contract(img_bgr, cx, cy):
    """After a tap on the contract floor button: the miner goes to the floor
    the button shows. The Contracts page hides the floor-change banner
    (2026-12-04 20:50: 63 -> 5 noticed 44 s later by a look)."""
    floor = read_contract_button(img_bgr, cx, cy)
    if floor is not None:
        note(floor, "contract")
    return floor


def reset_after_prestige():
    note(1, "prestige")


def restore_after_restart():
    """The last floor from temp/floor_state.json, marked stale."""
    try:
        with open(_state_path(), encoding="utf-8") as fh:
            data = json.load(fh)
        floor = int(data.get("floor"))
    except (OSError, ValueError, TypeError):
        return None
    if 1 <= floor <= MAX_FLOOR:
        state.current_floor = floor
        state.current_floor_source = "restored"
        state.current_floor_stale = True
        state.current_floor_stale_since = time.time()
        state.current_floor_ts = float(data.get("ts") or 0.0)
        return floor
    return None


def known_floor():
    """The current floor when it is known and not stale, else None."""
    if getattr(state, "current_floor_stale", True):
        return None
    return getattr(state, "current_floor", None)


# ------------------------------------------------------------------ banner

def _banner_template():
    global _banner_tpl
    if _banner_tpl is None:
        _banner_tpl = read_image(os.path.join(str(s.IMG_DIR), BANNER_TPL), cv2.IMREAD_GRAYSCALE)
    return _banner_tpl


def _banner_word(img_bgr):
    """(score, x, y) of the word "Floor" on the floor-change banner: on the
    mine, else in the top-left corner over a menu (BANNER_SITES). The best
    score wins when no site reaches BANNER_THRESHOLD."""
    tpl = _banner_template()
    if tpl is None or img_bgr is None or img_bgr.ndim != 3:
        return 0.0, 0, 0
    best = (0.0, 0, 0)
    for x1, y1, x2, y2 in BANNER_SITES:
        area = cv2.cvtColor(img_bgr[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
        if area.shape[0] < tpl.shape[0] or area.shape[1] < tpl.shape[1]:
            continue
        res = cv2.matchTemplate(area, tpl, cv2.TM_CCOEFF_NORMED)
        _mn, score, _l, loc = cv2.minMaxLoc(res)
        if score > best[0]:
            best = (float(score), loc[0] + x1, loc[1] + y1)
        if score >= BANNER_THRESHOLD:
            break
    return best


def _banner_shift(x, y):
    """Offset of a banner whose word was found at (x, y) from BANNER_ANCHOR."""
    return int(x) - BANNER_ANCHOR[0], int(y) - BANNER_ANCHOR[1]


def banner_visible(img_bgr):
    return _banner_word(img_bgr)[0] >= BANNER_THRESHOLD


def banner_opaque(img_bgr, x, y=BANNER_ANCHOR[1]):
    """True when the banner is fully drawn. While it fades out the mine shows
    through the box and its digits: "Floor 39" read as 89 (2026-12-04
    04:06:22). Checked on the box fill above and below the text."""
    dx, dy = _banner_shift(x, y)
    rows = [img_bgr[y1 + dy:y2 + dy, 340 + dx:556 + dx].reshape(-1, 3) for y1, y2 in ((363, 368), (397, 401))]
    if any(r.size == 0 for r in rows):
        return False
    fill = np.concatenate(rows).astype(float).mean(axis=0)
    return float(np.abs(fill - np.array(BANNER_FILL, dtype=float)).max()) <= BANNER_FILL_TOL


def read_banner(img_bgr):
    """The floor number on a floor-change banner, or None (no banner, a
    banner that is fading, or a digit that matches no template)."""
    score, x, y = _banner_word(img_bgr)
    if score < BANNER_THRESHOLD or not banner_opaque(img_bgr, x, y):
        return None
    from core.digit_reader import read_text
    text = read_text(img_bgr, (x + 70, y - 3, x + 150, y + 34), "floor")
    if not text or not text.isdigit():
        return None
    floor = int(text)
    return floor if 1 <= floor <= MAX_FLOOR else None


def _accept_slots():
    return list(getattr(s, "DETECT_FLOOR_ACCEPT_SLOTS",
                        ["game_scr", "freebie_scr", "lootbug_scr", "wf_scr", "star_scr", _SCR_SLOT_DEFAULT]))


def _newest_mtime(slots):
    """Capture time of the newest frame in `slots`, including a gRPC frame
    whose slot file is still being written (core/screen_cache.slot_time)."""
    from core.screen_cache import slot_time
    newest = 0.0
    for slot in slots:
        try:
            newest = max(newest, slot_time(slot))
        except (OSError, ValueError):
            continue
    return newest


def _banner_parts(img_bgr, x, y=BANNER_ANCHOR[1]):
    dx, dy = _banner_shift(x, y)
    out = []
    for x1, y1, x2, y2 in (BANNER_BOX, BANNER_SPLIT):
        part = img_bgr[y1 + dy:y2 + dy, x1 + dx:x2 + dx]
        out.append(cv2.resize(part, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA))
    return out


def _load_banner_refs():
    global _banner_refs
    if _banner_refs is None:
        refs = {}
        try:
            with np.load(os.path.join(str(s.IMG_DIR), "floors", "banners.npz"), allow_pickle=False) as data:
                for floor, box, split in zip(data["floors"], data["box"], data["split"]):
                    refs[int(floor)] = (box, split)
        except (OSError, KeyError, ValueError):
            pass
        _banner_refs = refs
    return _banner_refs


def banner_diff(img_bgr, floor):
    """Mean absolute difference of the banner's opaque parts (the "Floor NN"
    box and the ore-split row) from the sweep's banner of the same floor, or
    None without a reference. Normal banners: <= 2.5. The zone title is
    left out: it is see-through, so the floor behind it shows."""
    ref = _load_banner_refs().get(int(floor))
    score, x, y = _banner_word(img_bgr)
    if ref is None or score < BANNER_THRESHOLD:
        return None
    parts = _banner_parts(img_bgr, x, y)
    # A bomb-rotation notification strip ("Free bomb", black, full width) can
    # cross the split row (2026-12-04 03:51, 04:22): then only the box counts.
    x1, y1, x2, y2 = BANNER_SPLIT
    dx, dy = _banner_shift(x, y)
    split = img_bgr[y1 + dy:y2 + dy, x1 + dx:x2 + dx]
    if split.size and float((split.max(axis=2) < 25).mean()) > BANNER_SPLIT_COVERED:
        parts, ref = parts[:1], ref[:1]
    diffs = [float(np.abs(a.astype(int) - b.astype(int)).mean())
             for a, b in zip(parts, ref) if a.shape == b.shape]
    return max(diffs) if diffs else None


def _collect_banner(img_bgr, floor):
    """Once per floor change: keep a crop of the banner (temp/floor_banners/)
    and flag one that differs from the floor's usual banner, so the first
    Golden / Rainbow floor banner (look unknown, 2026-12-04) can be found
    and labelled. Publishes state.floor_banner_unusual."""
    global _banner_seen
    now = time.time()
    if _banner_seen[0] == floor and now - _banner_seen[1] < 30.0:
        return None
    _banner_seen = (floor, now)
    diff = banner_diff(img_bgr, floor)
    unusual = diff is not None and diff > BANNER_UNUSUAL_DIFF
    try:
        d = os.path.join(str(s.TEMP_DIR), "floor_banners")
        os.makedirs(d, exist_ok=True)
        tag = "x" if diff is None else f"{diff:.1f}"
        name = f"{time.strftime('%Y%m%d_%H%M%S')}_f{floor:03d}_d{tag}{'_UNUSUAL' if unusual else ''}.png"
        dx, dy = _banner_shift(*_banner_word(img_bgr)[1:])
        crop_ = img_bgr[max(0, 230 + dy):480 + dy, max(0, 250 + dx):650 + dx]
        ok, buf = cv2.imencode(".png", crop_ if not unusual and crop_.size else img_bgr)
        if ok:
            with open(os.path.join(d, name), "wb") as fh:
                fh.write(buf.tobytes())
        names = sorted(n for n in os.listdir(d) if n.endswith(".png") and "_UNUSUAL" not in n)
        for old in names[:-BANNER_KEEP]:
            os.remove(os.path.join(d, old))
    except OSError:
        name = None
    if unusual:
        state.floor_banner_unusual = {"floor": int(floor), "ts": now, "diff": round(diff, 1), "file": name}
        _log(f"[FLOOR] unusual banner on floor {floor} (diff {diff:.1f}, usual <= 2.5) -> temp/floor_banners/{name}")
    return diff


def _plausible(floor, frame_ts):
    """Floor Auto descends one floor at a time; the bot's own floor taps are
    noted before their banner, and contract jumps go up. A banner more than
    BANNER_JUMP floors below a known floor is taken only when a second frame
    shows the same number or the next floors follow it."""
    global _banner_doubt
    current = getattr(state, "current_floor", None)
    if current is None or getattr(state, "current_floor_stale", False) or floor <= current + BANNER_JUMP:
        _banner_doubt = None
        return True
    if _banner_doubt and frame_ts > _banner_doubt[1] and frame_ts - _banner_doubt[1] <= BANNER_DOUBT_S \
            and _banner_doubt[0] <= floor <= _banner_doubt[0] + BANNER_JUMP:
        # The same number on a later frame, or the next floors (the fast
        # climb after a prestige: banner 5 on floor 1, then 6) confirm it.
        _banner_doubt = None
        return True
    _banner_doubt = (floor, frame_ts)
    _log(f"[FLOOR] banner reads floor {floor} on floor {current}: waiting for a second frame", "FULL")
    return False


def _consider_banner(img, frame_ts, on_mine=None):
    """Read a banner on one frame and note it when plausible. `on_mine`
    (known by the caller, else computed) keeps the frame for audit saves."""
    global _last_mine_frame
    with _banner_lock:
        floor = read_banner(img)
        if floor is None:
            if on_mine is None:
                on_mine = img.ndim == 3 and _on_mine(img)
            if on_mine:
                _last_mine_frame = (time.time(), img)
            return None
        if not _plausible(floor, frame_ts):
            return None
        note(floor, "banner")
        try:
            _collect_banner(img, floor)
            if floor not in _shipped:
                _save_new_floor(floor, img, banner=True)
        except Exception as e:
            _log(f"[FLOOR] banner collect failed: {type(e).__name__}: {e}")
        return floor


def _check_banner():
    """Read the newest cached frame (never capture) when a slot file changed
    since the last check. Returns the floor read or None."""
    global _last_banner_frame
    slots = _accept_slots()
    newest = _newest_mtime(slots)
    if newest <= _last_banner_frame:
        return None
    _last_banner_frame = newest
    img, _w, _h, _slot, _age = get_latest_cached_screen(slots, 3.0, color=True)
    if img is None:
        return None
    return _consider_banner(img, newest)


def offer_frame(frame):
    """A frame the watch loop captured (every ~0.43 s). The floor-change
    banner shows for about a second, so the worker's own reads (every
    ~15 s on a climb) caught 9 of 38 banners (2026-12-11 11:16-11:20); the
    stream sees most of them, often on two frames in a row, which also
    satisfies the deep-jump second-frame rule. The frame is kept for looks
    too. Never raises: the caller is the watch list."""
    global _stream_frame
    try:
        img, ts, on_mine = frame.img, frame.ts, frame.on_mine
        if img is None or getattr(img, "ndim", 0) != 3 or not getattr(state, "detect_floor_enabled", True):
            return None
        _stream_frame = (float(ts), img)
        return _consider_banner(img, float(ts), on_mine)
    except Exception as e:
        _log(f"[FLOOR] stream frame failed: {type(e).__name__}: {e}")
        return None


# ------------------------------------------------------------------ looks

def _on_mine(img_bgr):
    from features import floors
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY) if img_bgr.ndim == 3 else img_bgr
    return floors.on_mine(gray)


def pair_of(floor):
    """Floors 2k-1 and 2k share one ore pair (features/ore_map.py)."""
    return (int(floor) + 1) // 2


def pair_floors(pair):
    return (2 * pair - 1, 2 * pair)


def judge(sig, current):
    """What one look means, on ore pairs. Returns (action, floor, info):
    "confirm"  the current floor's pair matches (about as well as the best);
    "change"   another pair matches confidently; floor is current + 1 when
               that pair holds it (floor Auto's step), else the pair's
               closer floor;
    "unsure"   nothing confident;  "none"  no profiles."""
    ranked = match(sig)
    if not ranked:
        return "none", None, "no profiles"
    max_dist = float(getattr(s, "DETECT_FLOOR_MAX_DIST", 0.35))
    margin = float(getattr(s, "DETECT_FLOOR_MARGIN", 0.05))
    pairs = {}
    for d, f in ranked:                       # ranked best first
        pairs.setdefault(pair_of(f), (d, f))
    order = sorted((d, p, f) for p, (d, f) in pairs.items())
    d1, p1, f1 = order[0]
    d2 = order[1][0] if len(order) > 1 else 1.0
    info = f"pair {pair_floors(p1)[0]}-{pair_floors(p1)[1]} ({d1:.3f}), next {d2:.3f}"
    if current is not None and pair_of(current) in pairs:
        dc = pairs[pair_of(current)][0]
        if dc <= max_dist and dc - d1 <= margin:
            return "confirm", current, info
    if d1 <= max_dist and d2 - d1 >= margin:
        if current is not None and current + 1 in pair_floors(p1):
            return "change", current + 1, info
        return "change", f1, info
    return "unsure", None, info


def _look(img_bgr):
    """One visual check of a mine frame; updates the state."""
    global _candidate, _misses
    part = crop(img_bgr)
    sig = signature(part) if part is not None else None
    if sig is None:
        return "no signature"
    current = getattr(state, "current_floor", None)
    source = getattr(state, "current_floor_source", "")
    action, floor, info = judge(sig, current)
    state.detect_floor_last_match = info
    if action == "confirm":
        _candidate, _misses = None, 0
        # A look confirms the ore pair only. A restored floor may be one off
        # (the miner kept descending during the restart: 63 -> 64, 54 -> 59
        # on 2026-12-04), so like an approximate one it stays stale until a
        # banner, panel read, floor tap or contract read.
        approx = source in ("look?", "restored")
        if getattr(state, "current_floor_stale", False) and not approx:
            _log(f"[FLOOR] floor {current} confirmed by a look ({info})")
        # The age stays that of the last exact read: a look confirms the
        # pair, not the floor (11:16-11:18: 29 "0s old" while the miner was on 33).
        _publish(current, source or "look", stale=approx,
                 ts=getattr(state, "current_floor_ts", 0.0) or None)
        return "confirm"
    if action == "change" and current is not None and not getattr(state, "current_floor_stale", False) \
            and not _profiles.get(current):
        # An exact floor without a profile (deep floors before samples
        # exist) would look like the nearest known zone: 48 matched Space
        # 29-30 at 0.17 (2026-12-04 13:51). Banners and panel reads move it.
        _candidate = None
        return "no profile for the current floor"
    if action == "change":
        step = current is not None and floor == current + 1
        # Counted per ore pair: the closer floor inside a pair flips between looks.
        hits = _candidate[1] + 1 if _candidate and _candidate[0] == pair_of(floor) else 1
        _candidate = (pair_of(floor), hits)
        if step or hits >= 2:
            # Only floor Auto's one-floor step is exact; a jump (contract
            # floor button, a missed banner) is right to the ore pair.
            _log(f"[FLOOR] floor {floor}{'' if step else '?'} by a look (was {current}; {info})")
            _publish(floor, "look" if step else "look?", stale=not step)
            _candidate, _misses = None, 0
            return "change"
        return "candidate"
    _candidate = None
    if action == "unsure" and current is not None and _profiles.get(current):
        _misses += 1
        if _misses >= 2 and not getattr(state, "current_floor_stale", False):
            _mark_stale()
            _log(f"[FLOOR] floor {current} no longer matches the picture -> unknown ({info})")
    return action


def _get_frame(fresh=False):
    max_age = 2.0 if fresh else float(getattr(s, "DETECT_FLOOR_CACHE_MAX_AGE_S", 10.0))
    offered = _stream_frame
    if offered is not None and time.time() - offered[0] <= min(max_age, STREAM_FRAME_MAX_AGE_S):
        return offered[1]
    img, _w, _h, _slot, _age = get_latest_cached_screen(_accept_slots(), max_age, color=True)
    if img is not None:
        return img
    img, _w, _h = get_screen(_SCR_SLOT_DEFAULT, max_age=0.0, force=True, color=True)
    return img


def _take_pending():
    """Learn the pending sample when it is due. Returns True when handled."""
    global _pending
    pending = _pending
    if pending is None:
        return False
    floor, due, expire = pending
    now = time.time()
    if now > expire or getattr(state, "current_floor", None) != floor:
        _pending = None
        return False
    if now < due:
        return False
    img = _get_frame(fresh=True)
    if img is None or img.ndim != 3 or not _on_mine(img) or banner_visible(img):
        return False       # a menu or the banner is up; try again until it expires
    learn(floor, img, getattr(state, "current_floor_source", "") or "event")
    if floor not in _shipped:
        _save_new_floor(floor, img)
    if _pending == pending:
        _pending = None
    _log(f"[FLOOR] learned a sample of floor {floor} ({len(_profiles.get(floor, []))} profile(s))", "FULL")
    return True


def _save_new_floor(floor, img, banner=False):
    """Passive collection for floors without a shipped profile: the first
    banner (fNNN_banner.png) and up to NEW_FLOOR_FRAMES full mine frames
    (fNNN_<unix time>.png) in temp/floor_new/, named the way
    tools/build_floor_profiles.py reads a sweep directory."""
    try:
        d = os.path.join(str(s.TEMP_DIR), "floor_new")
        os.makedirs(d, exist_ok=True)
        if banner:
            path = os.path.join(d, f"f{int(floor):03d}_banner.png")
            if os.path.exists(path):
                return None
        else:
            mine = [n for n in os.listdir(d) if n.startswith(f"f{int(floor):03d}_") and "banner" not in n]
            if len(mine) >= NEW_FLOOR_FRAMES:
                return None
            path = os.path.join(d, f"f{int(floor):03d}_{int(time.time())}.png")
        ok, buf = cv2.imencode(".png", img)
        if ok:
            with open(path, "wb") as fh:
                fh.write(buf.tobytes())
            _log(f"[FLOOR] new floor {floor}: saved {os.path.basename(path)} (temp/floor_new/)", "FULL")
            return path
    except OSError as e:
        _log(f"[FLOOR] new floor sample failed: {e}")
    return None


def run_look():
    """One look (or a pending sample). Returns a short result."""
    if _take_pending():
        return "sample"
    if not _profiles:
        return "no profiles"
    img = _get_frame()
    if img is None or img.ndim != 3:
        state.detect_floor_last_error = "no screenshot"
        return "no screenshot"
    if banner_visible(img):
        return "banner"
    if not _on_mine(img):
        return "not on the mine"
    global _last_mine_frame
    _last_mine_frame = (time.time(), img)
    state.detect_floor_last_error = ""
    return _look(img)


def _sleep_interruptible(seconds):
    if _wake_evt.wait(timeout=seconds):
        _wake_evt.clear()


def _worker():
    _log("[FLOOR] worker thread started", "FULL")
    _sleep_interruptible(3.0)
    next_look = 0.0
    while not _stop_evt.is_set():
        try:
            interval = float(getattr(s, "DETECT_FLOOR_INTERVAL_S", 10.0))
            if not getattr(state, "detect_floor_enabled", True):
                state.detect_floor_next_check_ts = 0.0
                _sleep_interruptible(5.0)
                continue
            if not is_game_running():
                state.detect_floor_next_check_ts = time.time() + 30.0
                _sleep_interruptible(30.0)
                continue
            _check_banner()
            if time.time() >= next_look or (_pending is not None and time.time() >= _pending[1]):
                run_look()
                next_look = time.time() + interval
                state.detect_floor_next_check_ts = next_look
            _sleep_interruptible(BANNER_POLL_S)
        except Exception as e:
            _log(f"[FLOOR] worker error: {type(e).__name__}: {e}")
            time.sleep(5.0)


def start():
    """Load profiles, restore the last floor and start the worker (idempotent)."""
    global _thread, _thread_started
    if _thread_started:
        return
    _thread_started = True
    n = load_profiles()
    restored = restore_after_restart()
    _log(f"[FLOOR] floor tracking armed ({n} floor profile(s); last floor {restored})")
    _stop_evt.clear()
    _thread = threading.Thread(target=_worker, daemon=True, name="detect-floor-worker")
    _thread.start()


def toggle():
    new = not bool(getattr(state, "detect_floor_enabled", True))
    state.detect_floor_enabled = new
    if new:
        _wake_evt.set()
    _log(f"[FLOOR] toggled -> {'ON' if new else 'OFF'}")
    return new


def trigger_now():
    _wake_evt.set()
