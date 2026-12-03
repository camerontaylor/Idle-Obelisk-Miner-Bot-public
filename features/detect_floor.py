# features/detect_floor.py - track the floor the miner is on
"""
Publishes the current floor to state.current_floor, the way detect_level
publishes the level. The mine HUD shows no floor number (the box beside the
floor arrows counts the rocks left to unlock the next floor), so the floor is
tracked from two kinds of evidence:

Events (exact)
    Every helper that opens Floor Select or taps a floor button reports what
    it saw or did: note_panel(img) reads the green (current) button,
    note(floor, "move") follows a floor tap, note(1, "prestige") follows a
    prestige. Nothing here opens the panel itself.

Looks (visual, between events)
    Floor Auto descends and the contract floor button jumps without telling
    anyone, so a worker compares the mine picture with stored profiles: a
    hue/saturation histogram of the play area (ROI), which captures the
    zone art (one background per 7-floor zone) and the ore pair and its mix
    (odd floor 80/20, even floor 50/50; features/ore_map.py). Profiles are
    learned online: after each event, the next mine frame becomes a sample
    for that floor (temp/floor_samples/, temp/floor_profiles.json); shipped
    profiles in images/floors/profiles.json seed every install.

Rules
    - An event always wins and resets the "stale" flag.
    - A confident visual match (distance <= MAX_DIST and a margin to the
      next floor) confirms the floor or, seen on two scans in a row, changes
      it (one scan when it is the next floor down: floor Auto's normal step).
    - When the picture no longer matches the current floor and no floor
      matches confidently, the value is kept but marked stale; workflow
      floor_* conditions are False while the floor is unknown or stale.
    - The last floor is saved in temp/floor_state.json and restored as stale
      after a restart, until an event or a look confirms it.

Read-only: the worker reuses cached screenshots (or captures its own slot)
and never takes the action lock or taps.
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

_thread = None
_thread_started = False
_stop_evt = threading.Event()
_wake_evt = threading.Event()
_lock = threading.Lock()

_profiles = {}        # floor -> [np.ndarray signature]
_shipped = {}         # floor -> signatures from images/floors/profiles.json
_learned = {}         # floor -> signatures learned on this install
_pending = None       # (floor, due_ts, expire_ts) sample to take
_candidate = None     # (floor, hits) visual change seen on consecutive scans
_misses = 0           # consecutive scans that did not match the current floor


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
    return os.path.join(str(s.IMG_DIR), "floors", "profiles.json")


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
        _shipped = _read_profiles(_shipped_path())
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


def _publish(floor, source, stale=False, ts=None):
    prev = getattr(state, "current_floor", None)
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


def note(floor, source="event", img=None):
    """An exact floor from an event: a floor panel read, a floor tap or a
    prestige. `img` (a mine frame) is learned at once; otherwise the worker
    takes the next mine frame (after the floor-change banner for a move).
    Never raises: callers are game actions."""
    global _pending, _candidate, _misses
    try:
        floor = int(floor)
    except (TypeError, ValueError):
        return
    if not 1 <= floor <= MAX_FLOOR:
        return
    prev = getattr(state, "current_floor", None)
    _publish(floor, source)
    _candidate, _misses = None, 0
    if prev != floor:
        _log(f"[FLOOR] floor {floor} ({source}; was {prev})")
    if source == "prestige" or not getattr(s, "DETECT_FLOOR_LEARN", True):
        _pending = None        # floor 1 is left within seconds after a prestige
        return
    try:
        if img is not None and _on_mine(img):
            learn(floor, img, source)
            _pending = None
            return
    except Exception as e:
        _log(f"[FLOOR] sample failed: {type(e).__name__}: {e}")
    now = time.time()
    settle = MOVE_SETTLE_S if source == "move" else 0.0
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
        state.current_floor_ts = float(data.get("ts") or 0.0)
        return floor
    return None


def known_floor():
    """The current floor when it is known and not stale, else None."""
    if getattr(state, "current_floor_stale", True):
        return None
    return getattr(state, "current_floor", None)


# ------------------------------------------------------------------ looks

def _on_mine(img_bgr):
    from features import floors
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY) if img_bgr.ndim == 3 else img_bgr
    return floors.on_mine(gray)


def judge(sig, current, stale=False):
    """Decide what one look means. Returns (action, floor, info):
    "confirm" (current floor matches), "change" (a confident other floor;
    the caller requires it twice unless it is current + 1), "unsure"
    (nothing confident) or "none" (no profiles)."""
    ranked = match(sig)
    if not ranked:
        return "none", None, "no profiles"
    max_dist = float(getattr(s, "DETECT_FLOOR_MAX_DIST", 0.35))
    margin = float(getattr(s, "DETECT_FLOOR_MARGIN", 0.05))
    d1, f1 = ranked[0]
    d2 = ranked[1][0] if len(ranked) > 1 else 1.0
    info = f"best {f1} ({d1:.3f}), next {d2:.3f}"
    if current is not None:
        cur = next((d for d, f in ranked if f == current), None)
        # The current floor is kept while it is about as close as the best:
        # odd/even floors of a pair look alike and differ only in the mix.
        if cur is not None and cur <= max_dist and cur - d1 <= margin:
            return "confirm", current, info + f", current {current} ({cur:.3f})"
    if d1 <= max_dist and d2 - d1 >= margin:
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
    action, floor, info = judge(sig, current)
    state.detect_floor_last_match = info
    if action == "confirm":
        _candidate, _misses = None, 0
        if getattr(state, "current_floor_stale", False):
            _log(f"[FLOOR] floor {current} confirmed by a look ({info})")
        _publish(current, getattr(state, "current_floor_source", "") or "look")
        return "confirm"
    if action == "change":
        hits = _candidate[1] + 1 if _candidate and _candidate[0] == floor else 1
        _candidate = (floor, hits)
        if hits >= 2 or (current is not None and floor == current + 1):
            _log(f"[FLOOR] floor {floor} by a look (was {current}; {info})")
            _publish(floor, "look")
            _candidate, _misses = None, 0
            return "change"
        return "candidate"
    _candidate = None
    if action == "unsure" and current is not None and floor is None:
        cur_profiles = _profiles.get(current)
        if cur_profiles:   # only a floor with a profile can be told apart
            _misses += 1
            if _misses >= 2 and not getattr(state, "current_floor_stale", False):
                state.current_floor_stale = True
                _log(f"[FLOOR] floor {current} no longer matches the picture -> unknown ({info})")
    return action


def _get_frame(fresh=False):
    max_age = 2.0 if fresh else float(getattr(s, "DETECT_FLOOR_CACHE_MAX_AGE_S", 10.0))
    slots = list(getattr(s, "DETECT_FLOOR_ACCEPT_SLOTS",
                         ["game_scr", "freebie_scr", "lootbug_scr", "wf_scr", "star_scr", _SCR_SLOT_DEFAULT]))
    img, _w, _h, _slot, _age = get_latest_cached_screen(slots, max_age, color=True)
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
    if img is None or img.ndim != 3 or not _on_mine(img):
        return False       # a menu is open; try again until it expires
    learn(floor, img, getattr(state, "current_floor_source", "") or "event")
    if _pending == pending:
        _pending = None
    _log(f"[FLOOR] learned a sample of floor {floor} ({len(_profiles.get(floor, []))} profile(s))", "FULL")
    return True


def run_cycle():
    if _take_pending():
        return "sample"
    if not _profiles:
        return "no profiles"
    img = _get_frame()
    if img is None or img.ndim != 3:
        state.detect_floor_last_error = "no screenshot"
        return "no screenshot"
    if not _on_mine(img):
        return "not on the mine"
    state.detect_floor_last_error = ""
    return _look(img)


def _sleep_interruptible(seconds):
    if _wake_evt.wait(timeout=seconds):
        _wake_evt.clear()


def _worker():
    _log("[FLOOR] worker thread started", "FULL")
    _sleep_interruptible(3.0)
    while not _stop_evt.is_set():
        try:
            interval = float(getattr(s, "DETECT_FLOOR_INTERVAL_S", 10.0))
            if _pending is not None:
                interval = min(interval, 1.0)
            if not getattr(state, "detect_floor_enabled", True):
                state.detect_floor_next_check_ts = 0.0
                _sleep_interruptible(min(5.0, interval))
                continue
            if not is_game_running():
                state.detect_floor_next_check_ts = time.time() + min(30.0, interval)
                _sleep_interruptible(min(30.0, interval))
                continue
            run_cycle()
            state.detect_floor_next_check_ts = time.time() + interval
            _sleep_interruptible(interval)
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
