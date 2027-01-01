"""The reactive Transmuter pulse (docs/TRANSMUTE_REACT_PLAN.md): the detector on
recorded clips, every row of the decision table, and the loop inside
transmute_hold.step against a small simulated game."""
import statistics
import time
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

import config.app_state as state
import config.settings as s
from core import adb_helper
from features import hold_phase, pulse_react as pr, pulse_record, rock_frame, transmute_hold as th
from features.rock_frame import Seen
from tests.test_pulse_clicks import _Env
from tests.test_transmute_hold import NO_PULSE_ROW, decision, pulse_row
from tools import pulse_clip, pulse_sim, transmute_stats as tool
from tools.pulse_sim import F, Game

DATA = Path(__file__).parent / "data"
CLIPS = DATA / "pulse_react"
# Frames on which a new set stands, read by eye from contact sheets (2026-12-29).
LABELS = {"floor84.clip": [16, 50, 82, 111], "floor87.clip": [5, 29, 65, 93], "floor95.clip": [30], "floor95_clicks.clip": [],
          "floor96_banner.clip": [14], "floor20_flash.clip": [3, 25]}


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
        refill, rise = rock_frame.change(ground, rocks)
        self.assertFalse(refill)
        self.assertGreater(rise, pr.BIG_RISE)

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

K = pr.Rules(period=0.54, refill=0.43, clicks=True, touch=0.04, click_aim=0.015)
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

    def test_a_press_that_shows_without_an_icon_is_repeated_on_the_next_frame(self):
        st, act = play(fired(), Seen(T + 0.05, icons=0, pressed=True))
        self.assertIsNone(act)                                                 # one frame more for the icon
        st, act = play(st, Seen(T + 0.05 + F, icons=0, pressed=True))
        self.assertEqual(self.kinds(act), ("fire", "no tag"))
        # the second one's press is hidden by the first's: the time decides, then no third
        st, act = play(st, pr.Sent("fire", T + 0.075), Seen(T + 0.09, icons=0, pressed=True))
        self.assertIsNone(act)
        act = play(st, Seen(T + 0.13, icons=0, pressed=False), T + 0.18)[1]
        self.assertNotEqual((act or ("",))[0], "fire")

    def test_a_press_with_its_icon_is_not_repeated(self):
        for frames in ([Seen(T + 0.05, icons=12, pressed=True)],
                       [Seen(T + 0.05, icons=0, pressed=True), Seen(T + 0.05 + F, icons=12, pressed=True)]):
            self.assertNotEqual((play(fired(), *frames)[1] or ("",))[0], "fire")

    def test_a_press_that_does_not_show_is_repeated_after_the_measured_delay(self):
        k = K._replace(repeat=pr.repeat_after(0.047))
        self.assertIsNone(play(fired(), T + 0.01 + 0.079, k=k)[1])
        self.assertEqual(self.kinds(play(fired(), T + 0.01 + 0.081, k=k)[1]), ("fire", "no tag"))
        self.assertEqual((pr.repeat_after(None), pr.repeat_after(0.3)), (pr.NO_TAG_S, pr.NO_TAG_S))

    def test_a_late_shown_press_waits_for_the_frame_after_it(self):
        """The press shows just before the time for an unseen one is up: the icon has a frame more."""
        k = K._replace(repeat=0.08)
        st = play(fired(), Seen(T + 0.085, icons=0, pressed=True), k=k)[0]
        self.assertIsNone(play(st, T + 0.095, k=k)[1])
        self.assertEqual(self.kinds(play(st, Seen(T + 0.085 + F, icons=0, pressed=True), k=k)[1]), ("fire", "no tag"))

    def test_a_press_on_a_field_that_may_be_dark_is_not_repeated_at_once(self):
        """The refill was not seen and we fired anyway: no icon there says nothing about the tap."""
        st = play(fired(), Seen(T + 0.06, icons=9), Seen(T + 0.1, icons=0), Seen(T + 0.12, icons=0), pr.Gate(T + 0.13))[0]
        down = T + 0.64
        st = play(st, pr.Sent("fire", down), Seen(down + 0.045, icons=0, pressed=True), Seen(down + 0.062, icons=0, pressed=True))[0]
        self.assertTrue(st.missed)
        self.assertIsNone(play(st, down + 0.07)[1])
        self.assertEqual(self.kinds(play(st, down + 0.101)[1]), ("fire", "no tag"))

    def test_the_first_taps_press_is_not_the_second_ones(self):
        st = play(fired(), pr.Sent("fire", T + 0.09))[0]
        early = play(st, Seen(T + 0.105, icons=0, pressed=True), Seen(T + 0.12, icons=0, pressed=True))[0]
        self.assertEqual((early.shown, early.missed, early.unseen_tap), (None, False, T + 0.09))
        self.assertEqual(play(st, Seen(T + 0.125, icons=0, pressed=True))[0].shown, T + 0.125)
        # on the refill's frame too: the later tap may still mark the new set
        sent = pr.Rocks(since=T, dead=T, tag=T, lost="", gated=T, pressed=False, unseen_tap=T + 0.41, fires=(T + 0.41,))
        self.assertEqual(play(sent, Seen(T + 0.43, refill=True, icons=0, pressed=True))[0].fires, (T + 0.41,))

    def test_a_press_older_than_the_tap_is_not_its_press(self):
        st = play(fired(), Seen(T + 0.005, icons=0, pressed=True), Seen(T + 0.02, icons=0, pressed=True))[0]
        self.assertEqual((st.unseen_tap, st.shown, st.missed), (T + 0.01, None, False))

    def test_a_death_stops_the_second_tap(self):
        st = play(fired(), Seen(T + 0.08, icons=0, rise=True))[0]
        self.assertNotEqual(play(st, T + 0.12)[1].kind, "fire")

    def test_no_tag_after_two_taps_clicks_with_the_landing(self):
        st = play(fired(), pr.Sent("fire", T + 0.12))[0]                       # landings T - 0.3, T + 0.24
        act = play(st, T + 0.21)[1]
        self.assertIsNone(act)                                                 # the second tap may still show
        self.assertEqual(self.kinds(play(st, T + 0.225)[1]), ("click", "blind"))
        st = play(fired(T - 0.2), pr.Sent("fire", T + 0.12))[0]                # the landing is at T + 0.34
        act = play(st, T + 0.23)[1]
        self.assertEqual((self.kinds(act), round(act.at, 6)), (("wait", "blind"), round(T + 0.34 + 0.015 - 0.04, 6)))
        self.assertIsNone(play(st, T + 0.33, k=K._replace(clicks=False))[1])

    def test_an_untagged_set_at_a_landing_waits_for_the_tap_first(self):
        st = play(fired(T - 0.50), Seen(T + 0.05, icons=0, landing=True))[0]
        self.assertIsNone(play(st, T + 0.10)[1])
        self.assertEqual(self.kinds(play(st, Seen(T + 0.06, icons=12))[1]), ("click", "tagged"))
        # rocks died, so no second tap: the rest goes with this landing
        st = play(st, Seen(T + 0.07, icons=0, rise=True))[0]
        self.assertEqual(self.kinds(play(st, T + 0.12)[1]), ("click", "blind"))

    def test_the_first_click_takes_effect_just_after_the_next_landing(self):
        st, act = play(fired(), Seen(T + 0.06, icons=12))                      # due at T + 0.24
        down = T + 0.24 + 0.015 - 0.04
        self.assertEqual((self.kinds(act), round(act.at, 6)), (("wait", "tagged"), round(down, 6)))
        self.assertEqual(self.kinds(play(st, down + 0.001)[1]), ("click", "tagged"))

    def test_clicks_go_on_until_dead_and_over_the_landing(self):
        st = play(fired(), Seen(T + 0.06, icons=12), pr.Sent("click", T + 0.22))[0]
        for event in (T + 0.23, Seen(T + 0.24, icons=12, landing=True), Seen(T + 0.30, icons=3), T + 0.60):
            st, act = play(st, event)
            self.assertEqual(self.kinds(act), ("click", "tagged"))

    def test_without_a_measured_touch_delay_the_seen_landing_starts_them(self):
        k = K._replace(touch=None)
        st, act = play(fired(), Seen(T + 0.06, icons=12), T + 0.239, k=k)
        self.assertIsNone(act)
        self.assertEqual(self.kinds(play(st, Seen(T + 0.24, icons=12, landing=True), k=k)[1]), ("click", "tagged"))

    def test_never_off_the_beat(self):
        """Tagged between two landings: it waits for the next one."""
        st, act = play(fired(T - 0.14), Seen(T + 0.05, icons=12))
        self.assertEqual((act.kind, round(act.at - T, 3)), ("wait", 0.375))

    def test_a_set_back_just_after_a_landing_is_clicked_once_on_sight(self):
        for landing in (T, T - 0.13):                                          # P / 4 = 0.135
            st, act = live(landing)
            self.assertEqual(self.kinds(act), ("click", "late"))
            self.assertIsNone(play(st, pr.Sent("click", T + 0.01))[1])
            # it survives (a tough set): a Fire tap, then its landing, as any other
            st, act = play(st, pr.Sent("click", T + 0.01), T + 0.12)
            self.assertEqual(self.kinds(act), ("fire", "refill"))
            st, act = play(st, pr.Sent("fire", T + 0.12), Seen(T + 0.17, icons=12))
            self.assertEqual((act.kind, round(act.at, 6)), ("wait", round(landing + 0.54 + 0.015 - 0.04, 6)))

    def test_a_late_set_the_predicted_tap_has_tagged_is_clicked_too(self):
        st = live(T - 0.05)[0]
        act = play(st, Seen(T + 0.017, icons=12))[1]
        self.assertEqual(self.kinds(act), ("click", "late"))

    def test_a_set_in_step_or_later_than_a_quarter_or_without_clicks_is_not_late(self):
        for landing in (T - 0.14, T - 0.44, None):
            self.assertEqual(self.kinds(live(landing)[1]), ("fire", "refill"))
        self.assertEqual(self.kinds(play(live(T - 0.05)[0], T + 0.001, k=K._replace(clicks=False))[1]), ("fire", "refill"))

    def test_clicks_on_sight_without_a_readable_landing(self):
        for landing in (None, T - 5):
            st, act = play(fired(landing), Seen(T + 0.05, icons=12), k=K._replace(touch=None))
            self.assertIsNone(act)
            self.assertIsNone(play(st, T + 1.1, k=K._replace(touch=None))[1])
            self.assertEqual(self.kinds(play(st, T + 1.2, k=K._replace(touch=None))[1]), ("click", "unread"))

    def test_a_landing_on_the_refill_frame_did_not_hit(self):
        st, _ = play(pr.Rocks(since=T - 1, landing=T - 0.54, lost=""), Seen(T, refill=True, icons=0, landing=True))
        self.assertIsNone(st.landed)

    def test_a_death_and_the_next_refill_in_one_batch_still_ask_for_the_gate(self):
        st = play(fired(), Seen(T + 0.06, icons=12))[0]
        batch = [Seen(T + 0.20, icons=0), Seen(T + 0.22, icons=0), Seen(T + 0.63, refill=True, icons=0)]
        st, act = play(st, *batch, T + 0.64)
        self.assertEqual(self.kinds(act), ("end", "dead"))
        self.assertEqual(self.kinds(play(st, pr.Gate(T + 0.65))[1]), ("fire", "refill"))
        # with the gate in the dark time nothing holds the tap up
        self.assertEqual(self.kinds(play(fired(), Seen(T + 0.06, icons=12), *batch[:2], pr.Gate(T + 0.3), batch[2])[1]),
                         ("fire", "refill"))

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

    def test_a_portals_flicker_does_not_move_the_death(self):
        """Floor 90: the rocks at 34 frames before the refill, then small rises."""
        dead = play(fired(), Seen(T + 0.08, icons=0, rise=0.057))[0]
        for after in (2, 3, 13, 28):
            st = play(dead, *[Seen(T + 0.08 + i * F, icons=0, rise=0.015 if i == after else 0.0) for i in range(1, 33)])[0]
            self.assertEqual((st.rise, st.dead), (T + 0.08, T + 0.08), after)

    def test_a_last_small_rock_moves_the_death(self):
        """Floor 96: the last rock dies 5-10 frames after the others, by as little as 0.016."""
        for after, size in ((5, 0.016), (10, 0.017), (3, 0.03), (20, 0.03)):
            st = play(fired(), Seen(T + 0.08, icons=0, rise=0.05),
                      *[Seen(T + 0.08 + i * F, icons=0, rise=size if i == after else 0.0) for i in range(1, after + 6)])[0]
            self.assertAlmostEqual(st.dead, T + 0.08 + after * F, msg=str(after))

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
        # the button darkens after the refill's frame: it counts
        st, act = play(sent, Seen(back, refill=True, icons=0, pressed=False), k=k)
        self.assertEqual((act, st.fires), (None, (due,)))
        self.assertNotEqual((play(st, Seen(back + F, icons=12, pressed=True), k=k)[1] or ("",))[0], "fire")
        # before it, or on it without an icon: it marked nothing, Fire at once, and once more if that misses
        sent = play(dead, Seen(back - 0.06, pressed=False), pr.Sent("fire", back - 0.05), k=k)[0]
        for early in (play(sent, Seen(back - F, pressed=True), k=k)[0], sent):
            st, act = play(early, Seen(back, refill=True, icons=0, pressed=True), k=k)
            self.assertEqual(self.kinds(act), ("fire", "refill"))
            st, act = play(st, pr.Sent("fire", back + 0.01), back + 0.12, k=k)
            self.assertEqual(self.kinds(act), ("fire", "no tag"))
        st, act = play(sent, Seen(back, refill=True, icons=12, pressed=True), k=k)     # should it ever mark
        self.assertNotEqual((act or ("",))[0], "fire")

    def test_no_prediction_from_an_untagged_death(self):
        st = play(fired(), Seen(T + 0.08, icons=0, rise=True), Seen(T + 0.15, icons=0), pr.Gate(T + 0.16))[0]
        self.assertEqual(st.dead, T + 0.08)
        k = K._replace(predict=True, aim=0.015)
        self.assertIsNone(play(st, T + 0.2, k=k)[1])
        self.assertIsNone(play(st, T + 0.5, k=k)[1])
        self.assertEqual(self.kinds(play(st, Seen(T + 0.53, refill=True, icons=0, pressed=False), k=k)[1]),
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


class MemoryTest(unittest.TestCase):
    def learn(self, mem, frames, tag=1.0):
        for n in frames:
            before = pr.Rocks(refill=T, tag=tag, dead=T + 0.2, lost="")
            mem.learn(before, pr.Rocks(refill=T + 0.2 + n * F, lost=""))

    def test_a_small_period_change_moves_the_model_and_keeps_the_sets(self):
        mem = pr.Memory()
        mem.rules(0.7086)
        self.learn(mem, [33] * 4)
        self.assertEqual(mem.rules(0.72).refill, hold_phase.refill_s(0.72))    # within 5%
        self.learn(mem, [33])
        self.assertAlmostEqual(mem.rules(0.72).refill, 33 * F)                 # the sets were kept
        self.assertEqual(mem.rules(0.9).refill, hold_phase.refill_s(0.9))      # another floor

    def test_the_model_until_enough_sets_were_seen(self):
        mem = pr.Memory()
        self.assertEqual(mem.rules(0.7086).refill, hold_phase.refill_s(0.7086))
        self.learn(mem, [33] * 4)
        self.assertEqual(mem.rules(0.7086).refill, hold_phase.refill_s(0.7086))
        self.learn(mem, [33])
        self.assertAlmostEqual(mem.rules(0.7086).refill, 33 * F)

    def test_a_split_refill_is_taken_at_its_later_frame(self):
        mem = pr.Memory()
        mem.rules(0.7086)
        for frames in ([33, 34] * 8, [33] * 11 + [34] * 4, [34] * 4 + [33] * 11):
            self.learn(mem, frames)
            self.assertAlmostEqual(mem.rules(0.7086).refill, 34 * F)
        self.learn(mem, [33] * 13 + [34] * 2)                      # rare: a second tap is cheaper
        self.assertAlmostEqual(mem.rules(0.7086).refill, 33 * F)

    def test_outliers_and_untagged_sets_do_not_count(self):
        mem = pr.Memory()
        mem.rules(0.7086)
        self.learn(mem, [33] * 10 + [40] * 5)
        self.assertAlmostEqual(mem.rules(0.7086).refill, 33 * F)
        self.learn(mem, [30] * 15, tag=None)
        self.assertAlmostEqual(mem.rules(0.7086).refill, 33 * F)
        self.assertEqual(mem.rules(0.5314).refill, hold_phase.refill_s(0.5314))        # another floor's speed

    def test_the_model_meets_the_measured_means(self):
        for period, refill in ((0.3715, 0.2843), (0.5313, 0.4178), (0.5418, 0.4262), (0.7084, 0.5602)):
            self.assertAlmostEqual(hold_phase.refill_s(period), refill, delta=0.003)


# ------------------------------------------------------------------ the loop

class HoldTest(unittest.TestCase):
    """What the frames show during a hold does not change what was sent."""

    def hold(self, frames, **st):
        """One late-set hold with `frames` during it: (state after it, seconds held)."""
        now, queue, held = [T], [], []

        def take(timeout):
            if not queue:
                now[0] += timeout
                return []
            now[0] = max(now[0], queue[0].ts)
            return [queue.pop(0)]

        def send(act, going):
            if held:
                return "enough", now[0]
            self.assertEqual(act[:2], ("click", "late"))
            down = now[0]
            queue.extend(frames)
            while going() and now[0] < T + 2:
                now[0] += F
            held.append(now[0] - down)
            return "tapped", down
        mem = pr.Memory()
        mem.left = mem.sign = T
        mem.st = pr.Rocks(**{**dict(since=T - 0.05, refill=T - 0.05, landing=T - 0.08, lost=""), **st})
        watch = mock.Mock(error=None, last_seen=T, take=take)
        pr.run(watch, mem, K, T, lambda: "", send, lambda: False, lambda _kind: 0.0, lambda: now[0])
        return mem.st, held[0]

    def test_a_death_that_settles_during_the_hold(self):
        st, _held = self.hold([Seen(T + i * F, icons=0) for i in range(1, 8)], rise=T - 0.01)
        self.assertEqual((st.dead, st.clicked, st.fires), (T - 0.01, T, ()))

    def test_a_landing_during_the_hold_does_not_make_it_a_fire_tap(self):
        st, _held = self.hold([Seen(T + 0.05, icons=0, landing=True)])
        self.assertEqual((st.landed, st.clicked, st.fires), (T + 0.05, T, ()))

    def test_a_late_set_that_survives_is_held_for_one_click_only(self):
        st, held = self.hold([Seen(T + i * F, icons=0) for i in range(1, 20)])
        self.assertIsNone(st.dead)
        self.assertTrue(0.09 < held < 0.15, held)


class LoopTest(unittest.TestCase):
    def run_game(self, seconds=6.0, game=None, floor=87, io=None, view_mine=False, **over):
        self.game = g = game or Game()
        self.logs, self.host, self.refused = [], th._Host(), []
        settings = {"TRANSMUTE_HOLD_PULSE_TIMING": "react", "TRANSMUTE_REACT_FROM": 73, "TRANSMUTE_REACT_PREDICT": "off",
                    "TRANSMUTE_REACT_AIM_MS": 15, "TRANSMUTE_REACT_CLICK_AIM_MS": 15, "clicks": 4, "TRANSMUTE_HOLD_HAND_PRESS_MS": 25,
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
                    mock.patch.object(th, "read", lambda img: {**self.env.view, "on_mine": view_mine or g.here}):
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
        """The first click goes out one touch delay (35) before the landing + 15."""
        for landing in (0.115, 0.30):
            after = self.first_click(landing)
            self.assertAlmostEqual(after, 1000 * landing + 15 - 35, delta=22)

    def test_the_shares_of_the_simulated_floors(self):
        """docs/TRANSMUTE_REACT_PLAN.md, "Simulated game": both marks, by floor model."""
        floors = list(pulse_sim.FLOORS)
        for floor, predict, least in ((floors[0], "off", 0.84), (floors[1], "off", 0.75), (floors[1], "on", 0.84),
                                      (floors[2], "off", 0.88), (floors[2], "on", 0.88), (floors[3], "off", 0.90)):
            both = pulse_sim.shares(floor, 180, runs=6, TRANSMUTE_REACT_PREDICT=predict)[2]
            self.assertGreater(both, least, (floor, predict))

    def test_shares_sample_the_whole_cycle_and_average_the_rate_by_time(self):
        floor, games = list(pulse_sim.FLOORS)[2], []
        rates = iter([(1, 1, 1, 90, 30), (0, 0, 0, 0, 0), (0, 0, 0, 30, 10)])
        with mock.patch.object(pulse_sim, "play", lambda g, *_a, **_k: games.append(g) or next(rates)):
            got = pulse_sim.shares(floor, 30, runs=3)
        self.assertEqual(got, [0.75, 0.75, 0.75, 40])
        with mock.patch.object(pulse_sim, "play", lambda g, *_a, **_k: games.append(g) or (0, 0, 0, 0, 1)):
            pulse_sim.shares(floor, 30, runs=40)
        self.assertGreater(max(g.next_landing - g.t for g in games), 0.1 + 0.9 * pulse_sim.FLOORS[floor]["period"])

    def test_back_in_step_after_an_interruption(self):
        """A menu of 1-4 s at a random point: few sets go by before one gets both marks."""
        for floor in list(pulse_sim.FLOORS)[1:3]:
            after = []
            for seed in range(4):
                g = Game(touch=0.042, seed=seed, cuts=1 / 20, **pulse_sim.FLOORS[floor], **pulse_sim.NOISE)
                pulse_sim.play(g, 60, **pulse_sim.ARMS["react"])
                after += g.to_step()
            self.assertGreater(len(after), 8, floor)
            self.assertLess(sum(after) / len(after), 3, (floor, after))

    def test_a_click_never_holds_up_a_fire_tap(self):
        """Every set's first Fire goes out within a frame or so of its refill."""
        g = self.run_game(8, Game(life=None, touch_sd=0.004, missed=0.1, disturbed=0.1))
        rec = [x for x in g.lines if isinstance(x, dict)][-1]
        self.assertLess(rec["frame_to_tap_ms"][1], 20)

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

    def test_a_stream_that_hangs_without_an_error_falls_back(self):
        """Also when the capture between two calls takes longer than the 0.5 s of `away`."""
        for capture in (0.007, 0.7):
            with self.subTest(capture):
                g = Game()
                g.hangs_at = 1002.0
                real = g.frame
                g.frame = lambda: real() if g.t < 1002 else None

                def screen():
                    g.to(g.t + capture)
                    return np.zeros((4, 4, 3), np.uint8), g.t
                self.run_game(12, g, io={"screen": screen})
                self.assertEqual(len([m for m in self.logs if "for 5 s; the clock (phase) taps" in m]), 1, self.logs)
                self.assertTrue(self.host.react_off)

    def test_another_device_gets_no_tap_from_this_ones_frames(self):
        g, active = Game(), ["one"]
        opened, real = [], g.open

        def open_():
            opened.append(active[0])
            return real()
        g.hooks[1002.0] = lambda: active.__setitem__(0, "two")
        with mock.patch.object(adb_helper, "get_active_device", lambda: active[0]), \
                mock.patch.object(pulse_sim, "get_active_device", lambda: active[0]):
            self.run_game(4, g, io={"react_open": open_})
        self.assertEqual((opened, g.closed), (["one", "two"], 1))
        self.assertIn("the device changed", self.refused)
        self.assertTrue([x for x in g.sent if x[1] > 1002.5])

    def test_the_gates_frame_is_the_streams_while_it_is_fresh(self):
        shots = []
        g = Game()
        self.run_game(3, g, io={"screen": lambda: shots.append(g.t) or (np.zeros((4, 4, 3), np.uint8), g.t)})
        self.assertEqual(len(shots), 1)                            # before the stream was open
        host = th._Host()
        host.react = mock.Mock(device=adb_helper.get_active_device(), **{"frame.return_value": ("img", 100.0)})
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
        self.run_game(clicks=0)
        self.assertEqual({k for k, *_ in self.game.sent}, {"fire"})
        self.assertEqual(self.status, "pulse@react:tapping")

    def test_a_set_that_missed_the_first_tap_gets_a_second_then_blind_clicks(self):
        g = Game(life=None, deaf=99, phase=0.3)
        g.changed -= 0.2                                           # it comes before the loop would fire unseen
        self.run_game(1.6, g)
        kinds = [k for k, *_ in g.sent]
        self.assertEqual(kinds[:3], ["fire", "fire", "click"])
        self.assertLess(g.sent[1][1] - g.sent[0][1], 0.08)         # its press showed, no icon came: at once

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
                                               setattr(self.env, "decision", decision(pulse_row(4), hand=None))),
                 "the combo row changed": lambda: setattr(self.env, "decision", decision(NO_PULSE_ROW, hand=None)),
                 "stopping": th._stop_evt.set}
        for reason, act in cases.items():
            with self.subTest(reason):
                self.wanted, self.active = [], [0.0]
                g = Game(life=None, kill=False)
                g.hooks[1002.0] = act
                try:
                    self.run_game(2.3, g, io={"wanted": lambda: bool(self.wanted), "last_active": lambda: self.active[-1]})
                finally:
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
        self.run_game(12, Game(deaf=999), clicks=0)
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
        g = self.run_game(20, Game(touch=0.055), TRANSMUTE_REACT_PREDICT="on")
        rec = [x for x in g.lines if isinstance(x, dict)][-1]
        self.assertGreater(rec["predicted"], 5)
        self.assertIsNotNone(rec["predict_error_ms"])
        self.assertGreater(sum(a and b for a, b in g.sets[12:-1]) / len(g.sets[12:-1]), 0.9)

    def test_a_predicted_tap_that_came_too_early_is_repeated_at_the_refill(self):
        """Refills that come two frames late now and then: the tap follows on that frame."""
        g = self.run_game(60, Game(refill={26: 0.9, 28: 0.1}, touch=0.04), TRANSMUTE_REACT_PREDICT="on")
        rec = [x for x in g.lines if isinstance(x, dict)]
        early = sum(x.get("early", 0) for x in rec)
        self.assertGreater(early, 3)
        self.assertGreater(sum(tagged for x in rec for _n, tagged in x["second_taps"].values()), 0.8 * early)
        self.assertGreater(sum(a and b for a, b in g.sets[12:-1]) / len(g.sets[12:-1]), 0.9)

    def test_the_loop_gets_the_measured_wait(self):
        """p95 of the touch delays plus two frames; 100 ms while fewer than 5 are known."""
        for measured, want in (([0.041] * 46 + [0.047] * 4, 80), ([0.041] * 4, 100), ([0.09] * 50, 100)):
            g = Game()
            g.rec._delays["touch"].extend(measured)
            with mock.patch.object(g.rec, "_shown"):                       # no more are measured
                self.run_game(3, g)
            self.assertEqual([x for x in g.lines if isinstance(x, dict)][-1]["used"]["repeat"], want)

    def test_a_tap_that_never_shows_is_repeated_after_the_measured_delay(self):
        """Every fifth Fire tap is lost on its way: no press, no icon. The loop waits for the
        measured touch delay's p95 and two frames, not the 100 ms of an unmeasured one."""
        g, lost = Game(life=None, touch=0.03), []
        real, count = g.press, [0]

        def ptap(x, y, since, ms, gap=0):
            result = real(x, y, since, ms, gap)
            count[0] += 1
            if count[0] > 10 and count[0] % 5 == 0:                # the delay is measured by then
                g.effects = [e for e in g.effects if e[1] != "fire"]
                lost.append(g.down)
            return result
        self.run_game(30, g, io={"ptap": ptap})
        fires = [t for _k, t, _ms in self.of("fire")]
        waits = [min(t for t in fires if t > at) - at for at in lost[:-1]]
        self.assertGreater(len(waits), 5)
        self.assertLess(max(waits), pr.NO_TAG_S - 0.005)
        self.assertGreater(min(waits), 0.05)

    def test_the_record_tells_a_game_that_refuses_quick_second_taps(self):
        got = []
        for refuses in (0.0, 0.15):
            g = self.run_game(60, Game(missed=0.2, refuses=refuses, touch=0.04))
            got.append([sum(x) for x in zip(*(v for r in g.lines if isinstance(r, dict) for v in r["second_taps"].values()))])
        self.assertGreater(got[0][1] / got[0][0], 0.6)
        self.assertGreater(got[1][0], 5)
        self.assertLess(got[1][1] / got[1][0], 0.2)

    def test_the_record_names_the_estimate_with_prediction_off(self):
        g = self.run_game(20, Game(refill={26: 1}))
        rec = [x for x in g.lines if isinstance(x, dict)][-1]
        self.assertEqual(rec["used"], {"refill": 433, "aim": 15, "repeat": rec["used"]["repeat"], "predict": False})
        self.assertLessEqual(rec["used"]["repeat"], 100)
        self.assertEqual(max(rec["refill"]["frames"], key=rec["refill"]["frames"].get), "26")

    def test_the_refusal_check_is_quick(self):
        with _Env(floor=87, TRANSMUTE_HOLD_PULSE_TIMING="react", clicks=4):
            took, row = [], th._row()
            for _ in range(200):
                began = time.perf_counter()
                self.assertEqual(th._react_refusal(th._Host(), {}, 87, row, time.time(), time.monotonic() + 1), "")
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

    def test_the_idle_after_a_covered_slot_ends_when_the_slot_shows_the_decisions_bomb(self):
        """Live 2027-01-01: a lootbug dialog hid the Stop button, and the worker slept its 2 s out."""
        from features import floor_slot
        host = th._Host()
        host.step_why = "auto-fire is off, the decision put plenty in the slot"
        host.react = mock.Mock(**{"on_mine.return_value": True,
                                  "frame.return_value": (np.zeros((1600, 900, 3), np.uint8), 0.0)})
        stop = [{"found": False}, {"found": True}, {"found": True}]      # covered, another bomb, back
        with _Env(TRANSMUTE_HOLD_PULSE_TIMING="react"), mock.patch.object(th, "_slot_bomb", lambda: "plenty"), \
                mock.patch.object(th, "_found", side_effect=stop), \
                mock.patch.object(floor_slot, "slot_bomb", side_effect=["exp", "plenty"]):
            began = time.monotonic()
            self.assertEqual(th._react_wait(host, th.IDLE_S), 0.0)
            self.assertLess(time.monotonic() - began, 1.0)
        self.assertEqual(host.react.frame.call_count, 3)
        with _Env(TRANSMUTE_HOLD_PULSE_TIMING="react"), mock.patch.object(th, "_slot_bomb", lambda: "transmuter"), \
                mock.patch.object(th, "_found", return_value={"found": True}), \
                mock.patch.object(floor_slot, "slot_bomb", return_value="transmuter"):
            self.assertFalse(th._slot_back(host))          # the gate refuses it too: no busy loop


    def test_a_decision_that_went_stale_behind_a_menu_is_asked_for_when_the_mine_is_back(self):
        from features import buff_zone, floors, workflows
        host = th._Host()
        host.react, host.step_why = mock.Mock(**{"on_mine.side_effect": [False, False, True, True]}), th.STALE
        with _Env(TRANSMUTE_HOLD_PULSE_TIMING="react"), mock.patch.object(th, "_decision", lambda now=None: None), \
                mock.patch.object(floors.S, "last_decision", (object(), {})), \
                mock.patch.object(workflows, "queue_run") as queued:
            began = time.monotonic()
            th._ask_decision(host)                                 # still on the menu
            queued.assert_not_called()
            self.assertEqual(th._react_wait(host, th.IDLE_S), 0.0)
            self.assertLess(time.monotonic() - began, 1.0)
            th._ask_decision(host)
            self.assertEqual(queued.call_args.args, (buff_zone.FLOOR_WORKFLOW,))
            self.assertEqual(queued.call_args.kwargs["origin"], "watcher")     # respects the Auto switch
            th._ask_decision(host)                                 # once in ASK_AGAIN_S
            self.assertEqual(queued.call_count, 1)
            host.asked_ts, host.react.on_mine = -1e9, lambda: True
            with mock.patch.object(floors.S, "last_decision", None):
                th._ask_decision(host)                             # the check itself has no decision
            self.assertEqual(queued.call_count, 1)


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

    def test_the_times_of_the_floor_beside_the_models(self):
        """For `phase` too: from the frames alone."""
        self.rec._model = lambda floor: (0.5, 0.28) if floor == 87 else None
        self.rec.frame(Seen(T - F, icons=0, pressed=False))
        for i in range(6):
            self.cycle(T + 0.5 * i, i != 3, True)
        got = self.line()
        self.assertEqual(got["period"], {"ms": 500.0, "n": 5, "model": 500.0, "frames": {"30": 5}})
        self.assertEqual(got["refill"], {"ms": 300.0, "n": 4, "model": 280.0, "frames": {"18": 4}})     # tagged sets only
        self.assertEqual((got["life"], got["used"], got["second_taps"]), ({"ms": 200.0, "n": 4}, None, {}))

    def test_a_time_without_its_outliers(self):
        self.assertIsNone(pulse_record.timing([]))
        got = pulse_record.timing([33 * F, 34 * F, 34 * F, 67 * F, 3 * F])
        self.assertEqual((got["ms"], got["n"], got["model"]), (561.1, 3, None))
        self.assertEqual(got["frames"], {"3": 1, "33": 1, "34": 2, "67": 1})

    def test_the_model_of_a_floor(self):
        with mock.patch.object(s, "GAME_SPEED", 3.36, create=True):
            period, refill = pulse_record._model(87)
        self.assertAlmostEqual(period, 0.5314, places=3)
        self.assertEqual(refill, hold_phase.refill_s(period))
        self.assertIsNone(pulse_record._model(None))

    def test_second_taps_by_their_gap(self):
        def second(first, then, why="no tag"):
            def note(t):
                self.rec.note("pulse", down=t + first, why="predicted" if why == "refill" else "refill")
                self.rec.note("pulse", down=t + then, why=why)
            return note
        self.rec.frame(Seen(T - F, icons=0, pressed=False))
        self.cycle(T, True, True)
        self.cycle(T + 0.5, True, True, second(-0.03, 0.01, "refill"))         # the icon comes 67 ms after the refill
        self.cycle(T + 1.0, False, True, second(0.0, 0.03))
        self.cycle(T + 1.5, True, True, second(-0.03, 0.06))                   # too soon: the first tap's icon
        self.cycle(T + 2.0, True, True)
        got = self.line()
        self.assertEqual((got["second_taps"], got["early"]), ({"20": [1, 0], "40": [1, 1]}, 1))

    def test_a_second_tap_on_a_set_that_died_before_it_acted_is_not_counted(self):
        def note(second):                                          # the set dies 200 ms after its refill
            return lambda t: [self.rec.note("pulse", down=t + at, why=why)
                              for at, why in ((second - 0.05, "refill"), (second, "no tag"))]
        self.rec.frame(Seen(T - F, icons=0, pressed=False))
        self.cycle(T, True, True)
        self.cycle(T + 0.5, False, True, note(0.17))
        self.cycle(T + 1.0, True, True)
        self.cycle(T + 1.5, False, True, note(0.10))
        self.cycle(T + 2.0, True, True)
        got = self.line()["second_taps"]
        self.assertEqual([tuple(v) for v in got.values()], [(1, 0)])

    def test_a_failed_second_tap_counts_when_a_third_tags_the_set(self):
        def note(t):
            for at, why in ((-0.05, "predicted"), (-0.02, "refill"), (0.03, "no tag")):
                self.rec.note("pulse", down=t + at, why=why)
        self.rec.frame(Seen(T - F, icons=0, pressed=False))
        self.cycle(T, True, True)
        self.cycle(T + 0.5, True, True, note)                      # the icon comes at 67 ms
        self.cycle(T + 1.0, True, True)
        self.assertEqual(self.line()["second_taps"], {"20": [1, 0], "40": [1, 1]})

    def test_a_set_across_a_change_of_the_tag_counts_for_neither(self):
        tag = ["a"]
        self.rec = pulse_record.Recorder(self.out.append, self.out.append, lambda: (87, "react", tag[0]))
        self.rec.frame(Seen(T - F, icons=0, pressed=False))
        for i in range(8):
            if i == 4:
                tag[0] = "b"
            self.cycle(T + 0.5 * i, True, True)
        self.rec.close()                                   # the 5th was on screen when the change was read
        self.assertEqual([(x["tag"], x["sets"]) for x in self.out], [("a", 4), ("b", 2)])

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


class ReportTest(unittest.TestCase):
    LINE = {"ts": 1.0, "seconds": 60.0, "armed_s": 60.0, "floor": 90, "timing": "phase", "tag": "t", "to_step": [], "why": {}}

    def test_the_model_against_the_measured_times(self):
        new = {**self.LINE, "period": {"ms": 700.0, "n": 10, "model": 708.0, "frames": {"42": 10}},
               "refill": {"ms": 590.0, "n": 10, "model": 562.0, "frames": {"35": 6, "36": 4}},
               "life": {"ms": 150.0, "n": 10}, "used": {"refill": 567, "aim": 15}, "second_taps": {"40": [3, 2]}}
        rec = tool.merge_pulse([self.LINE, new, {**new, "period": {**new["period"], "ms": 730.0, "n": 30}}])
        self.assertEqual((rec["period"]["ms"], rec["period"]["n"], rec["second_taps"]), (722.5, 40, {"40": (6, 4)}))
        out = []
        tool.show_model({90: rec, 84: tool.merge_pulse([self.LINE])}, out.append)
        self.assertEqual(len(out), 3)                              # an old line has no times
        self.assertRegex(out[-1], r"90 +708 / 722 \(40\) +562 / 590 \(20\) ! +150 \(20\) +567 \+ 15 +35: 60%, 36: 40%")
        tool.show_pulse(rec, "t", out=out.append)
        self.assertTrue(any("40-60: 4 of 6" in x for x in out))
        out.clear()
        tool.show_model({84: tool.merge_pulse([self.LINE])}, out.append)
        self.assertEqual(out, [])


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
            opened, watch.last_seen = watch.last_seen, 0.0
            for i, (ts, rgb) in enumerate(pulse_clip.load(str(CLIPS / "floor84.clip"))):
                if i == 20:
                    break
                watch.feed(i + 1, rgb, ts)
            got = watch.take(0)
            self.assertEqual([i for i, o in enumerate(got) if o.refill], [16])
            self.assertEqual((watch.take(0), watch.on_mine()), ([], True))
            self.assertGreaterEqual(watch.last_seen, opened)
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
                             ("TRANSMUTE_REACT_AIM_MS", 15), ("TRANSMUTE_REACT_CLICK_AIM_MS", 15)):
            self.assertEqual(registry.by_key(key).default, default)
            self.assertIn(key, registry.LIVE_KEYS)
            if not (Path(__file__).parents[1] / "config" / "user_settings.json").exists():       # else its value
                self.assertEqual(getattr(s, key), default)


if __name__ == "__main__":
    unittest.main()
