# features/star_stream.py - rolling star / rainbow tracker (experiment)
"""
Rolling version of the Stars worker's check (STAR_STREAM_MODE, owner
2026-12-05). Instead of a burst of three frames every STAR_CATCHER_INTERVAL_S,
it takes one frame about every PERIOD_S and compares the last three. The
star detector is catcher.star_targets (STAR plus STAR_CORE). PERIOD_S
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
STAR_GAP_S = 0.35      # a frame closer than this to the last star frame (fast rainbow frames) skips the star buffer
# Rainbow hold (owner 2026-12-05, features/action_hold.py): the first rainbow frame
# with the green drone pause visible takes the action lock; frames then follow back
# to back; three rainbow frames in a row queue Grainbow and hand it the lock, the
# first frame without rainbow gives the lock back.
HOLD_OWNER = "star_stream"
HOLD_CONFIRM_MAX_S = 1.5   # not confirmed by then: release
HOLD_RESERVE_S = 3.0       # confirmed: Grainbow must start within this, else release
PAUSE_MODES = ("golden", "rainbow", "grainbow")

_journal_lock = threading.Lock()
_off_mine_ts = 0.0     # capture time of the last stream frame off the mine (menu, popup)


_frame_cond = threading.Condition()
_latest = None          # (img, before, ts) of the newest stream frame (wall clock)


def _publish(img, before, ts):
    """Make the newest frame available to other workers
    (features/transmute_hold.py phase sync, docs/INVERTED_HOLD.md 12)."""
    global _latest
    with _frame_cond:
        _latest = (img, float(before), float(ts))
        _frame_cond.notify_all()


def wait_frame(after_ts, timeout, max_age=None):
    """The newest stream frame that arrived after `after_ts` (wall clock)
    and, with `max_age`, at most that many seconds ago, waiting up to
    `timeout` s for one: (img, before, ts) or None. A frame older than
    max_age (the stream stopped: the bot's pause, a restart, a long
    workflow) is never returned (review PR #12). Read only; the image is
    shared, callers must not draw on it."""
    end = time.time() + max(0.0, timeout)

    def usable():
        if _latest is None or _latest[2] <= after_ts:
            return False
        return max_age is None or time.time() - _latest[2] <= max_age
    with _frame_cond:
        while not usable():
            left = end - time.time()
            if left <= 0:
                return None
            _frame_cond.wait(left)
        return _latest


def off_mine_since(ts):
    """A stream frame captured after `ts` was off the mine (a menu or popup,
    also one opened by hand): features/transmute_hold.py drops its reused
    verified frame then."""
    return _off_mine_ts > float(ts)


def _note_off_mine(ts):
    global _off_mine_ts
    _off_mine_ts = max(_off_mine_ts, float(ts))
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

    def outcome(self):
        """"caught": tapped and not seen in any set after its last tap;
        "missed": still seen after its last tap (it outlived up to MAX_TAPS
        taps); "untapped". A proxy both ways: a star that leaves the field
        right after its last tap is never seen again and counts as caught (so
        the rate is an upper bound), and a catch animation still detected on
        the next set counts as missed."""
        if not self.taps:
            return "untapped"
        return "missed" if self.last_ts > self.last_tap_ts else "caught"

    def summary(self):
        return {"track": self.id, "first_ts": round(self.first_ts, 3), "last_ts": round(self.last_ts, 3),
                "taps": self.taps, "points": self.points, "outcome": self.outcome()}


class _Frame:
    __slots__ = ("img", "before", "ts", "colour")

    def __init__(self, img, before, ts, colour):
        self.img, self.before, self.ts, self.colour = img, before, ts, colour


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
        self.rainbow_run = 0                               # consecutive rainbow frames
        self.rainbow_imgs = collections.deque(maxlen=3)    # the last of them

    def reset(self):
        """Forget the frames (screen left the mine, paused, capture failed);
        returns the tracks that ended."""
        self.frames.clear()
        ended, self.tracks = self.tracks, []
        self.rainbow_on = False
        self.rainbow_run = 0
        self.rainbow_imgs.clear()
        return ended

    def images(self):
        return [f.img for f in self.frames]

    def times(self):
        return [f.ts for f in self.frames]

    def push(self, img, before, ts, now=None, lead=None, gray=None, rainbow=True, stars=True):
        """Add one frame. `rainbow` False skips the rainbow test (no drone
        pause mode set: Grainbow has nothing to do). `stars` False skips the
        star buffer, targets and tracks (the Starburst buff catches stars
        itself; the frame still gives gray, on_mine and the rainbow test).
        Returns a dict:
        on_mine, gray, full (a new three-frame star set was checked), targets
        (detail dicts), taps [(track, target, "first" | "retap")], ended
        (tracks), rainbow_frame (this frame is rainbow), rainbow_run
        (consecutive rainbow frames, any spacing), all_rainbow (rainbow_run
        >= 3), motion (px between the last rainbow frames, only when
        all_rainbow), rainbow ("start" | "end" | None: a change of
        all_rainbow). A frame closer than STAR_GAP_S to the last star frame
        (fast frames during a rainbow hold) is used for the rainbow only."""
        now = time.time() if now is None else now
        out = {"on_mine": True, "gray": gray, "full": False, "targets": [], "taps": [], "ended": [],
               "rainbow_frame": False, "rainbow_run": 0, "all_rainbow": False, "motion": None, "rainbow": None}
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
        out["rainbow_frame"] = bool(rainbow and catcher.rainbow_burst(img)[0])
        if out["rainbow_frame"]:
            self.rainbow_run += 1
            self.rainbow_imgs.append(img)
        else:
            self.rainbow_run = 0
            self.rainbow_imgs.clear()
        out["rainbow_run"] = self.rainbow_run
        out["all_rainbow"] = self.rainbow_run >= 3
        if out["all_rainbow"]:
            out["motion"] = catcher.field_motion(list(self.rainbow_imgs))
        if out["all_rainbow"] != self.rainbow_on:
            self.rainbow_on = out["all_rainbow"]
            out["rainbow"] = "start" if self.rainbow_on else "end"
        if not stars:
            self.frames.clear()
            out["ended"], self.tracks = self.tracks, []
            return out
        if self.frames and ts - self.frames[-1].ts < STAR_GAP_S:
            return out
        self.frames.append(_Frame(img, before, ts, catcher._colour_mask(img, self.spec)))
        if len(self.frames) < 3:
            return out
        out["full"] = True
        frames = list(self.frames)
        imgs, times = [f.img for f in frames], [f.ts for f in frames]
        lead = catcher.lead_s() + max(0.0, now - ts) if lead is None else lead
        if self.spec is catcher.STAR:   # plus the core-colour pass (catcher.STAR_CORE)
            targets = catcher.star_targets(imgs, lead=lead, exclude=self.exclude, times=times,
                                           colours=[f.colour for f in frames], detail=True)
        else:
            blobs = catcher.frame_blobs(imgs, self.spec, colours=[f.colour for f in frames])
            targets = catcher.moving_targets(imgs, self.spec, lead=lead, exclude=self.exclude, times=times,
                                             blobs=blobs, detail=True)
        if self.spec is catcher.STAR:   # owner 2026-12-06: super stars are tapped too
            targets = targets + catcher.super_targets(imgs, lead=lead, exclude=self.exclude, times=times,
                                                      detail=True)
        out["targets"] = targets
        out["taps"] = self._track(ts, targets)
        out["ended"] = self._expire(ts)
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

CATCH_SUMMARY_S = 300.0   # the catch-outcome summary line, every 5 minutes
_catch_counts = collections.Counter()
_catch_summary_ts = 0.0


def _end_tracks(ended, live, natural=True):
    """Log ended tracks. `natural`: they ended by not being seen (caught or
    gone); a reset (off the mine, no frame, blocked) cuts them, and a cut
    track has no outcome."""
    global _catch_summary_ts
    for tr in ended:
        outcome = tr.outcome() if natural else ("cut" if tr.taps else "untapped")
        if not live:
            record({"src": "stream", "kind": "track_end", **tr.summary(), "outcome": outcome})
        if live and tr.taps:
            _catch_counts[outcome] += 1
            if outcome == "caught" and tr.taps == 1:
                _catch_counts["first_tap"] += 1
        bot_log(f"[STREAM] track {tr.id} ended: {len(tr.points)} sets over "
                f"{tr.last_ts - tr.first_ts:.1f}s, {tr.taps} tap(s), {outcome}"
                f"{'' if live else ' (shadow)'}", "TXT")
    now = time.time()
    if not _catch_summary_ts:
        _catch_summary_ts = now
    elif now - _catch_summary_ts >= CATCH_SUMMARY_S and _catch_counts:
        c = _catch_counts
        judged = c["caught"] + c["missed"]
        rate = f"{100.0 * c['caught'] / judged:.0f}%" if judged else "n/a"
        bot_log(f"[STREAM] catches ({(now - _catch_summary_ts) / 60:.0f} min): {judged} tapped tracks judged, "
                f"{c['caught']} caught ({c['first_tap']} on the first tap), {c['missed']} missed, "
                f"{c['cut']} cut; catch rate {rate}; lead {catcher.lead_s() * 1000:.0f} ms", "TXT")
        c.clear()
        _catch_summary_ts = now


def _status(text):
    state.star_catcher_status = text
    state.star_catcher_last_check_ts = time.time()


class _Host:
    """Worker state between steps (one per thread; tests make their own)."""

    def __init__(self, live):
        self.live = live
        self.stream = Stream()
        self.last_tick = 0.0
        self.hold = None     # {"since", "phase": "confirming" | "reserved", "locked", "mode"}
        self.audits = []     # taps awaiting the next frame (see _audit_tap)



# Star taps (owner 2026-12-15): skipped only when another input went out
# this long before the triggering frame's capture or later. gRPC touch to
# pixel is ~63 ms (saturn 2026-12-13). The burst worker's STAR_CATCHER_SETTLE_S
# (0.6 s before the oldest of three frames) suppressed about one tap in seven
# while workflows ran, and left 31 of 686 stars untapped in 4.5 h.
TAP_SETTLE_S = 0.1

AUDIT_MIN_AFTER_S = 0.15     # the check frame is the first one this long after the tap returned
AUDIT_MAX_AFTER_S = 3.0      # a pending audit older than this is closed without a check frame
AUDIT_NEAR_PX = 50           # a star this close to where the tapped star would be now is "still there"
# Only a star-sized blob counts (catcher.STAR comment: stars 2800-6600 px with
# 1000+ px of core hue). With the STAR mask's own 400 px / no-core floor, the
# yellow particles of a caught star read as "STILL there" in 282 of 728 checks
# (saturn 2026-12-15 10:09-14:42; the counters showed the catches).
AUDIT_MIN_AREA = 2800
AUDIT_MIN_CORE = 1000
AUDIT_MAX_PENDING = 6
AUDIT_KEEP_FILES = 2000      # newest tap_* files kept (owner 2026-12-15); two per audited tap


def _mark(img, x, y, colour):
    out = img.copy()
    cv2.circle(out, (int(x), int(y)), 22, colour, 2)
    cv2.circle(out, (int(x), int(y)), 2, colour, -1)
    return out


def _audit_tap(host, track, target, kind, img, ts, t_call, t_done, result):
    """Owner 2026-12-15: log how long after the triggering frame the tap
    landed, and keep the frame. The next frame later answers whether a star is
    still at the tapped point (`_audit_check`), because repeated taps on one
    spot in seconds looked like misses or a false detection."""
    x, y = int(target["x"]), int(target["y"])
    trig = _mark(img, x, y, (0, 0, 255))
    bot_log(f"[CATCH] tap {result} at ({x}, {y}) track {track.id} ({kind}): frame captured {ts:.3f}, "
            f"tap sent +{t_call - ts:.3f}s, returned +{t_done - ts:.3f}s after the frame "
            f"(the call took {t_done - t_call:.3f}s)", "TXT")
    if result != "tapped":
        return
    # Where the star was in the triggering frame and how it moves: the check
    # looks for it further along its path, not at the tapped point (another
    # star or a rock swap near the tap is not the tapped star).
    vx, vy = float(target.get("vx", 0.0)), float(target.get("vy", 0.0))
    px, py = float(target.get("px", x)), float(target.get("py", y))
    host.audits.append({"x": x, "y": y, "px": px, "py": py, "vx": vx, "vy": vy, "track": track.id,
                        "kind": kind, "frame_ts": ts, "t_done": t_done, "trigger": trig})
    del host.audits[:-AUDIT_MAX_PENDING]


def _audit_check(host, img, ts):
    """Answer the pending audits from this frame: is a star blob still near
    the tapped point? Saves the marked trigger and check frames."""
    if not host.audits:
        return
    keep = []
    blobs = None
    for a in host.audits:
        age = ts - a["t_done"]
        if age < AUDIT_MIN_AFTER_S:
            keep.append(a)
            continue
        if age > AUDIT_MAX_AFTER_S:
            bot_log(f"[CATCH] tap check at ({a['x']}, {a['y']}) track {a['track']}: no frame "
                    f"{AUDIT_MIN_AFTER_S}-{AUDIT_MAX_AFTER_S}s after the tap (age {age:.1f}s)", "TXT")
            continue
        if blobs is None:
            try:
                blobs = [(b[0], b[1]) for b in catcher._blob_list(img, catcher.STAR)
                         if b[2] >= AUDIT_MIN_AREA and b[4] >= AUDIT_MIN_CORE
                         and not any(r[0] <= b[0] <= r[2] and r[1] <= b[1] <= r[3] for r in catcher.STAR_EXCLUDE)]
            except Exception:
                blobs = []
        dt = ts - a["frame_ts"]
        ex, ey = a["px"] + a["vx"] * dt, a["py"] + a["vy"] * dt    # the star now, had it not been caught
        near = min(blobs, key=lambda b: (b[0] - ex) ** 2 + (b[1] - ey) ** 2, default=None)
        dist = None if near is None else ((near[0] - ex) ** 2 + (near[1] - ey) ** 2) ** 0.5
        still = dist is not None and dist <= AUDIT_NEAR_PX
        after = _mark(img, near[0], near[1], (0, 255, 0)) if still else _mark(img, ex, ey, (255, 0, 0))
        name = catcher._save_set("tap_", [a["trigger"], after], keep=AUDIT_KEEP_FILES)
        bot_log(f"[CATCH] tap check at ({a['x']}, {a['y']}) track {a['track']}: "
                + (f"a star is STILL there ({dist:.0f}px from its path at ({near[0]:.0f}, {near[1]:.0f}))" if still
                   else ("star gone" + (f" (nearest star {dist:.0f}px from its path)" if dist is not None
                                        else " (no star-sized blob)")))
                + f", expected at ({ex:.0f}, {ey:.0f}) moving ({a['vx']:.0f}, {a['vy']:.0f}) px/s, "
                f"{age:.2f}s after the tap -> saved temp/catch_debug/{name}_0/1.png", "TXT")
    host.audits = keep


def _hold_event(host, kind, **info):
    """Log a hold step; shadow mode also journals it (no lock is taken there)."""
    h = host.hold or {}
    after = round(time.time() - h.get("since", time.time()), 3)
    text = ", ".join(f"{k} {v}" for k, v in info.items())
    bot_log(f"[{'STREAM' if host.live else 'SHADOW'}] rainbow hold {kind.split('_', 1)[1]} after {after:.2f}s"
            + (f" ({text})" if text else "") + ("" if host.live else " (shadow: no lock)"), "TXT")
    if not host.live:
        record({"src": "stream", "kind": kind, "after_s": after, **info})


def _hold_end(host, why):
    """Give the lock back (if this hold took it) and forget the hold."""
    from features import action_hold
    if host.hold is None:
        return
    if host.hold["phase"] == "confirming":
        _hold_event(host, "hold_release", why=why)
    if host.hold.get("locked"):
        action_hold.release(HOLD_OWNER, why)
    host.hold = None


def _hold_step(host, r, img):
    """The rainbow hold after a pushed frame. Returns True when the next
    frame should follow at once (a hold is waiting for confirmation)."""
    from features import action_hold, drone_pause
    from features import star_catcher as sc
    now = time.time()
    action_hold.expire()                       # never stale, whatever happens here
    h = host.hold
    if h is not None and h["phase"] == "reserved":
        if action_hold.holder() == HOLD_OWNER:
            return False                       # Grainbow has not started yet
        host.hold = None                       # taken over, or expired
        h = None
    if h is None:
        if not (r["rainbow_frame"] and r["rainbow_run"] == 1):
            return False                       # only a rainbow's first frame starts a hold
        mode, _dist = drone_pause.classify(img)
        if mode not in PAUSE_MODES:
            return False                       # the green pause must be visible on this frame
        locked = bool(host.live and action_hold.try_hold(HOLD_OWNER, HOLD_CONFIRM_MAX_S + 0.5))
        host.hold = h = {"since": now, "phase": "confirming", "locked": locked, "mode": mode}
        _hold_event(host, "hold_start", mode=mode, lock="taken" if locked else "busy or shadow")
        return True
    if not r["rainbow_frame"]:
        _hold_end(host, "ruled out: a frame without rainbow" if r["on_mine"] else "ruled out: left the mine")
        return False
    if r["rainbow"] == "start":                # the third rainbow frame in a row
        if not host.live:
            _hold_event(host, "hold_confirm", motion=r["motion"])
            host.hold = None
            return False
        queued = sc._grainbow(f"rainbow floor (stream: {r['rainbow_run']} frames in "
                              f"{now - h['since']:.2f}s, motion {r['motion']} px), pause mode {h['mode']}", force=True)
        _hold_event(host, "hold_confirm", grainbow="queued" if queued else "not queued")
        if queued and h["locked"] and action_hold.reserve(HOLD_OWNER, "grainbow_fire", HOLD_RESERVE_S):
            h["phase"] = "reserved"
            return False
        _hold_end(host, "Grainbow not queued")
        return False
    if now - h["since"] > HOLD_CONFIRM_MAX_S:
        _hold_end(host, f"not confirmed in {HOLD_CONFIRM_MAX_S:.1f}s")
        return False
    return True


def step(host, screen=None, tap=None):
    """One frame. Returns seconds to wait before the next one. `screen` and
    `tap` are injectable for tests: screen() -> (img, before, ts), tap(x, y,
    since) -> "tapped" | "skipped" | "failed"."""
    from features import drone_pause, watchers
    from features import star_catcher as sc
    stream, live = host.stream, host.live
    interval = float(getattr(s, "STAR_CATCHER_INTERVAL_S", 2.0))
    reason = sc._blocked()
    if reason:
        _hold_end(host, reason)
        _end_tracks(stream.reset(), live, natural=False)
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
    if img is not None:
        _publish(img, before, ts)
    if img is None:
        _hold_end(host, "no screenshot")
        _end_tracks(stream.reset(), live, natural=False)
        if live:
            _status("no screenshot")
        return interval
    # Rainbows only matter while a drone pause mode is set (Grainbow's business).
    # Owner 2026-12-18: the Starburst drone buff catches stars itself, so the
    # star logic is skipped while it runs; the frame still feeds the floor and
    # level readers, the rainbow check and the watchers.
    from features import buff_zone
    skip_stars = buff_zone.skip_stars()
    r = stream.push(img, before, ts, rainbow=drone_pause._last_mode in PAUSE_MODES, stars=not skip_stars)
    on_mine = r.get("on_mine", True)
    if not on_mine:
        _note_off_mine(before)
    try:
        from features import detect_floor
        detect_floor.offer_frame(img, ts, on_mine=r.get("on_mine"))
    except Exception:
        pass
    if r.get("on_mine", True):
        from features import floors
        floors.offer_hud_frame(img, ts)     # sign rotation on the parked floor (never raises)
    if live and on_mine:
        # Star code runs on mine frames only; off the mine a pending tap
        # check waits for the next mine frame (or expires after AUDIT_MAX_AFTER_S).
        try:
            _audit_check(host, img, ts)
        except Exception as exc:
            bot_log(f"[CATCH] tap check error: {type(exc).__name__}: {exc}", "FULL")
    _end_tracks(r["ended"], live, natural=r.get("on_mine", True))   # off the mine: a reset (cut)
    fast = _hold_step(host, r, img)
    if r["rainbow"] and not live:
        _record_rainbow(stream, r)
    if live and r["full"]:
        catcher._remember(stream.images(), stream.times())
    if live and (r["full"] or not r["on_mine"] or skip_stars) and time.time() - host.last_tick >= interval:
        # The watchers keep the Stars worker's cadence and read catcher._last.
        host.last_tick = time.time()
        sc.register_watchers()
        watchers.tick(img, r["gray"], on_mine=r["on_mine"])
    elif live and r["on_mine"]:
        # Buff zone edges (docs/BUFF_ZONE_DETECTOR.md) look at every frame.
        sc.register_watchers()
        watchers.tick(img, r["gray"], on_mine=True, fast_only=True)
    if not r["on_mine"]:
        # Off the mine (menus, the Event screen, popups) the stream keeps its
        # frame period: the frames still feed the floor banner reader (about
        # 1 s on screen, also top-left over menus) and the watchers; only the
        # star code above is skipped (owner 2026-12-15, a step towards one
        # watcher loop that shares its frames).
        if live:
            _status("not on the mine")
        return max(0.0, PERIOD_S - (time.time() - before))
    for track, target, kind in r["taps"]:
        if target.get("kind") == "super" and kind == "first":
            name = catcher._save_set("superstar_", stream.images())
            bot_log(f"[CATCH] super star at ({target['x']}, {target['y']}) track {track.id} "
                    f"-> saved temp/catch_debug/{name}_*.png", "TXT")
        if live:
            if sc._blocked():
                break
            # Owner 2026-12-15: workflows do not suppress star taps; the tap
            # interleaves with their touches on the input gate. It is skipped
            # only when another input went out from TAP_SETTLE_S before this
            # frame on (the frame may not show its effect yet); this frame
            # showed the mine.
            t_call = time.time()
            if tap is None:
                tapped, skipped = sc._tap([(target["x"], target["y"])], before, TAP_SETTLE_S)
                ok = tapped > 0
                result = "tapped" if ok else ("skipped" if skipped else "failed")
            else:
                result = tap(target["x"], target["y"], before)
                ok = result == "tapped"
            _audit_tap(host, track, target, kind, img, ts, t_call, time.time(), result)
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
        _status("rainbow hold" if host.hold else
                "Starburst buff: stars skipped" if skip_stars else
                "caught" if any(t.last_tap_ts >= ts for t, _x, _k in r["taps"]) else
                ("watching" if r["full"] else "filling"))
    if fast:
        return 0.0
    return max(0.0, PERIOD_S - (time.time() - before))


def _record_rainbow(stream, r):
    from features import drone_pause
    if r["rainbow"] == "start":
        ev = record({"src": "stream", "kind": "rainbow_start", "motion": r["motion"],
                     "drone_mode": drone_pause._last_mode},
                    frames=list(stream.rainbow_imgs))
        bot_log(f"[SHADOW] stream rainbow start (motion {r['motion']} px, pause mode {drone_pause._last_mode}) "
                f"-> temp/shadow/{ev.get('shot', '')}", "TXT")
    else:
        record({"src": "stream", "kind": "rainbow_end"} if r["on_mine"] else
               {"src": "stream", "kind": "rainbow_end", "reason": "left the mine"})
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
            try:
                _hold_end(host, "stream error")
            except Exception:
                from features import action_hold
                action_hold.release(HOLD_OWNER, "stream error")
            _end_tracks(host.stream.reset(), live, natural=False)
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
