# features/star_stream.py - rolling star / rainbow tracker (experiment)
"""
Rolling version of the Stars worker's check (STAR_STREAM_MODE, owner
2026-12-05). Instead of a burst of three frames every STAR_CATCHER_INTERVAL_S,
it takes one frame about every PERIOD_S and compares the last three. The
star detector is unchanged (catcher.moving_targets on catcher.STAR). PERIOD_S
keeps the spacing the detector was tuned on (tests/data/stars: frames
0.41-0.48 s apart). Each frame's colour mask and rainbow test run once, when
the frame arrives. Only the blobs are rebuilt for each set of three, because
static_drop removes the pixels shared by those three frames.

Measured 2026-12-05 (saturn): pairing two frames at this spacing finds every
labelled star when the static mask still comes from three frames. The third
frame's constant-velocity fit is the redundancy: drop one other guard and
the two-frame version gains false hits. Doubling the spacing (0.86 s) lost
8 of 43 stars.

Successive sets see the same star, so detections are grouped into Tracks.
The first detection of a track is a tap; a track still seen RETAP_S after
its last tap is tapped again (the tap missed), at most MAX_TAPS times.

Modes:
  off     not running (the Stars worker's bursts only);
  shadow  runs beside the Stars worker and never taps: every tap it would
          send, every rainbow start/end and every burst detection of the
          Stars worker go to temp/shadow/stars.jsonl with screenshots
          (tools/shadow_compare.py matches them);
  on      replaces the bursts: taps through core.tapper.passive_tap (the
          same settle rule), hosts the watchers every
          STAR_CATCHER_INTERVAL_S and runs the Grainbow check on every set.
Never takes the action lock, like the Stars worker.
"""
import collections
import json
import threading
import time

import cv2

import config.app_state as state
import config.settings as s
from core.file_logger import bot_log
from features import catcher

MODES = ("off", "shadow", "on")
PERIOD_S = 0.43        # frame period: the labelled sets' spacing (see above)
TRACK_MATCH_PX = 90.0  # a detection within this of a track's predicted position continues it
TRACK_GAP_S = 1.5      # a track not seen this long has ended (caught, or left the field)
RETAP_S = 0.9          # a tapped star still seen this long after the tap is tapped again
MAX_TAPS = 3           # taps per track
SHOT_KEEP = 200        # newest saved events per kind in temp/shadow
SLOT = "star_stream_scr"

_journal_lock = threading.Lock()
_thread = None
_stop_evt = threading.Event()


def mode() -> str:
    m = str(getattr(s, "STAR_STREAM_MODE", "off"))
    return m if m in MODES else "off"


class Track:
    """One star seen in successive sets (frame-2 positions over time)."""

    def __init__(self, tid, ts, target):
        self.id = tid
        self.first_ts = ts
        self.points = []
        self.taps = 0
        self.last_tap_ts = 0.0
        self.add(ts, target)

    def add(self, ts, target):
        self.last_ts = ts
        self.points.append((round(ts, 3), round(target["px"]), round(target["py"])))
        self.vx, self.vy = target["vx"], target["vy"]

    def predict(self, ts):
        t0, x, y = self.points[-1]
        return x + self.vx * (ts - t0), y + self.vy * (ts - t0)

    def summary(self):
        return {"track": self.id, "first_ts": round(self.first_ts, 3), "last_ts": round(self.last_ts, 3),
                "taps": self.taps, "points": self.points}


class _Frame:
    __slots__ = ("img", "before", "ts", "colour", "rainbow")

    def __init__(self, img, before, ts, colour, rainbow):
        self.img, self.before, self.ts, self.colour, self.rainbow = img, before, ts, colour, rainbow


class Stream:
    """The rolling buffer and the star tracks. push() one frame at a time.

    check_mine=False skips the mine-HUD test (labelled sets, synthetic
    frames); the live worker always tests it."""

    def __init__(self, spec=None, exclude=None, check_mine=True):
        self.spec = spec or catcher.STAR
        self.exclude = catcher.STAR_EXCLUDE if exclude is None else exclude
        self.check_mine = check_mine
        self.frames = collections.deque(maxlen=3)
        self.tracks = []
        self.next_id = 1
        self.rainbow_on = False

    def reset(self):
        """Forget the frames (screen left the mine, paused, capture failed);
        returns the tracks that ended."""
        self.frames.clear()
        ended, self.tracks = self.tracks, []
        self.rainbow_on = False
        return ended

    def images(self):
        return [f.img for f in self.frames]

    def times(self):
        return [f.ts for f in self.frames]

    def since(self):
        """Time just before the oldest frame of the set was captured: input
        after it may have changed what the set shows (passive_tap rule)."""
        return self.frames[0].before if self.frames else time.time()

    def push(self, img, before, ts, now=None, lead=None, gray=None):
        """Add one frame. Returns a dict:
        on_mine, gray, full (three frames on the mine), targets (detail
        dicts), taps [(track, target, "first" | "retap")], ended (tracks),
        all_rainbow, motion (px, only when all_rainbow), rainbow ("start" |
        "end" | None: a change of the all-rainbow state)."""
        now = time.time() if now is None else now
        out = {"on_mine": True, "gray": gray, "full": False, "targets": [], "taps": [], "ended": [],
               "all_rainbow": False, "motion": None, "rainbow": None}
        if self.check_mine:
            if out["gray"] is None:
                out["gray"] = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            from features import floors
            if not floors.on_mine(out["gray"]):
                out["on_mine"] = False
                was_rainbow = self.rainbow_on
                out["ended"] = self.reset()
                out["rainbow"] = "end" if was_rainbow else None
                return out
        self.frames.append(_Frame(img, before, ts, catcher._colour_mask(img, self.spec), catcher.rainbow_burst(img)))
        if len(self.frames) < 3:
            return out
        out["full"] = True
        frames = list(self.frames)
        imgs, times = [f.img for f in frames], [f.ts for f in frames]
        blobs = catcher.frame_blobs(imgs, self.spec, colours=[f.colour for f in frames])
        lead = catcher.LEAD + max(0.0, now - ts) if lead is None else lead
        targets = catcher.moving_targets(imgs, self.spec, lead=lead, exclude=self.exclude, times=times,
                                         blobs=blobs, detail=True)
        out["targets"] = targets
        out["taps"] = self._track(ts, targets)
        out["ended"] = self._expire(ts)
        out["all_rainbow"] = all(f.rainbow[0] for f in frames)
        if out["all_rainbow"]:
            out["motion"] = catcher.field_motion(imgs)
        if out["all_rainbow"] != self.rainbow_on:
            self.rainbow_on = out["all_rainbow"]
            out["rainbow"] = "start" if self.rainbow_on else "end"
        return out

    def _track(self, ts, targets):
        taps = []
        free = list(self.tracks)
        for t in targets:
            best, best_d = None, TRACK_MATCH_PX
            for tr in free:
                px, py = tr.predict(ts)
                d = ((px - t["px"]) ** 2 + (py - t["py"]) ** 2) ** 0.5
                if d <= best_d:
                    best, best_d = tr, d
            if best is None:
                best = Track(self.next_id, ts, t)
                self.next_id += 1
                self.tracks.append(best)
            else:
                free.remove(best)
                best.add(ts, t)
            if best.taps == 0:
                taps.append((best, t, "first"))
            elif best.taps < MAX_TAPS and ts - best.last_tap_ts >= RETAP_S:
                taps.append((best, t, "retap"))
        return taps

    def _expire(self, ts):
        ended = [tr for tr in self.tracks if ts - tr.last_ts > TRACK_GAP_S]
        self.tracks = [tr for tr in self.tracks if tr not in ended]
        return ended

    @staticmethod
    def tapped(track, ts):
        """Count a tap (sent, or in shadow mode: would have been sent)."""
        track.taps += 1
        track.last_tap_ts = ts


# --- Shadow journal -----------------------------------------------------------------

def shadow_dir():
    return s.TEMP_DIR / "shadow"


def _save_shot(prefix, frames, marks):
    """Three frames as PNG plus the newest one annotated (JPEG); keeps the
    newest SHOT_KEEP sets of this prefix. Returns the set name or ""."""
    try:
        out = shadow_dir()
        out.mkdir(parents=True, exist_ok=True)
        now = time.time()
        name = f"{prefix}_{time.strftime('%Y%m%d_%H%M%S', time.localtime(now))}_{int(now * 1000) % 1000:03d}"
        for i, img in enumerate(frames):
            cv2.imwrite(str(out / f"{name}_{i}.png"), img)
        mark = frames[-1].copy()
        for x, y, label, colour in marks:
            cv2.circle(mark, (int(x), int(y)), 34, colour, 3)
            cv2.putText(mark, label, (int(x) + 38, int(y) + 8), cv2.FONT_HERSHEY_SIMPLEX, 0.8, colour, 2)
        cv2.imwrite(str(out / f"{name}_mark.jpg"), mark, [cv2.IMWRITE_JPEG_QUALITY, 88])
        sets = sorted(out.glob(f"{prefix}_2*_mark.jpg"))
        for old in sets[:-SHOT_KEEP]:
            base = str(old)[:-len("_mark.jpg")]
            for suffix in ("_0.png", "_1.png", "_2.png", "_mark.jpg"):
                try:
                    (out / (base + suffix)).unlink()
                except OSError:
                    pass
        return name
    except (OSError, cv2.error):
        return ""


def record(event, frames=None, marks=()):
    """Append one event (dict with "src" and "kind") to
    temp/shadow/stars.jsonl; with frames, save a screenshot set first and
    put its name in "shot". Returns the event."""
    event = dict(event)
    event.setdefault("t", round(time.time(), 3))
    if frames:
        event["shot"] = _save_shot(f"{event['src']}_{event['kind']}", frames, marks)
    try:
        shadow_dir().mkdir(parents=True, exist_ok=True)
        with _journal_lock, open(shadow_dir() / "stars.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, separators=(",", ":")) + "\n")
    except OSError as exc:
        bot_log(f"[SHADOW] journal write error: {exc}", "FULL")
    return event


AIM_COLOUR, POS_COLOUR = (0, 0, 255), (0, 255, 255)   # BGR: red aim point, yellow frame position


def _target_marks(targets, label):
    marks = []
    for t in targets:
        marks.append((t["x"], t["y"], label, AIM_COLOUR))
        marks.append((t["px"], t["py"], "", POS_COLOUR))
    return marks


def _target_info(t):
    return {k: (round(v, 1) if isinstance(v, float) else v) for k, v in t.items()}


_burst_rainbow_ts = 0.0
BURST_RAINBOW_SHOT_GAP_S = 10.0   # a screenshot for the first Grainbow hit after this long without one


def record_burst(status):
    """Shadow mode: journal the Stars worker's last burst when it found
    targets (status: what check_once returns). Positions come from re-running
    the detector on the same frames with detail (aim lead 0)."""
    if catcher._last is None:
        return
    frames, stamps = catcher._last
    targets = catcher.moving_targets(frames, catcher.STAR, lead=0.0, exclude=catcher.STAR_EXCLUDE,
                                     times=stamps, detail=True)
    if not targets:
        return
    ev = record({"src": "burst", "kind": "detect", "t": round(stamps[-1], 3), "status": status,
                 "targets": [_target_info(t) for t in targets]},
                frames=frames, marks=_target_marks(targets, "burst"))
    bot_log(f"[SHADOW] burst detected {[(int(t['px']), int(t['py'])) for t in targets]} ({status}) "
            f"-> temp/shadow/{ev.get('shot', '')}", "TXT")


def record_burst_grainbow(reason):
    """Shadow mode: journal a Grainbow hit of the Stars worker (screenshot at
    most once per BURST_RAINBOW_SHOT_GAP_S)."""
    global _burst_rainbow_ts
    if catcher._last is None:
        return
    frames, stamps = catcher._last
    shot = time.time() - _burst_rainbow_ts >= BURST_RAINBOW_SHOT_GAP_S
    _burst_rainbow_ts = time.time()
    record({"src": "burst", "kind": "grainbow", "t": round(stamps[-1], 3), "reason": str(reason)},
           frames=frames if shot else None)


# --- Worker ---------------------------------------------------------------------------

def _end_tracks(ended, live):
    for tr in ended:
        if not live:
            record({"src": "stream", "kind": "track_end", **tr.summary()})
        bot_log(f"[STREAM] track {tr.id} ended: {len(tr.points)} sets over "
                f"{tr.last_ts - tr.first_ts:.1f}s, {tr.taps} tap(s){'' if live else ' (shadow)'}", "FULL")


def _status(text):
    state.star_catcher_status = text
    state.star_catcher_last_check_ts = time.time()


class _Host:
    """Worker state between steps (one per thread; tests make their own)."""

    def __init__(self, live):
        self.live = live
        self.stream = Stream()
        self.last_tick = 0.0


def step(host, screen=None, tap=None):
    """One frame. Returns seconds to wait before the next one. `screen` and
    `tap` are injectable for tests: screen() -> (img, before, ts), tap(x, y,
    since) -> "tapped" | "skipped" | "failed"."""
    from features import star_catcher as sc
    from features import watchers
    stream, live = host.stream, host.live
    interval = float(getattr(s, "STAR_CATCHER_INTERVAL_S", 2.0))
    reason = sc._blocked()
    if reason:
        _end_tracks(stream.reset(), live)
        if live:
            _status(reason)
        return interval
    if screen is None:
        from core.screen_cache import get_screen
        before = time.time()
        img, _w, _h = get_screen(SLOT, max_age=0.0, force=True, color=True)
        ts = time.time()
    else:
        img, before, ts = screen()
    if img is None:
        _end_tracks(stream.reset(), live)
        if live:
            _status("no screenshot")
        return interval
    r = stream.push(img, before, ts)
    _end_tracks(r["ended"], live)
    if r["full"]:
        if live:
            catcher._remember(stream.images(), stream.times())
        if r["rainbow"] and not live:
            _record_rainbow(stream, r)
    elif r["rainbow"] == "end" and not live:
        record({"src": "stream", "kind": "rainbow_end", "reason": "left the mine"})
    if live and (r["full"] or not r["on_mine"]) and time.time() - host.last_tick >= interval:
        # The watchers keep the Stars worker's cadence and read catcher._last.
        host.last_tick = time.time()
        sc.register_watchers()
        watchers.tick(img, r["gray"], on_mine=r["on_mine"])
    elif live and r["full"] and r["all_rainbow"]:
        sc.grainbow_check()        # every set, not only every interval: rainbow reacts within ~1 s
    if not r["on_mine"]:
        if live:
            _status("not on the mine")
        return interval
    for track, target, kind in r["taps"]:
        if live:
            if sc._blocked():
                break
            settle = float(getattr(s, "STAR_CATCHER_SETTLE_S", 0.6))
            if tap is None:
                tapped, _skipped = sc._tap([(target["x"], target["y"])], stream.since(), settle)
                ok = tapped > 0
            else:
                ok = tap(target["x"], target["y"], stream.since()) == "tapped"
            if ok:
                stream.tapped(track, time.time())
        else:
            stream.tapped(track, ts)
            ev = record({"src": "stream", "kind": "tap", "t": round(ts, 3), "track": track.id, "tap": kind,
                         **_target_info(target)},
                        frames=stream.images(), marks=_target_marks([target], f"T{track.id} {kind}"))
            bot_log(f"[SHADOW] stream would tap ({target['x']}, {target['y']}) track {track.id} ({kind}) "
                    f"-> temp/shadow/{ev.get('shot', '')}", "TXT")
    if live:
        _status("caught" if any(t.last_tap_ts >= ts for t, _x, _k in r["taps"]) else
                ("watching" if r["full"] else "filling"))
    return max(0.0, PERIOD_S - (time.time() - before))


def _record_rainbow(stream, r):
    from features import drone_pause
    if r["rainbow"] == "start":
        ev = record({"src": "stream", "kind": "rainbow_start", "motion": r["motion"],
                     "drone_mode": drone_pause._last_mode},
                    frames=stream.images())
        bot_log(f"[SHADOW] stream rainbow start (motion {r['motion']} px, pause mode {drone_pause._last_mode}) "
                f"-> temp/shadow/{ev.get('shot', '')}", "TXT")
    else:
        record({"src": "stream", "kind": "rainbow_end"})
        bot_log("[SHADOW] stream rainbow end", "TXT")


def _worker(live):
    bot_log(f"[STREAM] worker started ({'live: taps' if live else 'shadow: no taps'})", "TXT")
    host = _Host(live)
    _stop_evt.wait(5.0)
    while not _stop_evt.is_set():
        try:
            wait = step(host)
        except Exception as exc:
            bot_log(f"[STREAM] error: {type(exc).__name__}: {exc}", "FULL")
            _end_tracks(host.stream.reset(), live)
            wait = float(getattr(s, "STAR_CATCHER_INTERVAL_S", 2.0))
        _stop_evt.wait(wait)


def start(live):
    """Start the stream worker (idempotent)."""
    global _thread
    if _thread is not None:
        return
    _stop_evt.clear()
    _thread = threading.Thread(target=_worker, args=(live,), daemon=True, name="star-stream-worker")
    _thread.start()
