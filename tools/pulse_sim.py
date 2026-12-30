"""A small game to try the Transmuter pulse on, without a device: rock sets, the
auto-fire Plenty and what our inputs do, in frames of 1/60 s, driven through the bot's
own worker step (docs/TRANSMUTE_REACT_PLAN.md, "Simulated game").

  OBELISK_NO_DEVICE=1 uv run python tools/pulse_sim.py [--seconds 300]
      the marks per floor model, arm, click aim and touch delay.
tests/test_pulse_react.py plays single cases on it. The results are upper bounds: only
the disturbances named here are in it.
"""
import argparse
import random
import sys
from collections import deque
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.adb_helper import get_active_device  # noqa: E402
from features import hold_phase, pulse_record  # noqa: E402  (after the path fix)
from features import transmute_hold as th  # noqa: E402
from features.mine_holds import HOLDS  # noqa: E402
from features.rock_frame import Seen  # noqa: E402

F = 1 / 60
FIRE, MINE = th.FIRE, HOLDS[0]


class Game:
    """Rock sets, Plenty and what our inputs do, 60 frames a second. It is also
    the loop's stream (take, frame, on_mine, error, rec)."""

    def __init__(self, period=0.54, refill=0.43, life=0.18, touch=0.035, kill=True, deaf=0, phase=0.0,
                 plenty_kills=0.0, touch_sd=0.0, disturbed=0.0, hits=1, missed=0.0, cuts=0.0, seed=1, refuses=0.0):
        self.t, self.period, self.refill, self.life, self.touch = 1000.0, period, refill, life, touch
        self.frames = refill if isinstance(refill, dict) else None     # refill: seconds, or {frames: share}
        self.refuses, self.took = refuses, -1e9    # no second Fire tap takes effect this soon after one did
        self.kill, self.deaf = kill, deaf          # clicks kill | Fire taps that mark nothing
        self.plenty_kills = plenty_kills           # share of landings that kill the set by themselves
        self.touch_sd, self.disturbed, self.hits = touch_sd, disturbed, hits     # hits: landings a set survives, clicks or not
        self.cuts, self.cut_ends = cuts, []        # chance per set that a menu of 1-4 s follows
        self.last_seen, self.hangs_at = self.t, 1e18     # the stream sends nothing from `hangs_at` on
        self.starts = []                           # when each of `sets` came
        self.missed = missed                       # share of Fire taps that mark nothing
        self.rnd, self.left, self.cut = random.Random(seed), hits, None
        self._next_refill()
        self.next_frame, self.next_landing = self.t, self.t + 0.1 + phase
        self.alive, self.tag, self.changed, self.down_until = False, False, self.t, 0.0
        self.effects, self.queue, self.sent, self.lines = [], deque(), [], []
        self.error, self.menu, self.hole = None, None, None
        self.hooks, self.closed = {}, 0
        self.sets = []                             # [tag, Plenty] of each
        self.wall = 0.0                            # wall clock - our clock
        self.rec = pulse_record.Recorder(self.lines.append, self.lines.append, lambda: (87, "react", "t"))
        self.here = True

    def _next_refill(self):
        if self.frames:                            # half a frame less: the sum of 1/60 s steps is not exact
            self.refill = (self.rnd.choices(list(self.frames), list(self.frames.values()))[0] - 0.5) * F

    def _frame(self, t):
        landing = t >= self.next_landing
        if landing:
            self.next_landing += self.period
        refill = rise = False
        if not self.alive and t - self.changed >= self.refill:
            self.alive, self.tag, self.changed, refill = True, False, t, True
            self._next_refill()
            self.sets.append([False, False])
            self.starts.append(t)
            if self.rnd.random() < self.cuts and not (self.menu and t < self.menu[1]):
                begin = t + self.rnd.uniform(0, self.period)
                self.menu = (begin, begin + self.rnd.uniform(1, 4))
                self.cut_ends.append(self.menu[1])
            self.left = self.hits
            self.cut = t + self.rnd.uniform(0.02, 0.15) if self.rnd.random() < self.disturbed else None
        elif self.alive and landing:
            self.sets[-1][1] = True
            self.left -= 1
            if self.rnd.random() < self.plenty_kills:
                self.alive, rise, self.changed = False, True, t
        for effect in [e for e in self.effects if e[0] <= t]:
            self.effects.remove(effect)
            _at, kind, ms = effect
            if kind == "fire" and t - self.took < self.refuses - 0.001:
                pass
            elif kind == "fire":
                self.down_until, self.took = t + 0.065 + ms / 1000, t      # clips: 5-6 frames at 25 ms, 10-11 at 100
                if refill:
                    pass                           # a press on the refill's own frame marks nothing
                elif self.deaf:
                    self.deaf -= 1
                elif self.rnd.random() < self.missed:
                    pass
                elif self.alive:
                    self.tag = self.sets[-1][0] = True
            elif self.alive and self.kill and (self.hits == 1 or self.left <= 0):
                self.alive, rise, self.changed = False, True, t
        if self.alive and (self.life and t - self.changed >= self.life or self.cut and t >= self.cut):
            self.alive, rise, self.changed = False, True, t
        if self.hole and self.hole[0] <= t < self.hole[1]:
            return None
        if self.menu and self.menu[0] <= t < self.menu[1]:
            return Seen(t, on_mine=False)
        gap = getattr(self, "last", None) is None or t - self.last > 0.05
        self.last = t
        return Seen(t, True, gap, refill and not gap, 12 if self.alive and self.tag else 0, landing and not gap,
                    rise and not gap, t < self.down_until)

    def to(self, t):
        while self.next_frame <= t:
            self.t = max(self.t, self.next_frame)
            o = self._frame(self.next_frame)
            if o is not None and self.next_frame < self.hangs_at:
                self.last_seen = self.next_frame
                if not o.on_mine:
                    self.last = None
                self.here = o.on_mine
                self.queue.append(o)
                self.rec.frame(o)
            self.next_frame += F
        self.t = max(self.t, t)
        for at in [a for a in self.hooks if a <= self.t]:
            self.hooks.pop(at)()

    def to_step(self):
        """For each interruption: the sets that came after it before one got both marks."""
        out = []
        for end in self.cut_ends:
            after = [both for start, both in zip(self.starts, map(all, self.sets)) if start > end]
            if True in after:
                out.append(after.index(True))
        return out

    # the stream
    def take(self, timeout):
        if not self.queue and timeout > 0:
            self.to(min(self.t + timeout, max(self.t, self.next_frame)))
        out = list(self.queue)
        self.queue.clear()
        return out

    def frame(self):
        shot = np.zeros((4, 4, 3), np.uint8), (self.queue[-1].ts if self.queue else self.t) + self.wall
        self.to(self.t + 0.011)                    # what the full gate costs
        return shot

    def on_mine(self):
        return self.here

    def close(self):
        self.closed += 1
        pulse_record._sinks = [x for x in pulse_record._sinks if x is not self]

    bar = None                                     # fill -> image, for the clock (`phase`)

    def shot(self):
        """A capture of our own: the timer bar as it stands."""
        at = self.t
        if self.bar is None:
            return np.zeros((4, 4, 3), np.uint8), at
        since = (self.next_frame - F - self.next_landing) % self.period / self.period
        self.to(self.t + 0.007)
        return self.bar(min(1.0, max(0.0, (since - hold_phase.RAMP0) / hold_phase.RAMP))), at

    # the inputs
    def press(self, x, y, since, ms, gap=0):
        kind = "fire" if (x, y) == FIRE else "click"
        self.to(max(self.t, self.lift + (gap or 25) / 1000))       # the tapper's own pacing
        self.down = self.t
        self.sent.append((kind, self.t, ms))
        self.effects.append((self.t + max(0.02, self.rnd.gauss(self.touch, self.touch_sd)), kind, ms))
        self.to(self.t + ms / 1000)
        self.lift = self.t
        return "tapped"

    def hold(self, x, y, since, stop, max_s):
        began = self.down = self.t
        self.effects.append((self.t + max(0.02, self.rnd.gauss(self.touch, self.touch_sd)), "click", 0))
        while self.t - began < max_s and not stop():
            self.to(self.t + 0.004)
        self.sent.append(("hold", began, 1000 * (self.t - began)))
        self.lift = self.t
        return "held", self.t - began, "stop"

    down = 0.0
    lift = -1.0

    def io(self):
        return {"screen": self.shot, "tap": lambda *a, **k: self.fail("tap"),
                "ptap": self.press, "cptap": self.press, "chold": self.hold, "sleep": lambda _s: None,
                "mono": lambda: self.t, "clock": lambda: self.t, "to_mono": lambda t: t, "down_at": lambda: self.down,
                "free_at": lambda: self.lift + 0.03, "click_free_at": lambda _g=None: self.lift + 0.025,
                "wanted": lambda: False, "last_active": lambda: 0.0, "react_open": self.open,
                "pulse_wait": lambda sec: self.to(self.t + sec) or True}

    def open(self):
        self.device = get_active_device()
        pulse_record._sinks = [self]
        return self

    def fail(self, what):
        raise AssertionError(what)

# ------------------------------------------------------------------ the tables

SETTINGS = {"TRANSMUTE_HOLD_PULSE_TIMING": "react", "TRANSMUTE_REACT_FROM": 73, "TRANSMUTE_REACT_PREDICT": "off",
            "TRANSMUTE_REACT_AIM_MS": 15, "TRANSMUTE_REACT_CLICK_AIM_MS": 15,
            "TRANSMUTE_HOLD_HAND_PRESS_MS": 25, "TRANSMUTE_HOLD_CLICKS_PRESS_MS": 22,
            "TRANSMUTE_HOLD_CLICKS_GAP_MS": 25, "TRANSMUTE_HOLD_CLICKS_STYLE": "taps",
            "TRANSMUTE_HOLD_PULSE_OFFSET_MS": -15, "TRANSMUTE_HOLD_CLICKS_DELAY_MS": 0,
            "TRANSMUTE_HOLD_TAP_EVERY_MS": 607}
CLICKS = 4     # the clicks of the combo row in charge (the Bombs & drones card's default)
# Measured: period, R (in frames, with their shares), a set's life without clicks, share of landings that kill it.
FLOORS = {"81 (live 2026-12-29)": dict(period=0.5314, refill={25: 1}, life=None, plenty_kills=0.78),
          "84, 87": dict(period=0.5314, refill={25: 0.86, 26: 0.10, 27: 0.04}, life=0.183),
          "90": dict(period=0.7086, refill={33: 0.41, 34: 0.59}, life=0.233),
          "tough: 4 landings": dict(period=0.5314, refill={25: 1}, life=None, hits=4)}
NOISE = dict(touch_sd=0.004, disturbed=0.05, missed=0.05)     # fitted to the live trial on floor 81
ARMS = {"fast": {"TRANSMUTE_HOLD_PULSE_TIMING": "phase"}, "react-off": {"clicks": 0},
        "react-predict": {"TRANSMUTE_REACT_PREDICT": "on"}, "react": {}}


def play(game, seconds, speed_off=1.0, clicks=CLICKS, **over):
    """The worker on `game`: (share with the tag, Plenty, both; both a minute; sets).
    `speed_off`: how far GAME_SPEED is from the game's real speed. `clicks`: the
    clicks of the row the worker reads; `over`: settings."""
    from unittest import mock
    from tests.test_hold_phase import synth_bar
    from tests.test_pulse_clicks import _Env
    settings = {**SETTINGS, "GAME_SPEED": speed_off * 1.25 / game.period, **over}
    clocked, bars, host = settings["TRANSMUTE_HOLD_PULSE_TIMING"] == "phase", {}, th._Host()

    def read(_img):
        if clocked:
            game.to(game.t + 0.011)
        return {**env.view, "on_mine": game.here}
    if clocked:
        def bar(fill):
            key = round(fill, 2)
            if key not in bars:
                bars[key] = synth_bar(key)
            return bars[key]
        game.bar = bar
    old = pulse_record._sinks
    try:
        with _Env(floor=87, clicks=clicks, **settings) as env, mock.patch.object(th, "read", read):
            while game.t < 1000 + seconds:
                wait = th.step(host, io=game.io(), log=lambda _m: None)
                game.to(game.t + max(wait if clocked else min(wait, 0.05), 0.0005))
    finally:
        pulse_record._sinks = old
    sets = game.sets[3:-1]
    n = len(sets) or 1
    both = sum(a and b for a, b in sets)
    return (sum(a for a, _ in sets) / n, sum(b for _, b in sets) / n, both / n,
            60 * both / n * len(game.sets) / seconds, len(sets))


def shares(floor, seconds, touch=0.042, runs=12, speed_off=1.0, refuses=0.0, **over):
    """play() over `runs` short runs that start at random points of Plenty's cycle."""
    out = []
    for seed in range(runs):
        phase = random.Random(seed).uniform(0, FLOORS[floor]["period"])
        out.append(play(Game(touch=touch, phase=phase, seed=seed, refuses=refuses, **FLOORS[floor], **NOISE), seconds / runs, speed_off, **over))
    total = sum(x[4] for x in out) or 1
    return [sum(x[i] * x[4] for x in out) / total for i in range(3)] + [sum(x[3] for x in out) / runs]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seconds", type=float, default=240, help="game time per line")
    args = ap.parse_args()

    def line(name, got):
        print(f"  {name:44} tag {got[0]:4.0%}  Plenty {got[1]:4.0%}  both {got[2]:4.0%}  both/min {got[3]:4.0f}")
    for floor in FLOORS:
        print(floor)
        for arm, over in ARMS.items():
            line(arm, shares(floor, args.seconds, **over))
        for touch in (0.042, 0.050):
            for aim in (5, 15, 25):
                line(f"react, touch {1000 * touch:.0f} ms, click aim {aim}",
                     shares(floor, args.seconds, touch, TRANSMUTE_REACT_CLICK_AIM_MS=aim))
        for predict in ("off", "on"):
            line(f"react, prediction {predict}, no 2nd tap within 100 ms",
                 shares(floor, args.seconds, refuses=0.1, TRANSMUTE_REACT_PREDICT=predict))
        for off in (0.98, 1.02):
            line(f"react, GAME_SPEED {off - 1:+.0%} off", shares(floor, args.seconds, speed_off=off))


if __name__ == "__main__":
    main()
