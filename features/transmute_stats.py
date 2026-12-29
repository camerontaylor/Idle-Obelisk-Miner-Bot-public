# features/transmute_stats.py - how many Transmuter pulses mark the rocks
"""Measures the Transmuter pulse on the screen: does each tap on Fire put the
Transmuter's icon on the rocks, and if not, why? (docs/TRANSMUTE_STATS.md)

The emulator pushes every frame the game draws (`emu_grpc.ScreenshotStream`,
60 a second). Four things are read from each, all measured on frames of
2026-12-28 (floor 84):

- the auto-fire timer bar: it drops to empty on the frame the auto bomb lands;
- the Fire button: it darkens on the frame the hand bomb lands;
- the dark share of the rock field: dead rocks are drawn dark, and the whole
  set comes back in one frame (the refill), ~0.43 s after its last rock died;
- the Transmuter icons on the rocks (features/transmute_marks.py).

`Tracker` is pure: frames in, one record per tap, set and landing out. A tap
is one of
  marked  Transmuter icons came up on the rocks;
  empty   the set was dead: `early_ms` is how much later the next one came, so
          a small value means the pulse was just too early;
  again   the rocks carried the Transmuter's icon already;
  missed  rocks stood there without it, and none came up.
`Bucket` adds the records up, with the top-right resource panel as a second
witness: bars are only collected from Transmuter-marked rocks, and their rows
fade out when none come in.

`start()` runs it in the bot while TRANSMUTE_STATS is "on" (live setting, off
by default) and the mine is on screen: one line a minute per floor and pulse
setting in temp/transmute_stats.jsonl. Read only: no tap, no lock.
tools/transmute_stats.py measures without the bot and prints the reports.
"""
import json
import os
import threading
import time
from collections import Counter, deque

import cv2
import numpy as np

from features import bomb_select, hold_phase, resource_panel, transmute_marks

FIRE_ROI = (605, 1385, 715, 1450)     # the bomb panel's Fire button
FIRE_IDLE_R, FIRE_DOWN_R = 157, 115   # its mean red, up and pressed (a press shows ~160 ms)
FIRE_TOL = 15
TRANSMUTER_SLOT = (681, 1231)         # floors.AF_BOMBS

DARK_ROI = (125, 240, 705, 1000)      # rock field below the Modifiers box, left of the resource panel
DARK_STEP = 3                         # every third pixel each way
DARK_MAX = 59                         # a dead rock's pixels: every channel at most this
REFILL_DROP = 0.02                    # dark share lost in one frame: the set is back (0.06-0.09 on floor 84)

MARK_WINDOW_S = 0.10                  # an icon shows on the frame of the tap, or on one of the next few
SET_MAX_S = 20.0                      # a refill this long after the last one starts afresh (menu, floor change)
GAP_S = 0.25                          # no frame for this long: what was pending cannot be judged
PANEL_S = 0.2                         # between two reads of the resource panel
PANEL_BOTTOM = 560                    # resource_panel.SCAN_Y
EARLY_STEP_MS = 10                    # histogram step of `early_ms`


def fire_pressed(img):
    """The Fire button is down (True), up (False), or not readable (None)."""
    x1, y1, x2, y2 = FIRE_ROI
    red = float(img[y1:y2:4, x1:x2:4, 2].mean())
    if abs(red - FIRE_DOWN_R) <= FIRE_TOL:
        return True
    return False if abs(red - FIRE_IDLE_R) <= FIRE_TOL else None


def dark_share(img):
    """Share of the rock field that is drawn as dark as a dead rock."""
    x1, y1, x2, y2 = DARK_ROI
    field = img[y1:y2:DARK_STEP, x1:x2:DARK_STEP].copy()
    return cv2.countNonZero(cv2.inRange(field, (0, 0, 0), (DARK_MAX,) * 3)) / (field.shape[0] * field.shape[1])


class Tracker:
    """feed(ts, img) -> records (dicts with "kind": landing | tap | set)."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.ts = self.fill = self.pressed = None
        self.landing = None          # time of the last auto landing
        self.icons = 0               # Transmuter icons on the last frame
        self.taps = []               # taps not judged yet
        self.set = None              # the rock set on screen
        self.dark = deque()          # (ts, dark share) since its refill

    def feed(self, ts, img):
        out = []
        if self.ts is not None and not 0 <= ts - self.ts <= GAP_S:
            self.reset()
        fill = hold_phase.read_fill(img)
        pressed = fire_pressed(img)
        dark = dark_share(img)
        # A refill needs a dead set: most of the frame-to-frame drop is rocks.
        if self.dark and self.dark[-1][1] - dark >= REFILL_DROP:
            self._refill(ts, out)
        self.dark.append((ts, dark))
        while ts - self.dark[0][0] > SET_MAX_S:
            self.dark.popleft()

        icons = transmute_marks.count_icons(img)
        if self.fill is not None and fill is not None and fill < self.fill - 0.5:
            self.landing = ts
            out.append({"kind": "landing", "ts": ts})
            if self.set:
                self.set["landings"].append(ts)
        if pressed and self.pressed is False and bomb_select.selected_at(img, *TRANSMUTER_SLOT)[0]:
            self.taps.append({"kind": "tap", "ts": ts, "before": self.icons, "result": None})
        if self.set:
            self.set["transmuter"] = max(self.set["transmuter"], icons)
        for tap in self.taps:
            if tap["result"] is None and ts - tap["ts"] <= MARK_WINDOW_S and icons > tap["before"]:
                tap.update(result="marked", icons=icons)
                out.append(tap)
        self.taps = [t for t in self.taps if t["result"] is None]
        self.ts, self.icons = ts, icons
        self.fill = self.fill if fill is None else fill
        self.pressed = self.pressed if pressed is None else pressed
        return out

    def _refill(self, ts, out):
        """A new set stands on the field at `ts`: close the old one, and judge
        the taps that marked nothing by whether it was still alive."""
        died = self._died()
        old = self.set
        if old:
            # A set that came back on the landing frame itself was not hit
            # (no Plenty icon there); one can die on the frame that hits it.
            old["bombed"] = any(old["ts"] < t <= died for t in old["landings"])
            old["life"] = died - old["ts"]
            out.append(old)
        for tap in self.taps:
            if tap["ts"] >= died:
                tap.update(result="empty", early_ms=round(1000 * (ts - tap["ts"])))
            elif old:
                tap["result"] = "again" if tap["before"] else "missed"   # one marked rock can outlive its set
            else:
                continue             # the set was there before the first frame: unknown
            out.append(tap)
        self.taps = []
        self.dark.clear()
        self.set = {"kind": "set", "ts": ts, "after_death": ts - died, "landings": [],
                    "after_landing": None if self.landing is None else ts - self.landing,
                    "transmuter": 0}

    def _died(self):
        """When the last rock of the set went dark: the field has been as dark
        as it is now since then (it stays put until the refill)."""
        shares = list(self.dark)
        dead = float(np.median([d for _t, d in shares[-5:]]))
        live = min(d for _t, d in shares)
        level = dead - 0.1 * (dead - live)
        died = shares[-1][0]
        for t, d in reversed(shares):
            if d < level:
                break
            died = t
        return died


class Bucket:
    """Sums over one stretch of time with one floor and one pulse setting."""

    def __init__(self, floor=None, tag=""):
        self.floor, self.tag = floor, tag
        self.start = self.last = None
        self.seconds = 0.0
        self.n = Counter()
        self.early = Counter()       # early_ms of the empty taps, in EARLY_STEP_MS steps
        self.after_death, self.after_landing = [], []
        self.rise, self.totals = Counter(), {}

    def frame(self, ts, skipped=0):
        if self.start is None:
            self.start = ts
        elif 0 < ts - self.last <= GAP_S:
            self.seconds += ts - self.last
        self.last = ts
        self.n["frames"] += 1
        self.n["skipped"] += skipped

    def add(self, rec):
        kind = rec["kind"]
        self.n[kind + "s"] += 1
        if kind == "tap":
            self.n[rec["result"]] += 1
            if rec["result"] == "empty":
                self.early[rec["early_ms"] // EARLY_STEP_MS * EARLY_STEP_MS] += 1
        elif kind == "set":
            marked = transmute_marks.icons_marked(rec["transmuter"])
            self.n["sets_marked"] += marked
            self.n["sets_bombed"] += rec["bombed"]
            self.n["sets_neither"] += not (marked or rec["bombed"])
            self.after_death.append(rec["after_death"])
            if rec["after_landing"] is not None:
                self.after_landing.append(rec["after_landing"])

    def panel(self, rows):
        """One read of the resource panel (resource_panel.read_panel rows)."""
        self.n["panel_reads"] += 1
        bars = [r for r in rows if r.kind.startswith("bar")]
        self.n["panel_with_bars"] += bool(bars)
        self.n["panel_unlabelled"] += any(r.kind == "unknown" for r in rows)
        for r in rows:
            if r.total is None or not r.known_icon:
                continue             # two unknown icons can share a name
            gain = r.total - self.totals.get(r.icon, r.total)
            self.totals[r.icon] = r.total
            if gain > 0:             # a drop is crafting or a sale
                self.rise[r.icon] += gain
                self.n["bar_pickups"] += r in bars

    def record(self):
        def median_ms(values):
            return round(1000 * float(np.median(values))) if values else None
        return {"ts": round(self.start or 0, 2), "seconds": round(self.seconds, 1), "floor": self.floor,
                "tag": self.tag, **{k: int(v) for k, v in self.n.items()},
                "early_ms": {str(k): v for k, v in sorted(self.early.items())},
                "refill_after_death_ms": median_ms(self.after_death),
                "refill_after_landing_ms": median_ms(self.after_landing),
                "rise": {k: float(f"{v:.6g}") for k, v in self.rise.items()}}


def merge(records):
    """One record out of many; medians are averaged by their number of sets."""
    out = {"seconds": 0.0, "early_ms": Counter(), "rise": Counter()}
    medians = {"refill_after_death_ms": [], "refill_after_landing_ms": []}
    for rec in records:
        for key, value in rec.items():
            if key in medians:
                if value is not None:
                    medians[key].append((value, rec.get("sets", 1)))
            elif key in ("early_ms", "rise"):
                out[key].update(value)
            elif key not in ("ts", "floor", "tag") and isinstance(value, (int, float)):
                out[key] = out.get(key, 0) + value
    for key, pairs in medians.items():
        weight = sum(n for _v, n in pairs)
        out[key] = round(sum(v * n for v, n in pairs) / weight) if weight else None
    return out


def share(rec, part, whole):
    return f"{100 * rec.get(part, 0) / rec[whole]:.0f}%" if rec.get(whole) else "-"


def describe(rec):
    """The result in one line."""
    minutes = rec["seconds"] / 60 or 1
    if rec.get("panel_unlabelled", 0) > rec.get("panel_reads", 0) / 2:
        bars = "bar rows unknown (this floor's panel icons are not labelled)"
    else:
        bars = (f"bar rows on {share(rec, 'panel_with_bars', 'panel_reads')} of panel reads, "
                f"{rec.get('bar_pickups', 0) / minutes:.0f} bar pickups/min")
    just = sum(n for ms, n in rec["early_ms"].items() if int(ms) < 100)
    return (f"{rec.get('marked', 0)} of {rec.get('taps', 0)} Transmuter taps marked rocks "
            f"({share(rec, 'marked', 'taps')}); {rec.get('empty', 0)} hit an empty field "
            f"({just} less than 100 ms before the refill), {rec.get('again', 0)} a set already marked, "
            f"{rec.get('missed', 0)} missed; "
            f"of {rec.get('sets', 0)} sets {share(rec, 'sets_marked', 'sets')} got Transmuter marks, "
            f"{share(rec, 'sets_bombed', 'sets')} the auto bomb, {share(rec, 'sets_neither', 'sets')} neither; {bars}")


# ------------------------------------------------------------------ collecting

FILE = "transmute_stats.jsonl"
FLUSH_S = 60.0
MAX_BYTES = 5 * 1024 * 1024      # ~2 weeks of lines; one older file is kept
RETRY_S = 30.0                   # after the stream failed
LOG_S = 300.0


def path():
    import config.settings as s
    return os.path.join(str(s.TEMP_DIR), FILE)


def append(rec, target=None):
    target = target or path()
    os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
    if os.path.exists(target) and os.path.getsize(target) >= MAX_BYTES:
        os.replace(target, target + ".1")
    with open(target, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec) + "\n")


def collect(stream, write, go_on, context=lambda: (None, ""), on_mine=lambda: True, icons=None):
    """Follow `stream` while `go_on()`, writing one record per FLUSH_S, floor
    and tag (`context()`). Frames off the mine are not counted. Returns why it
    ended."""
    tracker, bucket, number = Tracker(), None, 0
    panel_at = context_at = 0.0
    key, here = (None, ""), True

    def flush():
        if bucket is not None and bucket.seconds >= 1:
            write(bucket.record())
    try:
        while go_on():
            got = stream.next(after=number, timeout=0.5)
            if got is None:
                if stream.error:
                    return stream.error
                continue
            last, (number, img, ts) = number, got
            if img is None:
                continue
            if ts - context_at >= 0.5:
                context_at, key, here = ts, context(), on_mine()
            if not here:
                tracker.reset()
                continue
            if bucket is None or key != (bucket.floor, bucket.tag) or ts - bucket.start >= FLUSH_S:
                flush()
                if bucket is not None and key[0] != bucket.floor:
                    tracker.reset()
                bucket = Bucket(*key)
            bucket.frame(ts, number - last - 1 if last else 0)
            for rec in tracker.feed(ts, img):
                bucket.add(rec)
            if ts - panel_at >= PANEL_S:
                panel_at = ts
                bucket.panel(resource_panel.read_panel(img[:PANEL_BOTTOM], icons=icons))
        return "stopped"
    finally:
        flush()


# ------------------------------------------------------------------ in the bot

_thread = None
_stop_evt = threading.Event()


def enabled():
    """TRANSMUTE_STATS ("on" | "off"), read at call time (live key)."""
    import config.settings as s
    return str(getattr(s, "TRANSMUTE_STATS", "off")).strip().lower() == "on"


def _on_mine():
    from core import frames
    frame = frames.latest(max_age=2.0)
    return frame is not None and frame.on_mine


def _context():
    """(floor, pulse setting): transmute_hold's status without its phase."""
    from features import detect_floor, transmute_hold
    return detect_floor.known_floor(), transmute_hold.status().split(":")[0]


def _worker():
    from core import emu_grpc, tapper
    from core.adb_helper import get_active_device
    from core.file_logger import bot_log
    from features import pulse_record       # it reads this module
    recent, logged = [], time.monotonic()
    said = None

    def write(rec):
        nonlocal recent, logged
        append(rec)
        recent.append(rec)
        if time.monotonic() - logged >= LOG_S:
            bot_log(f"[TRANSMUTE_STATS] last {LOG_S / 60:.0f} min: {describe(merge(recent))}", "TXT")
            recent, logged = [], time.monotonic()

    while not _stop_evt.wait(1.0):
        if not enabled():
            said = None
            continue
        if not _on_mine():
            continue
        try:
            # emu_grpc.get_client turns gRPC off for the whole bot when it
            # fails, so a measurement asks only where the bot uses it anyway.
            if tapper.input_method() != "grpc":
                why = "it needs gRPC (INPUT_METHOD grpc)"
            else:
                off_since = None

                def go_on():
                    nonlocal off_since
                    if _stop_evt.is_set() or not enabled():
                        return False
                    if _on_mine():
                        off_since = None
                        return True
                    off_since = off_since or time.monotonic()
                    return time.monotonic() - off_since < 5.0     # a menu: end the subscription
                sink = pulse_record.Sink()          # the pulse's own record, from the same frames
                try:
                    with emu_grpc.get_client(get_active_device()).screenshot_stream(sink.feed) as stream:
                        if said != "on":
                            bot_log(f"[TRANSMUTE_STATS] measuring, to temp/{FILE}", "TXT")
                            said = "on"
                        why = collect(stream, write, go_on, _context, _on_mine)
                finally:
                    sink.close()
                if why == "stopped":
                    continue
        except Exception as exc:
            why = f"{type(exc).__name__}: {exc}"
        if why != said:
            bot_log(f"[TRANSMUTE_STATS] not measuring: {why}", "TXT")
            said = why
        _stop_evt.wait(RETRY_S)


def start():
    """Start the worker (idempotent); it idles while TRANSMUTE_STATS is off."""
    global _thread
    if _thread is not None:
        return
    _stop_evt.clear()
    _thread = threading.Thread(target=_worker, daemon=True, name="transmute-stats")
    _thread.start()
