# features/pulse_record.py - the always-on record of the Transmuter pulse
"""What became of every rock set, one line a minute in temp/pulse_react.jsonl
(docs/TRANSMUTE_REACT_PLAN.md, "Testing"), for the reactive pulse and for the
clock (`phase`), whenever one of them has the emulator's frame stream open:

- `Watch`, the reactive loop's own stream;
- `Sink`, fed by the TRANSMUTE_STATS collector's stream.

The frames say what happened to a set; features/transmute_hold.py says what it
sent and why it sent nothing (`note`, from its `_trace`). Read only, no input.
"""
import threading
import time
from collections import Counter, deque
from dataclasses import replace

from features import hold_phase, pulse_react, rock_frame
from features.pulse_react import mono_of

FILE = "pulse_react.jsonl"
FLUSH_S = 60.0
LAST = 50                    # delays kept for the medians
TOUCH_GUESS_S = 0.045        # ... until then, to judge a tap by
TOUCH_MIN = 5                # taps measured before the touch delay counts as known
SHOW_S = 0.15                # a press shows within this of its DOWN
WARN_S, WARN_SETS = 180.0, 20
LOCK = ("action lock busy", "a workflow waits for the lock")
FRAME_S = 1 / 60
AGAIN_S = 0.2                # a Fire tap this soon after another is a second tap
AGAIN_STEP_MS = 20           # ... counted by the gap between their DOWNs, in steps of this
EFFECT_MIN_S = 0.03          # no tap takes effect sooner after its DOWN
DELAYS = ("touch", "frame_to_tap", "refill_to_tag", "click_effect", "predict_error")


def spread_ms(values):
    """[median, p95] in ms, None without values."""
    v = sorted(values)
    return [round(1000 * v[len(v) // 2]), round(1000 * v[min(len(v) - 1, int(0.95 * len(v)))])] if v else None


def timing(values, model=None):
    """{ms: mean, n, model, frames: {whole frames: count}} of some times in seconds; None
    without any. The mean leaves out what is more than 2.5 frames off the median (a
    missed landing, a death told wrong); `frames` has all. Means, not medians: each
    value is a whole number of frames, so a median is off by up to half of one."""
    if not values:
        return None
    median = sorted(values)[len(values) // 2]
    near = [v for v in values if abs(v - median) <= 2.5 * FRAME_S]
    return {"ms": round(1000 * sum(near) / len(near), 1), "n": len(near),
            "model": round(1000 * model, 1) if model else None,
            "frames": {str(k): n for k, n in sorted(Counter(round(v / FRAME_S) for v in values).items())}}


class Recorder:
    """frame() on the stream's thread, note() on the worker's."""

    def __init__(self, write=None, warn=None, context=None, model=None):
        self._lock = threading.Lock()
        self._model = model or _model
        self._write, self._warn, self._context = write or _write, warn or _warn, context or _where
        self._delays = {name: deque(maxlen=LAST) for name in DELAYS}
        self.st = pulse_react.Rocks()
        self.key, self.key_at = (None, "", ""), -1e9
        self.armed = self.set_armed = False     # the gate passes now | it did during the set on screen
        self.reason = self.dark_reason = ""     # why nothing was sent: for the set on screen, since its death
        self.taps = []               # (DOWN, why) since the last death
        self.shown = 0.0             # when the Fire button last went down
        self.tap = self.click = None    # a DOWN whose effect is not seen yet
        self.guess, self.came = None, 0.0   # a predicted tap not judged yet; the last refill
        self.off_step = 0            # sets in a row without both marks
        self.recent = deque()        # (time, both marks) of the last WARN_S
        self.warned = False
        self._fresh()

    def _fresh(self):
        self.start = self.last = None
        self.seconds = self.armed_s = 0.0
        self.n, self.why, self.to_step = Counter(), Counter(), []
        self.landing, self.periods = None, []    # the last landing; the gaps between them
        self.refills, self.lives = [], []        # of tagged sets: death to the next one, refill to death
        self.used = None                         # the loop's Rules
        self.again, self.again_n = [], {}        # (gap, DOWN) of the second taps not judged yet; gap -> [taps, tags]

    def touch(self, share=0.5):
        """The measured touch delay (s), its median or another percentile; None while
        too few taps were seen."""
        with self._lock:
            v = sorted(self._delays["touch"])
        return v[int(share * len(v))] if len(v) >= TOUCH_MIN else None

    # ---------------------------------------------------------- what was sent

    def note(self, event, reason="", down=None, why="", rules=None, **_other):
        with self._lock:
            if event == "armed":
                self.armed = True
                self.set_armed = self.set_armed or self.st.dead is None
            elif event in ("refused", "pulse-skipped"):
                self.armed = self.armed and event != "refused"
                if self.st.dead is None:
                    self.reason = reason
                else:
                    self.dark_reason = reason           # it concerns the next set
                self.n["skips"] += event == "pulse-skipped"
            elif event == "rules":
                self.used = rules
            elif event == "pulse" and down is not None:
                again = bool(self.taps) and down - self.taps[-1][0] < AGAIN_S
                if again:
                    self.again.append((down - self.taps[-1][0], down))
                    self.n["early"] += why == "refill" and self.taps[-1][1] == "predicted"
                    self._judge_again(self.st)
                self.taps.append((down, why))
                self.n["fires"] += 1
                self.n["second"] += why == "no tag"
                self.n["predicted"] += why == "predicted"
                if why == "refill" and self.st.refill is not None and 0 <= down - self.st.refill < SHOW_S:
                    self._delays["frame_to_tap"].append(down - self.st.refill)
                self.tap = None if again and self.tap is not None else down      # whose press shows next is not known
                self.guess = down if why == "predicted" else None
                self._shown()
            elif event == "click" and down is not None:
                self.n["clicks"] += 1
                self.n["blind"] += why == "blind"
                if self.click is None and self.st.dead is None:
                    self.click = down

    def _judge_again(self, rocks, over=False):
        """Which second tap tagged the set `rocks`? The latest that can have taken effect by
        then; those before it failed, those after it are not judged. Without a tag and the
        set `over`, all failed that it lived long enough for."""
        if not self.again or not (over or rocks.tag):
            return
        again, self.again = self.again, []
        if rocks.tag:
            judged = [gap for gap, down in again if down + EFFECT_MIN_S <= rocks.tag]
        else:
            judged = [gap for gap, down in again if not rocks.dead or down + TOUCH_GUESS_S <= rocks.dead]
        for i, gap in enumerate(judged, 1):
            count = self.again_n.setdefault(int(1000 * gap) // AGAIN_STEP_MS * AGAIN_STEP_MS, [0, 0])
            count[0] += 1
            count[1] += bool(rocks.tag) and i == len(judged)

    def _shown(self):
        """The press of `tap` showed: that is its touch delay. (A press the
        button's last one still covers shows no edge and is not measured.)"""
        if self.tap is not None and 0 < self.shown - self.tap < SHOW_S:
            self._delays["touch"].append(self.shown - self.tap)
            self.tap = None
        if self.guess is not None and self.shown > self.guess and self.came > self.guess:
            self._delays["predict_error"].append(self.shown - self.came)
            self.guess = None

    # ---------------------------------------------------------- what was seen

    def frame(self, o):
        with self._lock:
            line = self._frame(o)
        for call, value in line:
            call(value)

    def _frame(self, o):
        out = []
        if o.ts - self.key_at >= 0.5:
            self.key_at, key = o.ts, self._context()
            if key != self.key:
                out += self._flush()
                self.key = key
                self.st = replace(self.st, refill=None)      # the set on screen belongs to neither
        if self.start is None:
            self.start = o.ts
        if o.on_mine and not o.gap and self.last is not None:
            self.seconds += o.ts - self.last
            self.armed_s += (o.ts - self.last) * self.armed
        self.last = o.ts if o.on_mine else None
        if not o.on_mine or o.gap:
            self.landing = None
        elif o.landing:
            if self.landing is not None:
                self.periods.append(o.ts - self.landing)
            self.landing = o.ts
        before, self.st = self.st, pulse_react.see(self.st, o)
        if o.pressed and before.pressed is False:
            self.shown = o.ts
            self._shown()
        if self.click is not None and (o.rise or (before.tag and o.icons == 0)) and not o.landing:
            if 0 < o.ts - self.click < 2 * SHOW_S:
                self._delays["click_effect"].append(o.ts - self.click)
            self.click = None
        if self.st.tag and not before.tag:
            self._judge_again(self.st)
            if self.st.refill:
                self._delays["refill_to_tag"].append(self.st.tag - self.st.refill)
        if self.st.lost and (o.gap or not o.on_mine):
            if before.refill is not None and before.dead is None:       # what became of it is not known
                self.n["cut"] += 1
                self.why[f"set cut by: {self.st.lost}"] += 1
            self.taps, self.click, self.guess, self.again = [], None, None, []
            self.reason, self.dark_reason = self.st.lost, ""
        elif o.refill:
            self._judge_again(before, over=True)
            if before.tag and before.dead is not None:
                self.refills.append(o.ts - before.dead)
                if before.refill is not None:
                    self.lives.append(before.dead - before.refill)
            if before.refill is not None:
                out += self._close(before)
            died = before.dead or before.since
            self.taps = [t for t in self.taps if t[0] > died]
            self.click = None
            self.came, self.set_armed = o.ts, self.armed
            self._shown()
            self.reason, self.dark_reason = self.dark_reason or ("" if self.armed else self.reason), ""
        if o.ts - self.start >= FLUSH_S:
            out += self._flush()
        return out

    def _close(self, rocks):
        """The set `rocks` is over: its marks, and why one is missing."""
        end = rocks.dead or self.last
        hit = rocks.landed is not None and rocks.landed <= end
        both = bool(rocks.tag and hit)
        self.n.update(sets=1, tagged=bool(rocks.tag), plenty=hit, both=both,
                      tag_first=both and rocks.tag < rocks.landed)
        if not hit:
            self.why["died before Plenty"] += 1
        if not rocks.tag:
            touch = sorted(self._delays["touch"])
            touch = touch[len(touch) // 2] if touch else TOUCH_GUESS_S
            if not self.taps:
                self.why["no tap: " + ("lock" if self.reason in LOCK else self.reason
                                       or ("none planned" if self.set_armed else "not armed"))] += 1
            elif self.taps[-1][0] + touch < rocks.refill:
                self.why["tap early"] += 1
            else:
                self.why["tap late" if self.taps[0][0] + touch > end else "tap without tag"] += 1
        if both and self.off_step:
            self.to_step.append(self.off_step)
        self.off_step = 0 if both else self.off_step + 1
        return self._watch_share(both)

    def _watch_share(self, both):
        self.recent.append((self.last, both))
        while self.last - self.recent[0][0] > WARN_S:
            self.recent.popleft()
        share = sum(b for _t, b in self.recent) / len(self.recent)
        if len(self.recent) < WARN_SETS or self.last - self.recent[0][0] < WARN_S - 10:
            return []
        if share >= 0.5:
            self.warned = False
        elif not self.warned:
            self.warned = True
            return [(self._warn, f"[PULSE] only {share:.0%} of {len(self.recent)} rock sets in "
                                 f"{WARN_S / 60:.0f} min got both marks: {dict(self.why.most_common(4))}")]
        return []

    def _flush(self):
        """The line of what was collected; [] when there was too little."""
        rec = {"ts": round(time.time(), 1), "seconds": round(self.seconds, 1), "armed_s": round(self.armed_s, 1),
               "floor": self.key[0], "timing": self.key[1], "tag": self.key[2],
               **{k: int(v) for k, v in self.n.items()}, "to_step": self.to_step,
               **{f"{name}_ms": spread_ms(v) for name, v in self._delays.items()},
               "why": dict(self.why.most_common(12)), **self._timings()}
        enough = self.seconds >= 1
        self._fresh()
        return [(self._write, rec)] if enough else []

    def _timings(self):
        """What the floor's times are, what the model says, what the loop went by."""
        period, refill = self._model(self.key[0]) or (None, None)
        used = self.used and {"refill": round(1000 * self.used.refill), "aim": round(1000 * self.used.aim),
                              "repeat": round(1000 * self.used.repeat), "predict": self.used.predict}
        life = timing(self.lives)
        return {"period": timing(self.periods, period), "refill": timing(self.refills, refill),
                "life": life and {"ms": life["ms"], "n": life["n"]}, "used": used,
                "second_taps": {str(k): v for k, v in sorted(self.again_n.items())}}

    def close(self):
        with self._lock:
            out = self._flush()
        for call, value in out:
            call(value)


def path():
    import config.settings as s
    import os
    return os.path.join(str(s.TEMP_DIR), FILE)


def _write(rec):
    from features import transmute_stats
    transmute_stats.append(rec, path())


def _warn(message):
    from core.file_logger import bot_log
    bot_log(message, "TXT")


def _where():
    from features import detect_floor, transmute_hold
    return detect_floor.known_floor(), transmute_hold.pulse_timing(), transmute_hold.status().split(":")[0]


def _model(floor):
    """(auto-fire period, last death to refill) that GAME_SPEED and the floor make, in
    seconds; None for an unknown floor."""
    from features import ore_map, transmute_hold
    factor = ore_map.speed_factor(floor)
    if factor is None:
        return None
    period = transmute_hold.auto_fire_period_s(factor)
    return period, hold_phase.refill_s(period)


# ------------------------------------------------------------------ the streams

_sinks = []                  # open ones; the reactive loop's comes first. Readers take the list as it is
_sinks_lock = threading.Lock()


def note(event, **fields):
    """What the pulse did or refused, for the open stream's record."""
    sinks = _sinks
    if sinks:
        sinks[0].rec.note(event, **fields)


class Sink:
    """feed(number, rgb, ts): the detector and the record on a frame stream."""

    def __init__(self, recorder=None):
        self.detector, self.rec = rock_frame.RockFrame(), recorder or Recorder()
        self._attach()

    def _attach(self):
        global _sinks
        with _sinks_lock:
            _sinks = _sinks + [self]

    def feed(self, number, rgb, ts):
        if _sinks and _sinks[0] is not self:
            return None              # one record is enough
        seen = self.detector.feed(ts, rgb)
        seen = seen._replace(ts=mono_of(seen.ts))
        self.rec.frame(seen)
        return seen

    def close(self):
        global _sinks
        with _sinks_lock:
            _sinks = [x for x in _sinks if x is not self]
        self.rec.close()


class Watch(Sink):
    """The reactive loop's stream: every frame's `Seen` in order, and the newest
    frame itself for the full gate."""

    def __init__(self, client, recorder=None, device=None):
        self._new, self._cond = deque(maxlen=600), threading.Condition()
        self._here = False
        self._gate_no = 0
        self.device = device
        self.last_seen = time.monotonic()             # when the newest frame arrived (or the stream was opened)
        super().__init__(recorder)
        self._stream = client.screenshot_stream(on_frame=self.feed)
        try:
            self._stream.__enter__()
        except BaseException:
            super().close()
            raise

    def _attach(self):
        global _sinks
        with _sinks_lock:
            _sinks = [self] + _sinks

    def feed(self, number, rgb, ts):
        self.last_seen = time.monotonic()
        seen = super().feed(number, rgb, ts)
        if seen is None:
            return
        with self._cond:
            if len(self._new) == self._new.maxlen:       # nobody looked for 10 s
                self._new.clear()
                seen = seen._replace(gap=True)
            self._new.append(seen)
            self._here = seen.on_mine
            self._cond.notify_all()

    def take(self, timeout):
        """What the frames since the last call showed; waits for one."""
        with self._cond:
            if not self._new and timeout > 0:
                self._cond.wait(timeout)
            out = list(self._new)
            self._new.clear()
        return out

    def on_mine(self):
        return self._here

    def frame(self):
        """(BGR image, wall-clock time) of the newest frame, None without a new one."""
        got = self._stream.next(after=self._gate_no, timeout=0.25)
        if got is None or got[1] is None:
            return None
        self._gate_no = got[0]
        return got[1], got[2]

    @property
    def error(self):
        return self._stream.error

    def close(self):
        self._stream.close()
        super().close()
