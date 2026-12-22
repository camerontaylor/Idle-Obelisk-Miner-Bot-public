# features/stars.py - rolling star / rainbow tracker on the watch loop's frames
"""
The Stars feature (owner 2026-12-05, live since the frame loop): one frame
about every 0.43 s (features/watch_loop.py publishes it in core/frames.py)
and the last three are compared. The star detector is catcher.star_targets
(STAR plus STAR_CORE). The frame period keeps the spacing the detector was tuned on
(tests/data/stars: frames 0.41-0.48 s apart). Each frame's colour mask and
rainbow test run once, when the frame arrives. Only the blobs are rebuilt for
each set of three, because static_drop removes the pixels shared by those
three frames.

Measured 2026-12-05 (saturn): pairing two frames at this spacing finds every
labelled star when the static mask still comes from three frames. The third
frame's constant-velocity fit is the redundancy: drop one other guard and
the two-frame version gains false hits. Doubling the spacing (0.86 s) lost
8 of 43 stars.

Successive sets see the same star, so detections are grouped into Tracks.
The first detection of a track is a tap; a track still seen RETAP_S after
its last tap is tapped again (the tap missed), at most MAX_TAPS times.

Taps go through core.tapper.passive_tap (the settle rule TAP_SETTLE_S against
the triggering frame's capture start) and never take the action lock. The
module is the watch loop's one consumer (`on_frame`): today's step after the
loop's capture (push, floor offers, tap checks, hold, watchers.tick, taps).
The watchers still keep the Stars cadence (STAR_CATCHER_INTERVAL_S) until
the watch list takes over.
"""
import collections
import time

import cv2

import config.app_state as state
import config.settings as s
from core.file_logger import bot_log
from core.tapper import passive_tap
from features import catcher

FRAME_GAP_S = 1.0      # a frame this much later resets the buffer and ends a hold
TRACK_MATCH_PX = 90.0  # a detection within this of a track's predicted position continues it
TRACK_GAP_S = 1.5      # a track not seen this long has ended (caught, or left the field)
RETAP_S = 0.9          # a tapped star still seen this long after the tap is tapped again
MAX_TAPS = 3           # taps per track
STAR_GAP_S = 0.35      # a frame closer than this to the last star frame (fast rainbow frames) skips the star buffer
# Rainbow hold (owner 2026-12-05, features/action_hold.py): the first rainbow frame
# with the green drone pause visible takes the action lock; frames then follow back
# to back; three rainbow frames in a row queue Grainbow and hand it the lock, the
# first frame without rainbow gives the lock back.
HOLD_OWNER = "star_stream"
HOLD_CONFIRM_MAX_S = 1.5   # not confirmed by then: release
HOLD_RESERVE_S = 3.0       # confirmed: Grainbow must start within this, else release
PAUSE_MODES = ("golden", "rainbow", "grainbow")

# Star taps (owner 2026-12-15): skipped only when another input went out
# this long before the triggering frame's capture or later. gRPC touch to
# pixel is ~63 ms (saturn 2026-12-13). The old burst worker's
# STAR_CATCHER_SETTLE_S (0.6 s before the oldest of three frames) suppressed
# about one tap in seven while workflows ran, and left 31 of 686 stars
# untapped in 4.5 h.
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

GRAINBOW_EVERY_S = 5.0    # a rainbow floor can respawn rainbow sets (22:00 floor 27): about one run apart
_grainbow_ts = 0.0


def _log(msg: str, level: str = "TXT"):
    bot_log(msg, level)


def _blocked() -> str:
    if not getattr(state, "star_catcher_enabled", False):
        return "off"
    if getattr(state, "automation_paused", False):
        return "paused"
    if getattr(state, "emulator_restarting", False):
        return "emulator restarting"
    if not getattr(state, "game_running", False):
        return "game not running"
    return ""


def _status(text):
    state.star_catcher_status = text
    state.star_catcher_last_check_ts = time.time()


def _grainbow(reason, force=False):
    """Queue the Grainbow workflow (one Transmuter + one Plenty) at most
    every GRAINBOW_EVERY_S (`force`: the rainbow hold, once per confirmed
    rainbow, skips that limit); the workflow waits for the action lock.
    Returns True when the run is queued (or already pending)."""
    global _grainbow_ts
    if not force and time.time() - _grainbow_ts < GRAINBOW_EVERY_S:
        return False
    _grainbow_ts = time.time()
    from features import workflows
    queued = workflows.queue_run("grainbow_fire", priority="urgent", expires_s=60, source=f"stars worker: {reason}")
    _log(f"[GRAINBOW] {reason} -> fire Transmuter + Plenty ({'queued' if queued else 'not queued'})")
    return bool(queued)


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
    """The rolling buffer and the star tracks. push() one frame at a time
    from core.frames.Frame (its on_mine is already computed by the loop)."""

    def __init__(self, spec=None, exclude=None):
        self.spec = spec or catcher.STAR
        self.exclude = catcher.STAR_EXCLUDE if exclude is None else exclude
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

    def push(self, frame, now=None, lead=None, rainbow=True, stars=True):
        """Add one published frame. `rainbow` False skips the rainbow test (no
        drone pause mode set: Grainbow has nothing to do). `stars` False skips
        the star buffer, targets and tracks (the Starburst buff catches stars
        itself; the frame still gives gray, on_mine and the rainbow test).
        Returns a dict:
        on_mine, full (a new three-frame star set was checked), targets
        (detail dicts), taps [(track, target, "first" | "retap")], ended
        (tracks), rainbow_frame (this frame is rainbow), rainbow_run
        (consecutive rainbow frames, any spacing), all_rainbow (rainbow_run
        >= 3), motion (px between the last rainbow frames, only when
        all_rainbow), rainbow ("start" | "end" | None: a change of
        all_rainbow). A frame closer than STAR_GAP_S to the last star frame
        (fast frames during a rainbow hold) is used for the rainbow only."""
        img, before, ts = frame.img, frame.before, frame.ts
        now = time.time() if now is None else now
        out = {"on_mine": bool(frame.on_mine), "full": False, "targets": [], "taps": [], "ended": [],
               "rainbow_frame": False, "rainbow_run": 0, "all_rainbow": False, "motion": None, "rainbow": None}
        if not out["on_mine"]:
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
        """Count a tap."""
        track.taps += 1
        track.last_tap_ts = ts


CATCH_SUMMARY_S = 300.0   # the catch-outcome summary line, every 5 minutes
_catch_counts = collections.Counter()
_catch_summary_ts = 0.0


def _end_tracks(ended, natural=True):
    """Log ended tracks. `natural`: they ended by not being seen (caught or
    gone); a reset (off the mine, no frame, blocked) cuts them, and a cut
    track has no outcome."""
    global _catch_summary_ts
    for tr in ended:
        outcome = tr.outcome() if natural else ("cut" if tr.taps else "untapped")
        if tr.taps:
            _catch_counts[outcome] += 1
            if outcome == "caught" and tr.taps == 1:
                _catch_counts["first_tap"] += 1
        bot_log(f"[STREAM] track {tr.id} ended: {len(tr.points)} sets over "
                f"{tr.last_ts - tr.first_ts:.1f}s, {tr.taps} tap(s), {outcome}", "TXT")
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


# The checks that used to be piggybacked on the burst worker's check_once,
# now watchers on the same frame and in the same order (except the old
# `grainbow` watcher: the rainbow hold confirms rainbows itself).
_LOGGER_ERROR = "[STARS] super-star logger error"
_watchers_registered = False


def register_watchers():
    """Register the star watchers and the other features' watchers (idempotent)."""
    global _watchers_registered
    if _watchers_registered:
        return
    _watchers_registered = True
    from features import watchers
    W = watchers.Watcher
    watchers.register(W("super_star_log", lambda _i, _g, _n: catcher.log_super_candidates(exclude=catcher.STAR_EXCLUDE),
                        error_log=_LOGGER_ERROR))
    watchers.register(W("rainbow_burst_log", lambda _i, _g, _n: catcher.log_rainbow_burst(),
                        error_log=_LOGGER_ERROR))
    watchers.register(W("drone_pause", _drone_pause_detect, error_log=_LOGGER_ERROR))
    # Owner 2026-12-10: leave the star floor as soon as the star buff ends
    # (the floor manager alone noticed it 1-2 min late).
    from features import floors
    watchers.register(W("star_buff_end", floors.star_buff_end_detect,
                        trigger="floor_manager", priority="urgent", expires_s=60.0, cooldown_s=30.0,
                        fast=True, error_log="[FLOORS] star buff watcher error"))
    # Owner 2026-12-09: yellow dot on the menu button = challenge ready -> claim it.
    from features import challenges
    challenges.register_watcher()
    from features import buff_zone
    buff_zone.register_watchers()
    from features import detect_level
    detect_level.register_watcher()
    # Resource income log (owner 2026-12-11): the collected-resources panel, read only.
    from features import resource_panel
    resource_panel.register_watcher()


def _drone_pause_detect(img, gray, _now):
    """drone_pause.watch on the tick frame; a hit is a mode change."""
    from features import drone_pause, floors
    before = drone_pause._last_mode
    mode = drone_pause.watch(img, lambda: floors._found(gray, floors.EXP_BOMB, floors.BOMB_ROI, 0.85)["found"])
    return f"mode {mode}" if mode is not None and mode != before else None


def _hold_event(host, kind, **info):
    """Log a hold step."""
    h = host.hold or {}
    after = round(time.time() - h.get("since", time.time()), 3)
    text = ", ".join(f"{k} {v}" for k, v in info.items())
    bot_log(f"[STREAM] rainbow hold {kind.split('_', 1)[1]} after {after:.2f}s"
            + (f" ({text})" if text else ""), "TXT")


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
        locked = bool(action_hold.try_hold(HOLD_OWNER, HOLD_CONFIRM_MAX_S + 0.5))
        host.hold = h = {"since": now, "phase": "confirming", "locked": locked, "mode": mode}
        _hold_event(host, "hold_start", mode=mode, lock="taken" if locked else "busy")
        return True
    if not r["rainbow_frame"]:
        _hold_end(host, "ruled out: a frame without rainbow" if r["on_mine"] else "ruled out: left the mine")
        return False
    if r["rainbow"] == "start":                # the third rainbow frame in a row
        queued = _grainbow(f"rainbow floor (stream: {r['rainbow_run']} frames in "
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


def _tap(targets, since, settle):
    """Passive taps on targets aimed from frames taken since `since`;
    returns (tapped, skipped) and keeps the dashboard counters."""
    results = [passive_tap(x, y, since, settle_s=settle, jitter=3) for x, y in targets]
    tapped, skipped = results.count("tapped"), results.count("skipped")
    if tapped:
        state.star_catcher_taps = getattr(state, "star_catcher_taps", 0) + tapped
        state.star_catcher_last_tap_ts = time.time()
    if skipped:
        state.star_catcher_skipped = getattr(state, "star_catcher_skipped", 0) + skipped
    _log(f"[CATCH] stars: {tapped} tap(s), {skipped} skipped (other input), "
         f"{len(results) - tapped - skipped} failed at {targets}")
    return tapped, skipped


class _Host:
    """State between frames."""

    def __init__(self):
        self.stream = Stream()
        self.last_tick = 0.0
        self.hold = None        # {"since", "phase": "confirming" | "reserved", "locked", "mode"}
        self.audits = []        # taps awaiting the next frame (see _audit_tap)
        self.frame_ts = None    # capture time of the previous frame


_host = _Host()


def _reset(host, why):
    """End a hold and forget the star buffer and tracks (long gap, error)."""
    try:
        _hold_end(host, why)
    except Exception:
        try:
            from features import action_hold
            action_hold.release(HOLD_OWNER, why)
        except Exception:
            pass
    try:
        _end_tracks(host.stream.reset(), natural=False)
    except Exception as exc:
        bot_log(f"[STREAM] reset error: {type(exc).__name__}: {exc}", "FULL")
    host.frame_ts = None


def _on_frame(host, frame):
    from features import buff_zone, drone_pause, watchers
    reason = _blocked()
    if reason:
        _reset(host, reason)
        _status(reason)
        return
    if frame is None:
        _reset(host, "no screenshot")
        _status("no screenshot")
        return
    prev = host.frame_ts
    if prev is not None and frame.ts - prev > FRAME_GAP_S:
        _hold_end(host, f"no frame for {frame.ts - prev:.1f}s")
        _end_tracks(host.stream.reset(), natural=False)
    host.frame_ts = frame.ts
    img, ts, before = frame.img, frame.ts, frame.before
    skip_stars = buff_zone.skip_stars()
    r = host.stream.push(frame, rainbow=drone_pause._last_mode in PAUSE_MODES, stars=not skip_stars)
    on_mine = r.get("on_mine", True)
    try:
        from features import detect_floor
        detect_floor.offer_frame(img, ts, on_mine=r.get("on_mine"))
    except Exception:
        pass
    if on_mine:
        from features import floors
        floors.offer_hud_frame(img, ts)     # sign rotation on the parked floor (never raises)
    if on_mine:
        # Star code runs on mine frames only; off the mine a pending tap
        # check waits for the next mine frame (or expires after AUDIT_MAX_AFTER_S).
        try:
            _audit_check(host, img, ts)
        except Exception as exc:
            bot_log(f"[CATCH] tap check error: {type(exc).__name__}: {exc}", "FULL")
    _end_tracks(r["ended"], natural=r.get("on_mine", True))   # off the mine: a reset (cut)
    fast = _hold_step(host, r, img)
    if fast:
        from features import watch_loop
        watch_loop.hurry()
    if r["full"]:
        catcher._remember(host.stream.images(), host.stream.times())
    interval = float(getattr(s, "STAR_CATCHER_INTERVAL_S", 2.0))
    if (r["full"] or not r["on_mine"] or skip_stars) and time.time() - host.last_tick >= interval:
        # The watchers keep the Stars cadence and read catcher._last.
        host.last_tick = time.time()
        register_watchers()
        watchers.tick(img, frame.gray, on_mine=r["on_mine"])
    elif r["on_mine"]:
        # Buff zone edges (docs/BUFF_ZONE_DETECTOR.md) look at every frame.
        register_watchers()
        watchers.tick(img, frame.gray, on_mine=True, fast_only=True)
    if not r["on_mine"]:
        # Off the mine (menus, the Event screen, popups) the loop keeps its
        # frame period; the frames still feed the floor banner reader and the
        # watchers, only the star code above is skipped (owner 2026-12-15, a
        # step towards one watcher loop that shares its frames).
        _status("not on the mine")
        return
    for track, target, kind in r["taps"]:
        if target.get("kind") == "super" and kind == "first":
            name = catcher._save_set("superstar_", host.stream.images())
            bot_log(f"[CATCH] super star at ({target['x']}, {target['y']}) track {track.id} "
                    f"-> saved temp/catch_debug/{name}_*.png", "TXT")
        if _blocked():
            break
        # Owner 2026-12-15: workflows do not suppress star taps; the tap
        # interleaves with their touches on the input gate. It is skipped
        # only when another input went out from TAP_SETTLE_S before this
        # frame's capture start onwards (the frame may not show its effect
        # yet); this frame showed the mine.
        t_call = time.time()
        tapped, skipped = _tap([(target["x"], target["y"])], before, TAP_SETTLE_S)
        ok = tapped > 0
        result = "tapped" if ok else ("skipped" if skipped else "failed")
        _audit_tap(host, track, target, kind, img, ts, t_call, time.time(), result)
        if ok:
            host.stream.tapped(track, time.time())
    _status("rainbow hold" if host.hold else
            "Starburst buff: stars skipped" if skip_stars else
            "caught" if any(t.last_tap_ts >= ts for t, _x, _k in r["taps"]) else
            ("watching" if r["full"] else "filling"))


def on_frame(frame):
    """Process one frame published by features/watch_loop.py. An error logs,
    ends any hold and resets the buffer and tracks, so no stale lock stays."""
    host = _host
    try:
        _on_frame(host, frame)
    except Exception as exc:
        bot_log(f"[STREAM] error: {type(exc).__name__}: {exc}", "FULL")
        _reset(host, "stream error")


def toggle() -> bool:
    state.star_catcher_enabled = not getattr(state, "star_catcher_enabled", False)
    _log(f"[STARS] star catcher {'ON' if state.star_catcher_enabled else 'OFF'}")
    return state.star_catcher_enabled
