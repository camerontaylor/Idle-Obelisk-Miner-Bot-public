# features/veinmorph.py - fire the Veinmorpher Bomb, one charge per check
"""The Veinmorpher Bomb (unlocked 2026-12-06; skill tree): each fire rolls
10% "morph all ores to veins" and, separately, 10% "make all veins golden"
on the current screen (wiki Bombs page, read 2026-12-06; base recharge
570 s). Its slot is the sixth of the bomb panel's first row, (591, 1131),
right of Founders.

Owner 2026-12-06:
  - on floors with unlocked veins the ores die to any hit, so the screen is
    always a full one: no need to wait for a fresh rock set;
  - only on floors with veins: up to settings STAR_MAX_FLOOR (the same
    limit as star tracking; 0 = no limit);
  - in excess (more than settings BOMB_EXCESS charges) it is always used
    there; otherwise only inside the star tracking preference (the
    STAR_PREFER_ZONE floors, or the zone a waiting target is short of, or
    the floor manager's prefer_floors), see floors.star_prefer;
  - it may get in the way of Grainbow hunting a little; the charges are
    scarce, so it rarely matters. A drone-paused rainbow floor waiting for
    its Grainbow run is still skipped (morphing its ores would lose them).

One charge per check, fired like the farm pulse: auto-fire on for
FARM_PULSE_ON_S with the Veinmorpher selected (exactly one charge), then
the bomb that was on auto-fire before is put back. Never Fire All (it
spends the whole stock on one screen, where only one morph can count).
"""
import time

import cv2

from features import floors

SLOT = (591, 1131)
ICON_TPL = "workflows/bomb_interface/veinmorph_bomb_tpl.png"
ICON_ROI = (SLOT[0] - 50, SLOT[1] - 50, SLOT[0] + 50, SLOT[1] + 40)
ICON_THR = 0.7          # 1.00 on its slot, at most 0.40 on the others (2026-12-06);
                        # low because a recharge timer may cover part of the icon

_last_count = None      # charges at the last panel read
_count_ts = 0.0
COUNT_RECHECK_S = 600.0 # outside the preference, re-read the count this often (refills)
last_fire = None        # (time, floor, why, before, after) of the last charge fired


def decide(floor, count, cap, prefer, excess_n):
    """Pure rule: (fire?, why). `cap` None = no floor limit; `prefer`
    (first, last) or None; `count` None = not read."""
    if floor is None:
        return False, "floor unknown"
    if cap is not None and floor > cap:
        return False, f"floor {floor} past STAR_MAX_FLOOR {cap} (no veins)"
    if count is None:
        return False, "charges unreadable"
    if count <= 0:
        return False, "no charges"
    if count > excess_n:
        return True, f"excess ({count} > {excess_n})"
    if prefer and prefer[0] <= floor <= prefer[1]:
        return True, f"star preference {prefer[0]}-{prefer[1]}"
    where = f"{prefer[0]}-{prefer[1]}" if prefer else "none"
    return False, f"floor {floor} outside the star preference ({where}), {count} <= excess {excess_n}"


def _gray(img):
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def _paused_rainbow():
    try:
        from features import catcher, drone_pause
        return drone_pause._last_mode not in (None, "off") and catcher.rainbow_lasting() > 0
    except Exception:
        return False


def read_count(img):
    from core.digit_reader import read_int
    cx, cy = SLOT
    return read_int(img, (cx - 38, cy + 22, cx + 42, cy + 46), "cnt")


def slot_ok(gray):
    return floors._found(gray, ICON_TPL, ICON_ROI, ICON_THR)["found"]


def _auto_on(screen, tap, sleep, want=None):
    """Tap Auto (auto-fire off, the wanted bomb selected); True once Stop
    shows (and the slot shows `want`, when given)."""
    img = screen()
    if img is None:
        return False
    auto = floors._found(_gray(img), floors.AF_AUTO, floors.AF_ROI, 0.85)
    if not auto["found"]:
        return False
    tap(auto["cx"], auto["cy"])
    for _ in range(3):
        sleep(0.8)
        img = screen()
        if img is None:
            continue
        g = _gray(img)
        if floors._found(g, floors.AF_STOP, floors.AF_ROI, 0.85)["found"] and \
                (want is None or floors.slot_bomb(g) == want):
            return True
    return False


def fire(screen, tap, sleep, log, prefer_default="19-24"):
    """One check; returns a short result."""
    global _last_count, _count_ts, last_fire
    img = screen()
    if img is None:
        return "no screenshot"
    gray = _gray(img)
    if not floors.on_mine(gray):
        return "skip (mine HUD not visible)"
    from features import detect_floor
    floor = detect_floor.known_floor()
    cap = floors.star_max_floor()
    prefer, _note = floors.star_prefer(prefer_default)
    excess_n = floors.excess()[0]
    # Skips that need no panel read: unknown floor, no veins, or outside the
    # preference while the last count was not in excess.
    stale = _last_count is None or time.time() - _count_ts >= COUNT_RECHECK_S
    guess = excess_n + 1 if stale else _last_count
    go, why = decide(floor, guess, cap, prefer, excess_n)
    if not go and why != "no charges":
        return f"skip: {why}"
    if _paused_rainbow():
        return "skip: drone-paused rainbow floor (Grainbow)"
    opened = False
    closed = floors._found(gray, floors.BOMB_CLOSED, floors.BOMB_TOGGLE_ROI, 0.85)
    if closed["found"]:
        tap(closed["cx"], closed["cy"])
        sleep(1.0)
        opened = True
    try:
        img = screen()
        gray = _gray(img) if img is not None else None
        if gray is None or not floors._found(gray, floors.EXP_BOMB, floors.BOMB_ROI, 0.85)["found"]:
            return "bomb panel not visible"
        if not slot_ok(gray):
            return "Veinmorpher icon not at its slot"
        count = read_count(img)
        if count is not None:
            _last_count, _count_ts = count, time.time()
        go, why = decide(floor, count, cap, prefer, excess_n)
        if not go:
            return f"skip: {why}"
        on = floors._found(gray, floors.AF_STOP, floors.AF_ROI, 0.85)["found"]
        before_bomb = (floors.slot_bomb(gray) if on else "off")
        if on and not floors._auto_fire_off(screen, tap, sleep):
            return "auto-fire switch off not confirmed"
        tap(*SLOT)
        sleep(0.6)
        img = screen()
        auto = floors._found(_gray(img), floors.AF_AUTO, floors.AF_ROI, 0.85) if img is not None else None
        if not auto or not auto["found"]:
            return "Auto button not found"
        tap(auto["cx"], auto["cy"])      # fires one charge on the off -> on edge
        sleep(floors.FARM_PULSE_ON_S)
        if not floors._auto_fire_off(screen, tap, sleep):
            log("[VEINMORPH] auto-fire did not switch off after the Veinmorpher")
            floors._applied = None       # the auto-fire step re-decides from the screen
            return "auto-fire switch off not confirmed"
        back = ""
        if before_bomb in floors.AF_BOMBS:
            tap(*floors.AF_BOMBS[before_bomb])
            sleep(0.6)
            ok = _auto_on(screen, tap, sleep, before_bomb)
            back = f", {floors.AF_NAMES[before_bomb]} back on auto-fire" + ("" if ok else " NOT confirmed")
            if floors._applied != "pulse":
                floors._applied = before_bomb if ok else None
        elif before_bomb is None:        # auto-fire was on with an unknown bomb
            floors._applied = None
            back = ", auto-fire left off (bomb before unknown: the auto-fire step re-applies)"
        sleep(0.5)                       # the counter updates about 1 s after the fire
        img = screen()
        after = read_count(img) if img is not None else None
        if after is not None:
            _last_count, _count_ts = after, time.time()
        last_fire = (time.time(), floor, why, count, after)
        log(f"[VEINMORPH] fired one on floor {floor} ({why}), charges {count} -> {after}{back}")
        try:
            from features import metrics
            metrics.record("bombs.veinmorph", after if after is not None else count, log=False)
        except Exception:
            pass
        return f"fired on floor {floor} ({why})"
    finally:
        if opened:
            img = screen()
            if img is not None:
                m = floors._found(_gray(img), floors.BOMB_OPENED, floors.BOMB_TOGGLE_ROI, 0.85)
                if m["found"]:
                    tap(m["cx"], m["cy"])
                    sleep(0.4)

