"""The reactive Transmuter pulse (docs/TRANSMUTE_REACT_PLAN.md): the detector on
recorded clips, every row of the decision table, and the loop inside
transmute_hold.step against a small simulated game."""
import statistics
import time
import unittest
from collections import deque
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

import config.app_state as state
import config.settings as s
from features import pulse_react as pr, pulse_record, rock_frame, transmute_hold as th
from features.rock_frame import Seen
from tests.test_pulse_clicks import FIRE, MINE, _Env
from tools import pulse_clip

DATA = Path(__file__).parent / "data"
CLIPS = DATA / "pulse_react"
# Frames on which a new set stands, read by eye from contact sheets (2026-12-29).
LABELS = {"floor84.clip": [16, 50, 82, 111], "floor87.clip": [5, 29, 65, 93], "floor95.clip": [30], "floor95_clicks.clip": [],
          "floor96_banner.clip": [14], "floor20_flash.clip": [3, 25]}
F = 1 / 60


def seen_in(name):
    detector = rock_frame.RockFrame()
    return [detector.feed(ts, rgb) for ts, rgb in pulse_clip.load(str(CLIPS / name))]


class DetectorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.seen = {name: seen_in(name) for name in LABELS}

    def test_every_labelled_refill_and_no_other(self):
        for name, want in LABELS.items():
            self.assertEqual([i for i, o in enumerate(self.seen[name]) if o.refill], want, name)

    def test_every_clip_frame_is_the_mine(self):
        self.assertTrue(all(o.on_mine for frames in self.seen.values() for o in frames))

    def test_icons_and_landing_of_a_known_set(self):
        """Floor 84, the set of frame 111: 12 icons on the next frame, Plenty lands
        on 116 and leaves 3, the clicks end it on 122."""
        clip = self.seen["floor84.clip"]
        self.assertEqual([clip[i].icons for i in (111, 116, 121, 122, 123, 124)], [0, 3, 3, 0, 0, None])
        self.assertAlmostEqual(clip[112].icons, 12, delta=1)
        self.assertEqual([i for i, o in enumerate(clip) if o.landing and i > 111], [116])

    def test_clicks_that_light_the_field_are_no_death(self):
        """Floor 95: one tagged rock outlives its set, and clicks light the field
        around it seven times."""
        st, clicks = pr.Rocks(lost=""), pr.Rules(0.7, 0.57, clicks=True)
        for i, o in enumerate(self.seen["floor95_clicks.clip"]):
            st, act = pr.decide(st, o, clicks)
            if i == 0:
                st, act = pr.decide(st, pr.Gate(o.ts), clicks)
            self.assertIsNone(st.dead, i)
            self.assertNotEqual(act and act.kind, "end", i)
        self.assertEqual(act.kind, "click")

    def test_a_banner_and_flickering_portals_are_no_event(self):
        """Floor 96: the banner goes two frames after the refill (frame 16); portals
        flicker on the dead field before it."""
        clip = self.seen["floor96_banner.clip"]
        self.assertEqual([i for i, o in enumerate(clip) if o.rise and i <= 16], [])
        self.assertTrue(any(o.rise for o in clip[17:]))

    def test_a_banner_alone(self):
        """Drawn: 5 grid rows go dark at full width and come back."""
        ground = np.full(64, 3)
        banner = ground.copy()
        banner[20:25] = 49
        rocks = ground + 5
        self.assertEqual(rock_frame.change(ground, banner), (False, False))
        self.assertEqual(rock_frame.change(banner, ground), (False, False))
        self.assertEqual(rock_frame.change(rocks, ground), (True, False))
        self.assertEqual(rock_frame.change(ground, rocks), (False, True))

    def test_no_menu_frame_is_the_mine(self):
        """Every committed full frame without the mine's floor arrows."""
        menus = mines = 0
        for path in sorted(DATA.glob("*/*.png")):
            with open(path, "rb") as fh:
                size = fh.read(24)[16:]
            if size != (900).to_bytes(4, "big") + (1600).to_bytes(4, "big"):
                continue
            img = cv2.imread(str(path))
            from features import floors
            mine = floors.on_mine(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
            here = rock_frame.on_mine(img[..., ::-1])
            self.assertFalse(here and not mine, path.name)
            menus, mines = menus + (not mine), mines + here
        self.assertGreater(menus, 150)
        self.assertGreater(mines, 40)

    def test_a_menu_or_a_hole_forgets_the_last_dark_share(self):
        ts, live, dark = 100.0, None, None
        for i, (_ts, rgb) in enumerate(pulse_clip.load(str(CLIPS / "floor84.clip"))):
            if i == 14:
                dark = rgb.copy()
            if i == 16:
                live = rgb.copy()
                break
        d = rock_frame.RockFrame()
        self.assertTrue(d.feed(ts, dark).gap)
        self.assertTrue(d.feed(ts + F, live).refill)
        d.feed(ts + 2 * F, dark)
        self.assertEqual(d.feed(ts + 3 * F, np.zeros_like(dark)), Seen(ts + 3 * F, on_mine=False))
        after = d.feed(ts + 4 * F, live)
        self.assertEqual((after.refill, after.gap), (False, True))
        d.feed(ts + 5 * F, dark)
        after = d.feed(ts + 5 * F + 0.06, live)
        self.assertEqual((after.refill, after.gap), (False, True))

    def test_clips_are_small_and_show_nothing_else(self):
        self.assertLess(sum(p.stat().st_size for p in CLIPS.iterdir()), 3_000_000)
        _ts, rgb = next(pulse_clip.load(str(CLIPS / "floor84.clip")))
        rgb = rgb.copy()
        for x1, y1, x2, y2 in ((125, 180, 705, 1000), (80, 1030, 720, 1450)):
            rgb[y1:y2, x1:x2] = 0
        self.assertFalse(rgb.any())


# ------------------------------------------------------------------ decide

K = pr.Rules(period=0.54, refill=0.43, clicks=True)
T = 100.0


def play(st, *events, k=K):
    act = None
    for event in events:
        st, act = pr.decide(st, event, k)
    return st, act


def live(landing=T - 0.3, **over):
    """A set that came back at T, the gate passed before it."""
    st, act = play(pr.Rocks(since=T - 1, landing=landing, pressed=False, lost="", gated=T - 0.2, **over),
                   Seen(T, refill=True, icons=0, pressed=False))
    return st, act


def fired(landing=T - 0.3):
    return play(live(landing)[0], pr.Sent("fire", T + 0.01))[0]


class DecideTest(unittest.TestCase):
    def kinds(self, act):
        return act and act[:2]

    def test_refill_fires_at_once(self):
        self.assertEqual(self.kinds(live()[1]), ("fire", "refill"))

    def test_one_tap_only_until_it_can_have_shown(self):
        st = fired()
        self.assertIsNone(play(st, T + 0.10)[1])

    def test_no_tag_after_100_ms_fires_once_more(self):
        st, act = play(fired(), T + 0.12)
        self.assertEqual(self.kinds(act), ("fire", "no tag"))
        st = play(st, pr.Sent("fire", T + 0.12))[0]
        self.assertIsNone(play(st, T + 0.2)[1])

    def test_a_death_stops_the_second_tap(self):
        st = play(fired(), Seen(T + 0.08, icons=0, rise=True))[0]
        self.assertIsNone(play(st, T + 0.12)[1])

    def test_no_tag_after_two_taps_clicks_anyway(self):
        st = play(fired(), pr.Sent("fire", T + 0.12))[0]
        self.assertEqual(self.kinds(play(st, T + 0.23)[1]), ("click", "blind"))
        self.assertIsNone(play(st, T + 0.23, k=K._replace(clicks=False))[1])

    def test_both_marks_click_until_dead(self):
        st, act = play(fired(), Seen(T + 0.06, icons=12), Seen(T + 0.08, icons=12, landing=True))
        self.assertEqual(self.kinds(act), ("click", "both"))
        st, act = play(st, pr.Sent("click", T + 0.09), Seen(T + 0.10, icons=3))
        self.assertEqual(self.kinds(act), ("click", "both"))

    def test_plenty_first_then_the_tag(self):
        st, act = play(fired(), Seen(T + 0.03, icons=0, landing=True))
        self.assertIsNone(act)
        self.assertEqual(self.kinds(play(st, Seen(T + 0.06, icons=12))[1]), ("click", "both"))

    def test_a_landing_on_the_refill_frame_did_not_hit(self):
        st, _ = play(pr.Rocks(since=T - 1, landing=T - 0.54, lost=""), Seen(T, refill=True, icons=0, landing=True))
        self.assertIsNone(st.landed)

    def test_tagged_waits_for_a_plenty_within_the_budget(self):
        st, act = play(fired(landing=T - 0.44), Seen(T + 0.05, icons=12))     # due at T + 0.10
        self.assertIsNone(act)
        self.assertIsNone(play(st, T + K.budget - 0.01)[1])                    # late, still in the budget
        self.assertEqual(self.kinds(play(st, T + K.budget + 0.01)[1]), ("click", "alone"))

    def test_tagged_with_plenty_far_off_clicks(self):
        _, act = play(fired(landing=T - 0.04), Seen(T + 0.05, icons=12))       # due at T + 0.50
        self.assertEqual(self.kinds(act), ("click", "alone"))

    def test_lets_the_set_die_only_where_that_is_sooner_in_step(self):
        # clicked at 0.05 the next set comes at T + 0.54, on a landing; at its own
        # death (T + 0.18) it comes at T + 0.61, 0.1 before one
        k = K._replace(life=0.18)
        tag = Seen(T + 0.05, icons=12)
        st, act = play(fired(landing=T - 0.37), tag, k=k)                      # landings T + 0.17, 0.71
        self.assertEqual((st.spare, act), (True, None))
        self.assertEqual(self.kinds(play(st, T + 0.24, k=k)[1]), ("click", "alone"))   # it outlived its life
        self.assertFalse(play(fired(landing=T - 0.37), tag)[0].spare)          # life unknown
        self.assertFalse(play(fired(landing=T - 0.37), tag, k=k._replace(life=0.6))[0].spare)
        st, act = play(fired(landing=T - 0.44 + 0.2), tag, k=k)                # clicking is as good
        self.assertEqual((st.spare, self.kinds(act)), (False, ("click", "alone")))
        st = play(fired(landing=T - 0.38), tag, k=k)[0]                        # Plenty at 0.16: past the budget,
        self.assertIsNone(play(st, T + 0.15, k=k)[1])                          # before the set's own death
        self.assertEqual(self.kinds(play(st, Seen(T + 0.16, icons=9, landing=True), k=k)[1]), ("click", "both"))

    def test_two_frames_without_an_icon_are_a_death_since_the_first(self):
        st = play(fired(), Seen(T + 0.06, icons=12))[0]
        st, act = play(st, Seen(T + 0.10, icons=0))
        self.assertIsNone(st.dead)
        self.assertEqual(play(st, Seen(T + 0.12, icons=12))[0].bare, ())       # one frame: a flash
        st, act = play(st, Seen(T + 0.12, icons=0))
        self.assertEqual((st.dead, self.kinds(act)), (T + 0.10, ("end", "dead")))
        self.assertIsNone(play(st, pr.Gate(T + 0.13))[1])                      # the gate ran: wait for the refill

    def test_the_death_of_an_untagged_set_is_its_latest_rise(self):
        st = play(fired(), Seen(T + 0.08, icons=0, rise=True), Seen(T + 0.15, icons=0))[0]
        self.assertEqual(st.dead, T + 0.08)
        st = play(st, Seen(T + 0.17, icons=0, rise=True))[0]
        self.assertIsNone(st.dead)
        self.assertEqual(play(st, Seen(T + 0.24, icons=0))[0].dead, T + 0.17)

    def test_back_on_the_mine_waits_one_refill_time_then_fires_once(self):
        st, act = play(pr.Rocks(), Seen(T, on_mine=False))
        self.assertEqual(self.kinds(act), ("end", "off the mine"))
        st, act = play(st, Seen(T + 1, gap=True, icons=0))
        self.assertEqual(self.kinds(act), ("end", "stream gap"))
        st, act = play(st, pr.Gate(T + 1.01))
        self.assertIsNone(act)
        self.assertIsNone(play(st, T + 1.42)[1])
        self.assertEqual(self.kinds(play(st, T + 1.44)[1]), ("fire", "unseen"))
        self.assertEqual(self.kinds(play(st, Seen(T + 1.2, refill=True, icons=0))[1]), ("fire", "refill"))
        self.assertNotEqual((play(st, Seen(T + 1.2, icons=4), T + 1.44)[1] or ("",))[0], "fire")   # an icon shows

    def test_a_refill_that_never_shows_is_fired_at(self):
        st = play(fired(), Seen(T + 0.06, icons=9), Seen(T + 0.1, icons=0), Seen(T + 0.12, icons=0), pr.Gate(T + 0.13))[0]
        self.assertIsNone(play(st, T + 0.60)[1])
        self.assertEqual(self.kinds(play(st, T + 0.64)[1]), ("fire", "unseen"))

    def test_prediction(self):
        dead = play(fired(), Seen(T + 0.06, icons=9), Seen(T + 0.1, icons=0), Seen(T + 0.12, icons=0),
                    pr.Gate(T + 0.13))[0]
        k = K._replace(predict=True, aim=0.015, touch=0.04)
        due = T + 0.1 + 0.43 + 0.015 - 0.04
        act = play(dead, T + 0.2, k=k)[1]
        self.assertEqual((self.kinds(act), round(act.at, 6)), (("wait", "predicted"), round(due, 6)))
        self.assertEqual(self.kinds(play(dead, due + 0.001, k=k)[1]), ("fire", "predicted"))
        self.assertIsNone(play(dead, due + 0.001, k=k._replace(touch=None))[1])     # not measured
        self.assertIsNone(play(dead, due + 0.001)[1])                               # off
        sent = play(dead, Seen(due - 0.01, pressed=False), pr.Sent("fire", due), k=k)[0]
        self.assertIsNone(play(sent, due + 0.005, k=k)[1])                          # one only
        back = T + 0.53
        # the button darkens on the refill's frame: it counts
        self.assertIsNone(play(sent, Seen(back, refill=True, icons=0, pressed=True), k=k)[1])
        # before it: it marked nothing, Fire at once
        early = play(sent, Seen(back - F, pressed=True), k=k)[0]
        self.assertEqual(self.kinds(play(early, Seen(back, refill=True, icons=0, pressed=True), k=k)[1]),
                         ("fire", "refill"))

    def test_decide_reads_no_clock_and_changes_no_state_in_place(self):
        st = fired()
        with mock.patch.object(pr.time, "time", side_effect=AssertionError), \
                mock.patch.object(pr.time, "monotonic", side_effect=AssertionError):
            a = pr.decide(st, Seen(T + 0.05, icons=3), K)
            self.assertEqual(a, pr.decide(st, Seen(T + 0.05, icons=3), K))
        self.assertEqual(st, fired())

    def test_mono_of(self):
        self.assertAlmostEqual(pr.mono_of(time.time() - 1), time.monotonic() - 1, places=2)


# ------------------------------------------------------------------ the loop

ROW = {"auto": "plenty", "pulse": "transmuter", "drones": [], "extra": {"clicks": 4}, "steps": []}
ROW_OFF = {**ROW, "pulse": None}

class Game:
    """Rock sets, Plenty and what our inputs do, 60 frames a second. It is also
    the loop's stream (take, frame, on_mine, error, rec)."""

    def __init__(self, period=0.54, refill=0.43, life=0.18, touch=0.035, kill=True, deaf=0, phase=0.0):
        self.t, self.period, self.refill, self.life, self.touch = 1000.0, period, refill, life, touch
        self.kill, self.deaf = kill, deaf          # clicks kill | Fire taps that mark nothing
        self.next_frame, self.next_landing = self.t, self.t + 0.1 + phase
        self.alive, self.tag, self.changed, self.down_until = False, False, self.t, 0.0
        self.effects, self.queue, self.sent, self.lines = [], deque(), [], []
        self.error, self.menu, self.hole = None, None, None
        self.hooks, self.closed = {}, 0
        self.sets = []                             # [tag, Plenty] of each
        self.wall = 0.0                            # wall clock - our clock
        self.rec = pulse_record.Recorder(self.lines.append, self.lines.append, lambda: (87, "react", "t"))
        self.here = True

    def _frame(self, t):
        landing = t >= self.next_landing
        if landing:
            self.next_landing += self.period
        refill = rise = False
        if not self.alive and t - self.changed >= self.refill:
            self.alive, self.tag, self.changed, refill = True, False, t, True
            self.sets.append([False, False])
        elif self.alive and landing:
            self.sets[-1][1] = True
        for at, kind in [e for e in self.effects if e[0] <= t]:
            self.effects.remove((at, kind))
            if kind == "fire":
                self.down_until = t + 0.16
                if self.deaf:
                    self.deaf -= 1
                elif self.alive:
                    self.tag = self.sets[-1][0] = True
            elif self.alive and self.kill:
                self.life_end = t
                self.alive, rise, self.changed = False, True, t
        if self.alive and self.life and t - self.changed >= self.life:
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
            if o is not None:
                if not o.on_mine:
                    self.last = None
                self.here = o.on_mine
                self.queue.append(o)
                self.rec.frame(o)
            self.next_frame += F
        self.t = max(self.t, t)
        for at in [a for a in self.hooks if a <= self.t]:
            self.hooks.pop(at)()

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

    # the inputs
    def press(self, x, y, since, ms, gap=0):
        kind = "fire" if (x, y) == FIRE else "click"
        self.down = self.t
        self.sent.append((kind, self.t, ms))
        self.effects.append((self.t + self.touch, kind))
        self.to(self.t + ms / 1000)
        self.lift = self.t
        return "tapped"

    def hold(self, x, y, since, stop, max_s):
        began = self.down = self.t
        self.effects.append((self.t + self.touch, "click"))
        while self.t - began < max_s and not stop():
            self.to(self.t + 0.004)
        self.sent.append(("hold", began, 1000 * (self.t - began)))
        self.lift = self.t
        return "held", self.t - began, "stop"

    down = 0.0
    lift = -1.0

    def io(self):
        return {"screen": lambda: (np.zeros((4, 4, 3), np.uint8), self.t), "tap": lambda *a, **k: self.fail("tap"),
                "ptap": self.press, "cptap": self.press, "chold": self.hold, "sleep": lambda _s: None,
                "mono": lambda: self.t, "clock": lambda: self.t, "to_mono": lambda t: t, "down_at": lambda: self.down,
                "free_at": lambda: self.lift + 0.03, "click_free_at": lambda _g=None: self.lift + 0.025,
                "wanted": lambda: False, "last_active": lambda: 0.0, "react_open": self.open,
                "pulse_wait": lambda sec: self.to(self.t + sec) or True}

    def open(self):
        pulse_record._sinks = [self]
        return self

    def fail(self, what):
        raise AssertionError(what)


class LoopTest(unittest.TestCase):
    def run_game(self, seconds=6.0, game=None, floor=87, io=None, view_mine=False, **over):
        self.game = g = game or Game()
        self.logs, self.host, self.refused = [], th._Host(), []
        settings = {"TRANSMUTE_HOLD_PULSE_TIMING": "react", "TRANSMUTE_REACT_FROM": 73, "TRANSMUTE_REACT_PREDICT": "off",
                    "TRANSMUTE_REACT_AIM_MS": 15, "TRANSMUTE_HOLD_CLICKS": 4, "TRANSMUTE_HOLD_HAND_PRESS_MS": 25,
                    "TRANSMUTE_HOLD_CLICKS_PRESS_MS": 22, "TRANSMUTE_HOLD_CLICKS_GAP_MS": 25,
                    "TRANSMUTE_HOLD_CLICKS_STYLE": "taps", "GAME_SPEED": 1.25 / g.period, **over}
        the_io = {**g.io(), **(io or {})}
        old = pulse_record._sinks
        self.steps = 0

        def trace(host, event, **f):
            if event in ("refused", "pulse-skipped"):
                self.refused.append(f["reason"])
            pulse_record.note(event, **f)
        try:
            with _Env(floor=floor, **settings) as self.env, mock.patch.object(th, "_trace", trace), \
                    mock.patch.object(th, "read", lambda img, bomb="transmuter": {**self.env.view, "on_mine": view_mine or g.here}):
                self.before_run()
                while g.t < 1000 + seconds:
                    self.steps += 1
                    wait = th.step(self.host, io=the_io, log=self.logs.append)
                    g.to(g.t + max(min(wait, 0.05), 0.0005))       # _react_wait ends a wait early
                self.status = th.status()
        finally:
            pulse_record._sinks = old
        g.rec.close()
        return g

    def before_run(self):
        pass

    def of(self, kind):
        return [x for x in self.game.sent if x[0] == kind]

    def after_refills(self, kind):
        """ms from each set's start to its first `kind`."""
        return [e for e in self.game.sent if e[0] == kind]

    def first_click(self, landing):
        """ms from the refill of the second set to the first click on it, with Plenty
        landing `landing` s after that refill and one period earlier."""
        g = Game(life=None)

        def between_sets():
            g.alive, g.changed, g.next_landing = False, g.t, g.t + 0.4333 + landing - g.period
        g.hooks[1000.55] = between_sets
        self.run_game(1.5, g, floor=95)                            # no known life there
        fire = next(t for k, t, _ in g.sent if k == "fire" and t > 1000.9)
        return 1000 * (next(t for k, t, _ in g.sent if k == "click" and t > fire) - fire)

    def test_plenty_first(self):
        """Plenty lands before our tag: click at the tag, not before."""
        self.assertTrue(35 < self.first_click(0.02) < 75)

    def test_plenty_late(self):
        """Due within the budget: the tagged set waits for it. Later: it does not."""
        after = self.first_click(0.115)
        self.assertTrue(100 < after < 150, after)
        after = self.first_click(0.30)
        self.assertTrue(35 < after < 75, after)

    def test_an_expired_gate_runs_again_before_the_next_tap(self):
        g = Game(life=None, kill=False)
        gates, real = [], g.frame
        g.frame = lambda: gates.append(g.t) or real()
        self.run_game(4, g)
        self.assertIn("gate expired", self.refused)
        for _k, t, _ms in g.sent:
            self.assertLess(t - max(x for x in gates if x <= t), pr.GATE_S + 0.02)

    def test_a_detector_that_never_agrees_with_the_gate_falls_back(self):
        """The gate reads the mine, the detector never does (a changed panel)."""
        for menu_from in (0, 1002.0):
            with self.subTest(menu_from):
                g = Game()
                g.menu = (menu_from, 1e9)
                self.run_game(20, g, view_mine=True)
                self.assertEqual(len([m for m in self.logs if "no refill and no icon for 5 s; the clock" in m]), 1)
                self.assertTrue([x for x in g.sent if x[1] > max(menu_from, 1000) + 5.5])     # the clock taps

    def test_the_gates_frame_is_the_streams_while_it_is_fresh(self):
        shots = []
        g = Game()
        self.run_game(3, g, io={"screen": lambda: shots.append(g.t) or (np.zeros((4, 4, 3), np.uint8), g.t)})
        self.assertEqual(len(shots), 1)                            # before the stream was open
        host = th._Host()
        host.react = mock.Mock(**{"frame.return_value": ("img", 100.0)})
        with _Env(TRANSMUTE_HOLD_PULSE_TIMING="react"):
            self.assertEqual(th._react_frame(host, lambda: 100.5), ("img", 100.0))
            self.assertIsNone(th._react_frame(host, lambda: 100.7))
            host.react.frame.return_value = None
            self.assertIsNone(th._react_frame(host, lambda: 100.0))
        with _Env(TRANSMUTE_HOLD_PULSE_TIMING="phase"):
            self.assertIsNone(th._react_frame(host, lambda: 100.0))

    def test_with_the_real_clock_conversion(self):
        """Frame stamps and the tap's `since` on the wall clock, the loop on the
        monotonic one, 5000 s apart; no to_mono of the test's own."""
        g = Game()
        g.wall = 5000.0
        since = []

        def ptap(x, y, at, ms, gap=0):
            since.append(at - g.t)
            return g.press(x, y, at, ms)
        with mock.patch.object(pr.time, "time", lambda: g.t + g.wall), \
                mock.patch.object(pr.time, "monotonic", lambda: g.t):
            self.run_game(5, g, io={"to_mono": None, "clock": lambda: g.t + g.wall, "ptap": ptap, "cptap": ptap,
                                    "screen": lambda: (np.zeros((4, 4, 3), np.uint8), g.t + g.wall)})
        self.assertTrue(all(5000 - pr.GATE_S - 0.02 < x <= 5000 for x in since))
        self.assertGreater(sum(a and b for a, b in g.sets[3:-1]) / len(g.sets[3:-1]), 0.9)

    def test_both_marks_then_clicks(self):
        g = self.run_game()
        sets = g.sets[3:-1]
        self.assertGreater(len(sets), 6)
        self.assertGreater(sum(a and b for a, b in sets) / len(sets), 0.9, sets)
        self.assertEqual(self.status, "pulse@react+taps:tapping")
        self.assertTrue(all(ms == 25 for _k, _t, ms in self.of("fire")))
        self.assertTrue(all(ms == 22 for _k, _t, ms in self.of("click")))
        self.assertLessEqual(len(self.of("fire")), len(g.sets) + 2)

    def test_nothing_goes_out_before_a_frame_was_seen(self):
        g = Game()
        g.hole = (0, 1001.0)                                       # the stream is open and silent
        self.run_game(2, g)
        self.assertGreater(min(t for _k, t, _ms in g.sent), 1001.0)
        self.assertIsNone(pr.decide(pr.Rocks(), pr.Gate(T), K)[1])

    def test_the_record(self):
        g = self.run_game(seconds=8)
        rec = [x for x in g.lines if isinstance(x, dict)][-1]
        self.assertGreater(rec["both"], 6)
        self.assertGreater(rec["armed_s"] / rec["seconds"], 0.9)
        self.assertLess(abs(rec["touch_ms"][0] - 35), 18)          # to a frame
        self.assertLess(rec["frame_to_tap_ms"][0], 5)
        self.assertLess(rec["refill_to_tag_ms"][0], 70)
        self.assertIsNotNone(rec["click_effect_ms"])
        self.assertEqual((rec["floor"], rec["timing"]), (87, "react"))

    def test_clicks_off_sends_fire_taps_only(self):
        self.run_game(TRANSMUTE_HOLD_CLICKS=0)
        self.assertEqual({k for k, *_ in self.game.sent}, {"fire"})
        self.assertEqual(self.status, "pulse@react:tapping")

    def test_a_set_that_missed_the_first_tap_gets_a_second_then_blind_clicks(self):
        g = Game(life=None, deaf=99, phase=0.3)
        g.changed -= 0.2                                           # it comes before the loop would fire unseen
        self.run_game(1.6, g)
        kinds = [k for k, *_ in g.sent]
        self.assertEqual(kinds[:3], ["fire", "fire", "click"])
        self.assertGreaterEqual(g.sent[1][1] - g.sent[0][1], 0.1)

    def test_a_tough_set_is_clicked_across_landings_and_gates(self):
        g = self.run_game(4, Game(life=None, kill=False))
        clicks = [t for _k, t, _ms in self.of("click")]
        self.assertEqual(len(g.sets), 1)
        self.assertGreater(clicks[-1] - clicks[0], 2.5)            # past GATE_S
        self.assertLess(max(b - a for a, b in zip(clicks, clicks[1:])), 0.12)
        self.assertGreater(self.steps, 3)
        self.assertGreater(len(clicks), 4 * 5)                     # the count is no limit

    def test_a_hold_ends_with_the_set(self):
        g = Game()
        ends = []
        real = g.hold

        def hold(*a):
            out = real(*a)
            ends.append((g.t, g.changed, g.alive))
            return out
        g.hold = hold
        self.run_game(4, g, TRANSMUTE_HOLD_CLICKS_STYLE="hold")
        self.assertGreater(len(ends), 3)
        self.assertEqual(self.status, "pulse@react+hold:tapping")
        for at, died, alive in ends:                               # two frames show the death, one more at most
            self.assertFalse(alive)
            self.assertLess(at - died, 3 * F + 0.005)

    def test_a_hold_ends_when_something_refuses(self):
        g = Game(life=None, kill=False)
        lock_at = 1002.0
        g.hooks[lock_at] = lambda: self.env.lock.acquire()
        self.run_game(3, g, TRANSMUTE_HOLD_CLICKS_STYLE="hold")
        self.assertTrue(all(t + ms / 1000 <= lock_at + F for _k, t, ms in self.of("hold")))
        self.assertTrue(all(ms <= 1000 for _k, _t, ms in self.of("hold")))     # the gate's second

    def quiet(self, start, end):
        return [x for x in self.game.sent if start < x[1] < end]

    def test_a_menu_stops_the_taps_until_the_gate_ran_on_the_mine(self):
        g = Game(life=None, kill=False)
        g.menu = (1001.5, 1002.5)
        self.run_game(5, g)
        self.assertEqual(self.quiet(1001.5 + F, 1002.5), [])
        self.assertTrue(self.quiet(1002.5, 1005))
        self.assertIn("off the mine", self.refused)

    def test_the_action_lock_stops_the_taps(self):
        g = Game(life=None, kill=False)
        g.hooks[1001.5] = lambda: self.env.lock.acquire()
        g.hooks[1002.5] = lambda: self.env.lock.release()
        self.run_game(4, g)
        self.assertEqual(self.quiet(1001.5 + F, 1002.5), [])
        self.assertTrue(self.quiet(1002.5, 1004))
        self.assertIn("action lock busy", self.refused)

    def test_every_refusal_before_a_tap(self):
        cases = {"paused": lambda: setattr(state, "automation_paused", True),
                 "input wanted": lambda: self.wanted.append(1),
                 "another input since the gate": lambda: self.active.append(1e12),
                 # floor 40 is below TRANSMUTE_REACT_FROM and the clock's tap comes later
                 "the floor changed": lambda: (th._known_floor.configure_mock(return_value=40),
                                               setattr(s, "TRANSMUTE_HOLD", "off")),
                 "the combo row changed": lambda: self.rows.append(ROW_OFF),
                 "stopping": th._stop_evt.set}
        for reason, act in cases.items():
            with self.subTest(reason):
                self.wanted, self.active, self.rows = [], [0.0], [ROW if "row" in reason else None]
                g = Game(life=None, kill=False)
                g.hooks[1002.0] = act
                rows = mock.patch.object(th, "_row", lambda now=None: self.rows[-1])
                rows.start()
                self.addCleanup(rows.stop)
                try:
                    self.run_game(2.3, g, io={"wanted": lambda: bool(self.wanted), "last_active": lambda: self.active[-1]})
                finally:
                    rows.stop()
                    th._stop_evt.clear()
                self.assertTrue(self.quiet(1001, 1002))
                self.assertIn(reason, self.refused)
                self.assertEqual(self.quiet(1002.0 + F, 1003), [])

    def test_a_stream_gap_runs_the_gate_again(self):
        g = Game(life=None, kill=False)
        g.hole = (1002.0, 1002.2)
        self.run_game(4, g)
        self.assertIn("stream gap", self.refused)
        self.assertTrue(self.quiet(1002.2, 1004))

    def test_silence_falls_back_to_the_clock_and_returns(self):
        g = Game()
        g.changed = 1e9                                            # no set ever comes
        self.run_game(68, g)
        self.assertEqual(len([m for m in self.logs if "the clock (phase) taps for 60 s" in m]), 1)
        self.assertEqual(len([m for m in self.logs if "trying the reactive pulse again" in m]), 1)
        self.assertEqual(g.closed, 1)
        self.assertTrue([x for x in g.sent if 1010 < x[1] < 1060])      # never a floor where neither fires

    def test_ten_untagged_sets_fall_back(self):
        self.run_game(12, Game(deaf=999), TRANSMUTE_HOLD_CLICKS=0)
        self.assertTrue(any("10 sets in a row without a tag" in m for m in self.logs), self.logs)

    def test_a_failed_stream_falls_back(self):
        def broken():
            raise RuntimeError("no emulator")
        self.run_game(3, io={"react_open": broken})
        self.assertTrue(any("no frame stream: RuntimeError: no emulator" in m for m in self.logs))
        self.assertTrue(self.of("fire"))
        g = Game()
        g.hooks[1002.0] = lambda: setattr(g, "error", "UNAVAILABLE")
        self.run_game(5, g)
        self.assertTrue(any("the frame stream ended: UNAVAILABLE" in m for m in self.logs))

    def test_where_react_does_not_run(self):
        opened = []
        io = {"react_open": lambda: opened.append(1)}
        for case in ({"floor": 40}, {"input_method": "adb"}):
            self.run_game(2, io=io, **case)
            self.assertTrue(self.of("fire"), case)                 # the clock does tap
        self.run_game(2, io=io, TRANSMUTE_HOLD_PULSE_TIMING="phase")
        self.assertTrue(self.of("fire"))
        self.assertNotIn("react", self.status)
        self.assertEqual(opened, [])

    def test_the_stream_closes_when_the_pulse_stops(self):
        g = Game()
        g.hooks[1002.0] = lambda: setattr(s, "TRANSMUTE_HOLD_PULSE_TIMING", "phase")
        self.run_game(3, g)
        self.assertEqual((g.closed, self.host.react), (1, None))

    def test_prediction_waits_for_a_measured_touch_delay(self):
        g = self.run_game(10, Game(touch=0.055), TRANSMUTE_REACT_PREDICT="on")
        rec = [x for x in g.lines if isinstance(x, dict)][-1]
        self.assertGreater(rec["predicted"], 5)
        self.assertIsNotNone(rec["predict_error_ms"])
        self.assertGreater(sum(a and b for a, b in g.sets[8:-1]) / len(g.sets[8:-1]), 0.8)

    def test_the_refusal_check_is_quick(self):
        with _Env(floor=87, TRANSMUTE_HOLD_PULSE_TIMING="react", TRANSMUTE_HOLD_CLICKS=4):
            took = []
            for _ in range(200):
                began = time.perf_counter()
                self.assertEqual(th._react_refusal({}, 87, None, time.time(), time.monotonic() + 1), "")
                took.append(time.perf_counter() - began)
        self.assertLess(statistics.median(took), 0.001)


class WaitTest(unittest.TestCase):
    def test_the_idle_after_a_menu_ends_with_the_menu(self):
        host = th._Host()
        host.react, host.step_why = mock.Mock(**{"on_mine.side_effect": [False, False, True]}), "not on the mine"
        with _Env(TRANSMUTE_HOLD_PULSE_TIMING="react"):
            began = time.monotonic()
            self.assertEqual(th._react_wait(host, th.IDLE_S), 0.0)
            self.assertLess(time.monotonic() - began, 1.0)
            host.step_why = "Transmuter empty"                     # nothing that ends by itself
            self.assertEqual(th._react_wait(host, th.IDLE_S), th.IDLE_S)
        with _Env(TRANSMUTE_HOLD_PULSE_TIMING="phase"):
            host.step_why = "not on the mine"
            self.assertEqual(th._react_wait(host, th.IDLE_S), th.IDLE_S)


class RecorderTest(unittest.TestCase):
    def setUp(self):
        self.out = []
        self.rec = pulse_record.Recorder(self.out.append, self.out.append, lambda: (87, "phase", "pulse@phase-15"))

    def line(self):
        self.rec.close()
        return [x for x in self.out if isinstance(x, dict)][-1]

    def cycle(self, t, tag, plenty, note=None):
        """One set of 0.5 s that lives 0.2 s."""
        for i in range(30):
            if note and i == 1:
                note(t)
            self.rec.frame(Seen(t + i * F, refill=i == 0, icons=12 if tag and 4 <= i < 12 else 0, pressed=False,
                                landing=plenty and i == 6, rise=i == 12))

    def test_why_a_mark_is_missing(self):
        self.rec.frame(Seen(T - F, icons=0, pressed=False))
        self.rec.note("armed")
        self.cycle(T, True, True)
        self.cycle(T + 0.5, False, True, lambda t: self.rec.note("pulse-skipped", reason="late"))
        self.cycle(T + 1.0, True, False)
        self.cycle(T + 1.5, False, True, lambda t: self.rec.note("pulse", down=t + 0.19))
        self.cycle(T + 2.0, False, True, lambda t: self.rec.note("pulse", down=t + 0.01))
        self.cycle(T + 2.5, False, True)
        self.rec.note("refused", reason="action lock busy")
        self.cycle(T + 3.0, False, True)
        self.cycle(T + 3.5, True, True)
        self.cycle(T + 4.0, True, True)
        got = self.line()
        self.assertEqual({k: got[k] for k in ("sets", "tagged", "plenty", "both", "tag_first", "fires", "skips")},
                         {"sets": 8, "tagged": 3, "plenty": 7, "both": 2, "tag_first": 2, "fires": 2, "skips": 1})
        self.assertEqual(got["why"], {"no tap: late": 1, "died before Plenty": 1, "tap late": 1, "tap without tag": 1,
                                      "no tap: none planned": 1, "no tap: lock": 1})
        self.assertEqual(got["to_step"], [6])

    def test_a_tap_before_the_refill_is_early(self):
        self.rec.frame(Seen(T - F, icons=0, pressed=False))
        self.cycle(T, True, True)
        self.rec.note("pulse", down=T + 0.40)
        self.cycle(T + 0.5, False, True)
        self.cycle(T + 1.0, True, True)
        self.assertEqual(self.line()["why"], {"tap early": 1})

    def test_a_set_cut_by_a_gap_is_named(self):
        self.rec.frame(Seen(T - F, icons=0, pressed=False))
        self.rec.frame(Seen(T, refill=True, icons=0, pressed=False))
        self.rec.frame(Seen(T + 0.1, gap=True, icons=0, pressed=False))
        self.cycle(T + 1, True, True)
        self.cycle(T + 1.5, True, True)
        got = self.line()
        self.assertEqual((got["cut"], got["why"]), (1, {"set cut by: stream gap": 1}))

    def test_one_warning_when_most_sets_miss_a_mark(self):
        self.rec.frame(Seen(T - F, icons=0, pressed=False))
        for i in range(500):
            self.cycle(T + 0.5 * i, False, True)
        self.assertEqual(len([x for x in self.out if isinstance(x, str)]), 1)

    def test_a_line_a_minute(self):
        self.rec.frame(Seen(T - F, icons=0, pressed=False))
        for i in range(250):
            self.cycle(T + 0.5 * i, True, True)
        self.assertEqual(len([x for x in self.out if isinstance(x, dict)]), 2)

    def test_the_clock_is_recorded_from_the_collectors_stream(self):
        """`phase` with TRANSMUTE_STATS on: the notes reach the open sink."""
        old = pulse_record._sinks
        try:
            pulse_record._sinks = []
            sink = pulse_record.Sink(self.rec)
            with _Env(TRANSMUTE_HOLD_PULSE_TIMING="phase"):
                th._trace(th._Host(), "pulse-skipped", reason="input busy")
            self.assertEqual((self.rec.reason, self.rec.n["skips"]), ("input busy", 1))
            sink.close()
            self.assertEqual(pulse_record._sinks, [])
        finally:
            pulse_record._sinks = old


class CollectorTest(unittest.TestCase):
    def test_the_stats_collector_attaches_a_sink(self):
        """TRANSMUTE_STATS on: its stream feeds a Sink, gone again afterwards."""
        from features import transmute_stats as ts
        fed = []

        class Client:
            def screenshot_stream(self, on_frame):
                fed.append((on_frame, list(pulse_record._sinks)))
                return mock.MagicMock()

        def collect(*_a, **_k):
            ts._stop_evt.set()
            return "stopped"
        with mock.patch.object(ts, "enabled", return_value=True), mock.patch.object(ts, "_on_mine", return_value=True), \
                mock.patch.object(ts, "collect", collect), mock.patch("core.tapper.input_method", return_value="grpc"), \
                mock.patch("core.emu_grpc.get_client", return_value=Client()), \
                mock.patch("core.adb_helper.get_active_device", return_value="d"), \
                mock.patch("core.file_logger.bot_log"), mock.patch.object(ts._stop_evt, "wait", lambda _s: ts._stop_evt.is_set()):
            try:
                ts._worker()
            finally:
                ts._stop_evt.clear()
        (on_frame, sinks), = fed
        self.assertEqual((len(sinks), sinks[0].feed), (1, on_frame))
        self.assertNotIn(sinks[0], pulse_record._sinks)


class StreamTest(unittest.TestCase):
    def test_every_frame_reaches_the_watch(self):
        """Watch over a fake subscription: frames in order, the gate's frame, close."""
        class Stream:
            error = None

            def __init__(self, on_frame):
                self.on_frame, self.closed = on_frame, False

            def __enter__(self):
                return self

            def next(self, after, timeout):
                return (3, "bgr", 50.0) if after < 3 else None

            def close(self):
                self.closed = True
        client = mock.Mock(screenshot_stream=Stream)
        with mock.patch.object(pulse_record.Recorder, "frame"), \
                mock.patch.object(pulse_record, "_where", return_value=(87, "react", "")):
            watch = pulse_record.Watch(client)
            for i, (ts, rgb) in enumerate(pulse_clip.load(str(CLIPS / "floor84.clip"))):
                if i == 20:
                    break
                watch.feed(i + 1, rgb, ts)
            got = watch.take(0)
            self.assertEqual([i for i, o in enumerate(got) if o.refill], [16])
            self.assertEqual((watch.take(0), watch.on_mine()), ([], True))
            self.assertEqual((watch.frame(), watch.frame()), (("bgr", 50.0), None))
            watch.close()
        self.assertTrue(watch._stream.closed)
        self.assertNotIn(watch, pulse_record._sinks)


class SettingsTest(unittest.TestCase):
    def test_registered_live_and_off(self):
        from config import registry
        self.assertEqual(registry.by_key("TRANSMUTE_HOLD_PULSE_TIMING").default, "interval")
        self.assertIn("react", registry.by_key("TRANSMUTE_HOLD_PULSE_TIMING").choices)
        for key, default in (("TRANSMUTE_REACT_FROM", 73), ("TRANSMUTE_REACT_PREDICT", "off"),
                             ("TRANSMUTE_REACT_AIM_MS", 15)):
            self.assertEqual(registry.by_key(key).default, default)
            self.assertIn(key, registry.LIVE_KEYS)
            self.assertEqual(getattr(s, key), default)


if __name__ == "__main__":
    unittest.main()
