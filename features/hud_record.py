# features/hud_record.py - one passive record of what the bomb panel shows
"""The auto-fire slot, the bomb counts and the drone toggles, read from the
frame loop's shared frame (docs/SIMPLIFY_PLAN.md S6, shadow first).

Today two consumers read these pixels from screenshots of their own: the
floor check (`floors._manage_autofire`, every floor_manager run) and the
Transmuter pulse worker. The watcher `hud_record` reads them once every
EVERY_S on a mine frame and keeps the newest answer here. Nothing acts on
the record yet: the floor check compares its own reads with it (`compare`)
and journals the differences (stage `hud_record` in temp/decisions.jsonl),
so a deployed day shows whether the record could replace those reads.

Never a watcher hit, never a tap, never the action lock.
"""
import threading
import time

import config.app_state as state

EVERY_S = 2.0
MAX_AGE_S = 6.0              # a record older than this says nothing (three missed reads)
COUNTS = ("exp", "plenty", "transmuter", "mega", "infinity")
# Counts move between two reads (auto-fire spends, recharge refills): only a
# larger gap is a difference. The larger of the two bounds applies.
COUNT_TOL = 30
COUNT_TOL_FRACTION = 0.05

_lock = threading.Lock()
_record = None


def read(img, gray):
    """What one mine frame shows: {"panel": bool} and, with the bomb panel
    open, "slot" (a bomb name, "off", or None when the icon is unsure),
    "counts" {name: n} for the counts that read and "toggles" {name: look}."""
    from features import drone_pause, floors
    from features import floor_slot
    panel = bool(floors._found(gray, floors.EXP_BOMB, floors.BOMB_ROI, 0.85)["found"])
    out = {"panel": panel}
    if not panel:
        return out
    on = floors._found(gray, floors.AF_STOP, floors.AF_ROI, 0.85)["found"]
    out["slot"] = floor_slot.slot_bomb(gray) if on else "off"
    counts = {}
    for name in COUNTS:
        n = floor_slot._bomb_count(img, name)
        if n is not None:
            counts[name] = int(n)
    out["counts"] = counts
    out["toggles"] = {name: drone_pause.toggle_state(name, img) for name in drone_pause.TOGGLES}
    return out


def detect(frame):
    """Watcher check (never a hit): record the panel of this frame."""
    global _record
    try:
        record = read(frame.img, frame.gray)
    except Exception:
        return None
    record["ts"] = float(frame.ts)
    with _lock:
        _record = record
    return None


def latest(max_age_s=MAX_AGE_S, now=None):
    """The newest record (a copy), or None when there is none or it is older
    than `max_age_s`."""
    now = time.time() if now is None else float(now)
    with _lock:
        record = _record
    if record is None or now - record["ts"] > float(max_age_s):
        return None
    return dict(record)


def reset():
    global _record
    with _lock:
        _record = None


def _count_differs(a, b):
    return abs(a - b) > max(COUNT_TOL, COUNT_TOL_FRACTION * max(a, b))


def compare(own, now=None):
    """Differences between a consumer's own reads and the record, as texts;
    None when there is no fresh record with the panel open to compare with.
    `own`: {"slot": ..., "counts": {...}, "toggles": {...}}, any part missing
    or None is not compared."""
    record = latest(now=now)
    if record is None or not record.get("panel"):
        return None
    diffs = []
    slot = own.get("slot")
    if slot is not None and record.get("slot") is not None and slot != record["slot"]:
        diffs.append(f"slot: record {record['slot']}, read {slot}")
    for name, n in sorted((own.get("counts") or {}).items()):
        seen = (record.get("counts") or {}).get(name)
        if n is not None and seen is not None and _count_differs(int(n), int(seen)):
            diffs.append(f"count {name}: record {seen}, read {n}")
    for name, look in sorted((own.get("toggles") or {}).items()):
        seen = (record.get("toggles") or {}).get(name)
        if look is not None and seen is not None and look != seen:
            diffs.append(f"toggle {name}: record {seen}, read {look}")
    return diffs


def shadow(own, now=None, journal=None):
    """The floor check's comparison: count it, and journal a difference."""
    now = time.time() if now is None else float(now)
    diffs = compare(own, now)
    stats = getattr(state, "hud_record_shadow", None)
    if not isinstance(stats, dict):
        stats = state.hud_record_shadow = {"checks": 0, "no_record": 0, "differing": 0}
    stats["checks"] += 1
    if diffs is None:
        stats["no_record"] += 1
        return None
    if diffs:
        stats["differing"] += 1
        record = latest(now=now) or {}
        entry = {"ts": now, "stage": "hud_record", "differs": diffs,
                 "record_age_s": round(now - record.get("ts", now), 2)}
        try:
            if journal is None:
                from features import arbiter
                journal = arbiter.write_journal
            journal(entry)
        except Exception:
            pass
    return diffs
