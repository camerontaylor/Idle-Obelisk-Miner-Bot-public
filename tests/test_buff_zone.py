"""Buff zone detector (features/buff_zone.py, docs/BUFF_ZONE_DETECTOR.md): the
debounced edges, the star buff start watcher, the Bomb Recharge reaction
(inert without its template), the fast star buff end, the observe capture,
the use_items step flags and the registry setting."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

import config.app_state as state
import config.settings as s
from config import config_workflows as cw
from config import registry
from features import buff_zone, floors, items, watch_list, watchers, workflows
from features import floor_buffs
from tests.frame_helpers import isolate_temp, make_frame

ROOT = Path(__file__).resolve().parents[1]
HUD = ROOT / "tests/data/hud"


def frame(name):
    img = cv2.imread(str(HUD / name))
    assert img is not None, name
    return img


class EdgeTests(unittest.TestCase):
    def test_already_active_at_start_is_only_a_baseline(self):
        e = buff_zone.Edge()
        self.assertIsNone(e.update(True, 100.0))
        self.assertTrue(e.present)
        self.assertIsNone(e.update(True, 100.5))

    def test_rise_needs_two_frames_and_one_occluded_frame_is_no_edge(self):
        e = buff_zone.Edge()
        e.update(False, 0.0)
        self.assertIsNone(e.update(True, 1.0))        # one hit: not yet
        self.assertIsNone(e.update(False, 1.5))
        self.assertIsNone(e.update(True, 2.0))
        self.assertEqual(e.update(True, 2.5), "rise")
        self.assertIsNone(e.update(False, 3.0))       # a banner hides the icon for a frame
        self.assertIsNone(e.update(True, 3.5))
        self.assertTrue(e.present)

    def test_fall_needs_misses_over_time(self):
        e = buff_zone.Edge()
        e.update(True, 0.0)
        for t in (1.0, 1.2, 1.4, 1.6):                # 4 misses within 0.6 s: too fast
            self.assertIsNone(e.update(False, t))
        self.assertEqual(e.update(False, 2.6), "fall")
        self.assertFalse(e.present)

    def test_a_gap_restarts_the_baseline(self):
        e = buff_zone.Edge()
        e.update(False, 0.0)
        self.assertIsNone(e.update(True, 200.0))      # 200 s later: baseline, no rise
        self.assertTrue(e.present)


class StarBuffStartTests(unittest.TestCase):
    def setUp(self):
        buff_zone.reset()
        self.on = frame("star_gen_buff_active.png")
        self.off = frame("no_star_gen_buff.png")
        self.patches = [mock.patch.object(s, "BUFF_ZONE_MODE", "act", create=True),
                        mock.patch.object(floor_buffs, "buff_parked", return_value=False),
                        mock.patch.object(buff_zone, "bot_log")]
        self.log = [p.start() for p in self.patches][-1]
        self.addCleanup(lambda: [p.stop() for p in self.patches])

    def run_frames(self, imgs, t0=1000.0, dt=0.5):
        return [buff_zone.star_buff_start_detect(make_frame(i, ts=t0 + k * dt))
                for k, i in enumerate(imgs)]

    def test_rising_edge_hits_once_in_act_mode(self):
        out = self.run_frames([self.off, self.off, self.on, self.on, self.on])
        self.assertEqual(out[:3], [None, None, None])
        self.assertEqual(out[3], "star buff started")
        self.assertIsNone(out[4])

    def test_already_active_at_start_does_not_hit(self):
        self.assertEqual(self.run_frames([self.on, self.on, self.on]), [None, None, None])

    def test_no_hit_when_already_parked_or_observing(self):
        with mock.patch.object(floor_buffs, "buff_parked", return_value=True):
            self.assertNotIn("star buff started", self.run_frames([self.off, self.on, self.on]))
        buff_zone.reset()
        with mock.patch.object(s, "BUFF_ZONE_MODE", "observe", create=True):
            self.assertNotIn("star buff started", self.run_frames([self.off, self.on, self.on]))
        buff_zone.reset()
        with mock.patch.object(s, "BUFF_ZONE_MODE", "off", create=True):
            self.assertEqual(self.run_frames([self.off, self.on, self.on]), [None] * 3)

    def over_after(self, imgs):
        """star_buff_over hits, run after star_buff_start on every frame."""
        hits = []
        for k, img in enumerate(imgs):
            f = make_frame(img, ts=1000.0 + k * 0.6)
            buff_zone.star_buff_start_detect(f)
            hits.append(buff_zone.star_buff_over_detect(f))
        return [h for h in hits if h]

    def test_the_end_hits_once_parked_or_not(self):
        run = [self.off, self.on, self.on] + [self.off] * 6
        for parked in (False, True):
            with self.subTest(parked=parked), mock.patch.object(floor_buffs, "buff_parked", return_value=parked):
                buff_zone.reset()
                self.assertEqual(self.over_after(run), ["star buff ended"])

    def test_the_end_does_not_hit_when_observing(self):
        with mock.patch.object(s, "BUFF_ZONE_MODE", "observe", create=True):
            self.assertEqual(self.over_after([self.off, self.on, self.on] + [self.off] * 6), [])

    def test_the_end_queues_the_target_pass(self):
        trigger = next(t for t in cw.WORKFLOWS["target_upgrade"]["triggers"]
                       if t.get("watcher") == "star_buff_over")
        self.assertEqual(trigger["priority"], "urgent")

    def test_zodiac_mismatch_is_logged_not_acted_on(self):
        with mock.patch.object(floors, "on_star_floor", return_value=False):
            self.run_frames([self.off, self.on, self.on])
            self.assertIsNone(buff_zone.star_buff_start_detect(
                make_frame(self.on, ts=1000.0 + 60.0)))
        texts = " ".join(str(c.args[0]) for c in self.log.call_args_list)
        self.assertIn("zodiac box not seen", texts)
        self.assertIn("MISMATCH", texts)
        self.assertTrue(state.buff_zone["mismatch"])

    def test_zodiac_box_seen_confirms(self):
        with mock.patch.object(floors, "on_star_floor", return_value=True):
            self.run_frames([self.off, self.on, self.on])
        texts = " ".join(str(c.args[0]) for c in self.log.call_args_list)
        self.assertIn("zodiac box seen", texts)
        self.assertTrue(state.buff_zone["box"])


class RechargeTests(unittest.TestCase):
    def setUp(self):
        buff_zone.reset()
        self.gray = np.zeros((1600, 900), np.uint8)
        self.patches = [mock.patch.object(s, "BUFF_ZONE_MODE", "act", create=True),
                        mock.patch.object(buff_zone, "bot_log")]
        [p.start() for p in self.patches]
        self.addCleanup(lambda: [p.stop() for p in self.patches])

    def test_inert_without_the_template(self):
        with mock.patch.object(buff_zone, "recharge_template_exists", return_value=False), \
                mock.patch.object(buff_zone, "recharge_visible", return_value=True) as vis:
            for k in range(4):
                self.assertIsNone(buff_zone.recharge_detect(
                    make_frame(None, gray=self.gray, ts=10.0 + k)))
            vis.assert_not_called()

    def test_hits_on_rise_with_a_template(self):
        seq = iter([False, True, True, True])
        with mock.patch.object(buff_zone, "recharge_template_exists", return_value=True), \
                mock.patch.object(buff_zone, "recharge_visible", side_effect=lambda g: next(seq)):
            out = [buff_zone.recharge_detect(make_frame(None, gray=self.gray, ts=10.0 + k))
                   for k in range(4)]
        self.assertEqual(out, [None, None, "bomb recharge buff", None])

    def test_the_buff_zone_mode_does_not_gate_the_hit(self):
        """One switch for the Chaos Totem (docs/SIMPLIFY_PLAN.md S3c): the
        workflow `buff_totem`. The detector hits in every BUFF_ZONE_MODE; the
        workflow's own switch decides whether a totem is used."""
        from config import config_workflows as cw
        for zone_mode in ("off", "observe", "act"):
            buff_zone.reset()
            seq = iter([False, True, True])
            with self.subTest(mode=zone_mode), \
                    mock.patch.object(s, "BUFF_ZONE_MODE", zone_mode, create=True), \
                    mock.patch.object(buff_zone, "recharge_template_exists", return_value=True), \
                    mock.patch.object(buff_zone, "recharge_visible", side_effect=lambda g: next(seq)):
                out = [buff_zone.recharge_detect(make_frame(None, gray=self.gray, ts=10.0 + k))
                       for k in range(3)]
                self.assertEqual(out, [None, None, "bomb recharge buff"])
        triggers = cw.WORKFLOWS["buff_totem"]["triggers"]
        self.assertEqual([t.get("watcher") for t in triggers], ["buff_bomb_recharge"])
        users = [slug for slug, wf in cw.WORKFLOWS.items()
                 if any(t.get("watcher") == "buff_bomb_recharge" for t in wf.get("triggers", ()))]
        self.assertEqual(users, ["buff_totem"])


class FastBuffEndTests(unittest.TestCase):
    def setUp(self):
        self.buff = True
        self.patches = [mock.patch.object(floor_buffs, "buff_parked", return_value=True),
                        mock.patch.object(floor_buffs, "star_buffs_on",
                                          side_effect=lambda g: frozenset({"spawn"} if self.buff else ())),
                        mock.patch.object(s, "BUFF_ZONE_MODE", "act", create=True)]
        [p.start() for p in self.patches]
        self.addCleanup(lambda: [p.stop() for p in self.patches])
        floors.S._buff_misses = 0
        floors.S._buff_miss_since = 0.0
        floors.S._buff_eval_ts = 0.0
        self.gray = np.zeros((10, 10), np.uint8)

    def test_fast_hit_after_four_misses_over_1_5_s(self):
        self.assertIsNone(floor_buffs.star_buff_end_detect(
            make_frame(None, gray=self.gray, ts=100.0)))
        self.buff = False
        out = [floor_buffs.star_buff_end_detect(make_frame(None, gray=self.gray, ts=101.0 + 0.5 * k))
               for k in range(4)]
        self.assertEqual(out[:3], [None, None, None])
        self.assertIn("star buff gone", out[3])

    def test_a_returning_icon_resets_the_count(self):
        self.buff = False
        floor_buffs.star_buff_end_detect(make_frame(None, gray=self.gray, ts=100.0))
        floor_buffs.star_buff_end_detect(make_frame(None, gray=self.gray, ts=100.5))
        self.buff = True
        floor_buffs.star_buff_end_detect(make_frame(None, gray=self.gray, ts=101.0))
        self.assertEqual(floors.S._buff_misses, 0)

    def test_mode_off_keeps_the_old_pace(self):
        self.buff = False
        with mock.patch.object(s, "BUFF_ZONE_MODE", "off", create=True):
            out = [floor_buffs.star_buff_end_detect(
                make_frame(None, gray=self.gray, ts=100.0 + 4.0 * k)) for k in range(3)]
            self.assertEqual(out[:2], [None, None])
            self.assertIn("star buff gone", out[2])
            floors.S._buff_misses = 0
            self.assertIsNone(floor_buffs.star_buff_end_detect(
                make_frame(None, gray=self.gray, ts=112.5)))   # < 4 s after the last look


REAL_SUPER_STAR_BUFF = floor_buffs.super_star_buff


class CoveredColumnTests(unittest.TestCase):
    """2027-01-02 02:36:04 and 02:52:55: a "You found a Dino Pet Polychrome
    Shard!" box hid the Super Star icon with 1:06 and 3:02 left, and the bot
    left the star floor. Real frames, only the left part kept."""
    COVERED = ("buff_column_covered_both.png", "buff_column_covered_sliding.png")

    def setUp(self):
        buff_zone.reset()
        self.addCleanup(buff_zone.reset)
        floors.S._buff_misses, floors.S._buff_miss_since = 0, 0.0
        self.on, self.off = frame("buff_column_12_rows.png"), frame("no_star_gen_buff.png")
        for p in (mock.patch.object(s, "BUFF_ZONE_MODE", "act", create=True),
                  mock.patch.object(floor_buffs, "buff_parked", return_value=True),
                  mock.patch.object(floor_buffs, "wanted_buffs", return_value=frozenset({"super"})),
                  mock.patch.object(buff_zone, "bot_log"), mock.patch.object(floor_buffs, "bot_log"),
                  mock.patch.object(state, "buff_frame_ts", 0.0),
                  mock.patch.object(state, "exp_buff_seen_ts", 0.0),
                  mock.patch.object(state, "star_buff_seen_ts", 0.0),
                  mock.patch.object(state, "star_buffs_seen", {})):
            p.start()
            self.addCleanup(p.stop)

    def hits(self, imgs, t0=1000.0):
        """What the buff watchers say on these frames, 0.5 s apart."""
        out = []
        for k, img in enumerate(imgs):
            f = make_frame(img, ts=t0 + 0.5 * k)
            buff_zone.star_buff_start_detect(f)
            out += [buff_zone.star_buff_over_detect(f), floor_buffs.star_buff_end_detect(f),
                    buff_zone.recharge_detect(f)]
            buff_zone.exp_buff_detect(f)
        return [h for h in out if h]

    def test_only_covered_columns_are_covered(self):
        for path in sorted(HUD.glob("*.png")):
            self.assertEqual(floor_buffs.column_covered(cv2.imread(str(path))), path.name in self.COVERED, path.name)
        self.assertFalse(floor_buffs.column_covered(None))
        self.assertFalse(floor_buffs.column_covered(np.zeros((1600, 900), np.uint8)))

    def test_a_message_over_the_column_ends_no_buff(self):
        for name in self.COVERED:
            with self.subTest(name):
                buff_zone.reset()
                covered = frame(name)
                self.assertEqual(self.hits([self.on] * 3 + [covered] * 40 + [self.on] * 3), [])
                self.assertTrue(buff_zone._star.present and buff_zone._exp.present)
                # 20 s covered: past BUFF_SEEN_S, and the belief holds too
                self.hits([self.on] * 3 + [covered] * 40, t0=2000.0)
                self.assertTrue(floor_buffs.star_buff_active(2021.0, {"super"}))

    def test_an_end_behind_the_message_is_seen_afterwards(self):
        covered = frame(self.COVERED[0])
        out = self.hits([self.on] * 3 + [covered] * 10 + [self.off] * 6)
        self.assertIn("star buff ended", out)
        self.assertTrue(any("star buff gone" in h for h in out))

    def test_a_column_covered_for_a_minute_is_a_gap(self):
        edge = buff_zone.Edge()
        edge.update(True, 0.0)
        for t in range(1, 70):
            self.assertIsNone(edge.update(False, float(t), covered=True))
        self.assertEqual(edge.update(False, 70.0), "fall")


class SuperStarTemplateTests(unittest.TestCase):
    """images/workflows/hud/super_star_buff_tpl.png, cut 2026-12-11 15:4x from a
    live frame (floor 9, 0:49 left). Matches 1.00 on saved stream frames with
    the buff and <= 0.58 on 480 others (temp/catch_debug, temp/buffzone)."""
    HUD = Path(__file__).parent / "data" / "hud"

    def gray(self, name):
        img = cv2.imread(str(self.HUD / name), cv2.IMREAD_GRAYSCALE)
        self.assertIsNotNone(img, name)
        return img

    def setUp(self):
        floors.S._super_tpl.update({"ts": 0.0, "exists": False, "warned": False})

    def test_template_exists(self):
        self.assertTrue(floor_buffs.super_star_template_exists())

    def test_super_star_frames(self):
        for name in ("super_star_buff_floor9.png", "super_star_with_telescope_and_autocatch.png"):
            g = self.gray(name)
            self.assertTrue(floor_buffs.super_star_buff(g), name)
            self.assertTrue(floor_buffs.star_buff(g), name)

    def test_a_full_column_of_12_rows(self):
        """Owner 2027-01-02: the bot left the star floor during the Super Star
        buff. Bomb Recharge had pushed its icon below y 1000, where the search
        ended. Real frame of 2027-01-01 (only the column kept), icon in row 11."""
        g = self.gray("buff_column_12_rows.png")
        self.assertEqual(floor_buffs.star_buffs_on(g), {"spawn", "super"})
        self.assertTrue(floor_buffs.exp_buff(g))

    def test_every_buff_is_found_in_every_row(self):
        """The same icon in rows 1 to 14: no reader may stop above the others."""
        hud = Path(floor_buffs.IMG_DIR) / "workflows" / "hud"
        readers = {"super_star_buff_tpl.png": floor_buffs.super_star_buff,
                   "star_gen_buff_tpl.png": floor_buffs.telescope_buff,
                   "exp_3x_buff_tpl.png": floor_buffs.exp_buff,
                   "starburst_buff_tpl.png": floor_buffs.starburst_buff,
                   "bomb_recharge_buff_tpl.png": buff_zone.recharge_visible}
        for name, reader in readers.items():
            icon = cv2.imread(str(hud / name), cv2.IMREAD_GRAYSCALE)
            h, w = icon.shape
            for row in range(14):
                y = 622 + row * 38
                g = np.zeros((1600, 900), np.uint8)
                g[y:y + h, 14:14 + w] = icon
                with self.subTest(icon=name, row=row + 1):
                    self.assertTrue(reader(g))

    def test_frames_without_it(self):
        for name in ("star_gen_buff_active.png", "no_star_gen_buff.png", "bomb_recharge_buff_active.png"):
            self.assertFalse(floor_buffs.super_star_buff(self.gray(name)), name)


class SuperStarBuffTests(unittest.TestCase):
    """Owner 2026-12-11: the 3x Super Star buff counts as the star buff: either
    icon is "on", both absent is "off" (with the usual debounce)."""

    def setUp(self):
        isolate_temp(self, "super-star-buff-")
        buff_zone.reset()
        self.tele = False
        self.sup = False
        self.gray = np.zeros((1600, 900), np.uint8)
        self.patches = [mock.patch.object(floor_buffs, "telescope_buff", side_effect=lambda g: self.tele),
                        mock.patch.object(floor_buffs, "super_star_buff", side_effect=lambda g: self.sup),
                        mock.patch.object(floors, "on_star_floor", return_value=True),
                        mock.patch.object(floor_buffs, "buff_parked", return_value=False),
                        mock.patch.object(s, "BUFF_ZONE_MODE", "act", create=True),
                        mock.patch.object(buff_zone, "bot_log")]
        [p.start() for p in self.patches]
        self.addCleanup(lambda: [p.stop() for p in self.patches])
        floors.S._buff_misses = 0
        floors.S._buff_miss_since = 0.0
        floors.S._buff_eval_ts = 0.0

    def test_star_buff_is_either_icon(self):
        for tele, sup, want in ((False, False, False), (True, False, True),
                                (False, True, True), (True, True, True)):
            self.tele, self.sup = tele, sup
            self.assertEqual(floor_buffs.star_buff(self.gray), want, (tele, sup))

    def test_super_star_alone_starts_the_buff(self):
        out = []
        for k, sup in enumerate((False, False, True, True, True)):
            self.sup = sup
            out.append(buff_zone.star_buff_start_detect(
                make_frame(None, gray=self.gray, ts=1000.0 + 0.5 * k)))
        self.assertEqual(out, [None, None, None, "star buff started", None])

    def test_buff_stays_on_while_either_remains_and_falls_when_both_are_gone(self):
        self.tele = True
        buff_zone.star_buff_start_detect(make_frame(None, gray=self.gray, ts=1000.0))      # baseline: on
        self.tele, self.sup = False, True                              # telescope ends, super star runs
        for k in range(8):
            buff_zone.star_buff_start_detect(make_frame(None, gray=self.gray, ts=1001.0 + 0.5 * k))
        self.assertTrue(buff_zone._star.present)
        self.sup = False                                               # both absent now
        for k in range(3):
            buff_zone.star_buff_start_detect(make_frame(None, gray=self.gray, ts=1010.0 + 0.5 * k))
        self.assertTrue(buff_zone._star.present)                       # debounce: 4 misses over 1.5 s
        buff_zone.star_buff_start_detect(make_frame(None, gray=self.gray, ts=1012.0))
        self.assertFalse(buff_zone._star.present)

    def _saw_the_buff(self, ts):
        for name in ("star_buff_seen_ts", "star_buffs_seen"):
            self.addCleanup(setattr, state, name, getattr(state, name))
        state.star_buff_seen_ts, state.star_buffs_seen = ts, {"spawn": ts}

    def test_the_fall_clears_the_last_sighting_so_the_buff_is_over_at_once(self):
        # 2026-12-27 15:17:15: "star buff ended after 9s" and
        # "star_park -> moved to floor 59 (was None)" share a second. The
        # BUFF_SEEN_S grace exists for a missed look, but this edge needed
        # four frames without either icon over 1.5 s, so the buff is over --
        # and `release_buff_park` only clears the sighting when the bot was
        # parked, which it was not here ("was None").
        self.tele = True
        buff_zone.star_buff_start_detect(make_frame(None, gray=self.gray, ts=1000.0))
        self.tele = False
        self._saw_the_buff(1009.0)                       # last seen 1 s before the edge
        self.assertTrue(floor_buffs.star_buff_active(1010.0))
        for k in range(4):
            buff_zone.star_buff_start_detect(make_frame(None, gray=self.gray, ts=1010.0 + 0.5 * k))
        self.assertFalse(buff_zone._star.present)        # the edge fired
        self.assertEqual(state.star_buff_seen_ts, 0.0)
        self.assertFalse(floor_buffs.star_buff_active(1011.5))
        self.assertFalse(floor_buffs.star_buff_active(1012.0))

    def test_a_gap_fall_keeps_the_last_sighting(self):
        # Across a frame gap the icon's absence is unobserved menu time, not
        # an observed end, so the grace must stand: the bot may come back to
        # the mine with the buff still running.
        self.tele = True
        buff_zone.star_buff_start_detect(make_frame(None, gray=self.gray, ts=1000.0))
        self.tele = False
        self._saw_the_buff(1009.0)
        buff_zone.star_buff_start_detect(make_frame(None, gray=self.gray, ts=1300.0))
        self.assertEqual(buff_zone._star.gap_fall_s, 300.0)
        self.assertEqual(state.star_buff_seen_ts, 1009.0)

    def test_fast_end_waits_for_both_icons_to_go(self):
        with mock.patch.object(floor_buffs, "buff_parked", return_value=True):
            self.tele, self.sup = False, True                          # only the super star shows
            out = [floor_buffs.star_buff_end_detect(
                make_frame(None, gray=self.gray, ts=100.0 + 0.5 * k)) for k in range(8)]
            self.assertEqual(out, [None] * 8)
            self.sup = False
            out = [floor_buffs.star_buff_end_detect(
                make_frame(None, gray=self.gray, ts=110.0 + 0.5 * k)) for k in range(4)]
            self.assertEqual(out[:3], [None, None, None])
            self.assertIn("star buff gone", out[3])

    def test_missing_template_is_absent_and_logged_once(self):
        floors.S._super_tpl.update(ts=0.0, exists=False, warned=False)
        self.addCleanup(lambda: floors.S._super_tpl.update(ts=0.0, exists=False, warned=False))
        with mock.patch.object(floor_buffs.os.path, "exists", return_value=False), \
                mock.patch.object(floor_buffs, "bot_log") as log, \
                mock.patch.object(floor_buffs, "_found", return_value={"found": True}) as found:
            self.assertFalse(REAL_SUPER_STAR_BUFF(self.gray))
            self.assertFalse(REAL_SUPER_STAR_BUFF(self.gray))
            found.assert_not_called()
            self.assertEqual(log.call_count, 1)
            self.assertIn("super star", str(log.call_args.args[0]))

    def test_template_present_uses_the_match(self):
        floors.S._super_tpl.update(ts=0.0, exists=False, warned=False)
        self.addCleanup(lambda: floors.S._super_tpl.update(ts=0.0, exists=False, warned=False))
        with mock.patch.object(floor_buffs.os.path, "exists", return_value=True), \
                mock.patch.object(floor_buffs, "_found", return_value={"found": True}) as found:
            self.assertTrue(REAL_SUPER_STAR_BUFF(self.gray))
            self.assertEqual(found.call_args.args[1], floor_buffs.SUPER_STAR_BUFF)

    def test_telescope_frames_unchanged(self):
        """Real frames: the telescope behaviour is the same with the super star template missing."""
        for p in self.patches[:2]:
            p.stop()
        self.addCleanup(lambda: [p.start() for p in self.patches[:2]])
        with mock.patch.object(floor_buffs, "super_star_template_exists", return_value=False):
            for name, want in (("star_gen_buff_active.png", True), ("no_star_gen_buff.png", False)):
                gray = cv2.cvtColor(frame(name), cv2.COLOR_BGR2GRAY)
                self.assertEqual(floor_buffs.star_buff(gray), want, name)


class WatcherWiringTests(unittest.TestCase):
    def test_watch_list_values_and_triggers(self):
        start = watch_list.get("star_buff_start")
        self.assertEqual((start.needs_mine, start.every_s), (True, 0.0))
        start_trigger = next(t for t in cw.WORKFLOWS["floor_manager"]["triggers"]
                             if t.get("watcher") == "star_buff_start")
        self.assertEqual((start_trigger["priority"], start_trigger["expires_s"], start_trigger["cooldown_s"]),
                         ("urgent", 60.0, 30.0))
        rech = watch_list.get("buff_bomb_recharge")
        self.assertEqual((rech.needs_mine, rech.every_s), (True, 0.0))
        self.assertEqual(cw.WORKFLOWS["buff_totem"]["triggers"],
                         [{"watcher": "buff_bomb_recharge", "priority": "urgent",
                           "expires_s": 45.0, "cooldown_s": 30.0}])
        self.assertEqual(watch_list.get("buff_zone_capture").every_s, 1.0)

    def test_rising_edge_reports_the_watcher_hit(self):
        buff_zone.reset()
        w = watch_list.get("star_buff_start")
        on, off = frame("star_gen_buff_active.png"), frame("no_star_gen_buff.png")
        hits = []
        with mock.patch.object(watchers.state, "game_running", True), \
                mock.patch.object(s, "BUFF_ZONE_MODE", "act", create=True), \
                mock.patch.object(floor_buffs, "buff_parked", return_value=False), \
                mock.patch.object(buff_zone, "bot_log"), mock.patch("features.watchers.bot_log"), \
                mock.patch.object(workflows, "on_watcher_hit",
                                  side_effect=lambda name, hit: hits.append(name)):
            for k, img in enumerate([off, on, on, on, on]):
                ts = 500.0 + k
                gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                watchers.run([w], make_frame(img, gray=gray, ts=ts), now=ts)
        self.assertEqual(hits.count("star_buff_start"), 1)   # the detector reports a rising edge once


class CaptureTests(unittest.TestCase):
    def setUp(self):
        buff_zone.reset()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.patches = [mock.patch.object(s, "BUFF_ZONE_MODE", "observe", create=True),
                        mock.patch.object(s, "TEMP_DIR", Path(self.tmp.name), create=True),
                        mock.patch.object(buff_zone, "bot_log")]
        [p.start() for p in self.patches]
        self.addCleanup(lambda: [p.stop() for p in self.patches])

    @staticmethod
    def column(rows):
        img = np.full((1600, 900, 3), 120, np.uint8)
        for y in rows:
            img[y:y + 36, 0:60] = (25, 20, 15)
        return img

    def test_saves_on_a_changed_row_set_only(self):
        a, b = self.column([620, 670]), self.column([620, 670, 720])
        t = 1000.0
        for img in (a, a, b, b, b):
            buff_zone.capture_detect(make_frame(img, ts=t))
            t += 2.0
        files = sorted(os.listdir(os.path.join(self.tmp.name, "buffzone")))
        self.assertEqual(len(files), 2)
        self.assertTrue(files[0].startswith("column_") and files[1].startswith("full_"))

    def test_a_single_flicker_saves_nothing(self):
        a, b = self.column([620]), self.column([620, 670])
        t = 1000.0
        for img in (a, a, b, a, a):
            buff_zone.capture_detect(make_frame(img, ts=t))
            t += 2.0
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "buffzone")))

    def test_off_mode_does_nothing(self):
        with mock.patch.object(s, "BUFF_ZONE_MODE", "off", create=True):
            buff_zone.capture_detect(make_frame(self.column([620]), ts=1.0))
        self.assertIsNone(buff_zone._cap["sig"])


class UseItemsFlagsTests(unittest.TestCase):
    def test_step_flags_override_items_enabled_and_throttle(self):
        wf = {"name": "t"}
        with mock.patch.object(s, "ITEMS_ENABLED", False, create=True), \
                mock.patch.object(workflows, "_log_step"), \
                mock.patch.object(items, "use_items", return_value=["chaos_totem"]) as use:
            workflows._step_use_items({"items": "chaos_totem"}, wf)
            use.assert_not_called()
            workflows._step_use_items({"items": "chaos_totem", "ignore_items_enabled": True,
                                       "ignore_throttle": True}, wf)
            self.assertTrue(use.call_args.kwargs["ignore_throttle"])

    def test_ignore_throttle_skips_the_due_filter(self):
        with mock.patch.object(items, "_due", return_value=[]) as due, \
                mock.patch.object(items, "_templates", {"x": 1}), \
                mock.patch.object(items, "_open_bag", side_effect=items._Abort("stop")) as opened, \
                mock.patch.object(items, "_close_bag"), mock.patch.object(items, "_log"):
            self.assertEqual(items.use_items(["chaos_totem"], ignore_throttle=False), [])
            opened.assert_not_called()
            items.use_items(["chaos_totem"], ignore_throttle=True)
            opened.assert_called_once()
            self.assertEqual(due.call_count, 1)


class DefinitionTests(unittest.TestCase):
    def test_buff_totem_workflow_validates_and_uses_one_totem(self):
        defs = cw.load_workflow_definitions()
        wf = defs["buff_totem"] if "buff_totem" in defs else cw.WORKFLOWS["buff_totem"]
        self.assertTrue(wf["enabled_default"])
        self.assertEqual(wf["triggers"], [{"watcher": "buff_bomb_recharge", "priority": "urgent",
                                           "expires_s": 45.0, "cooldown_s": 30.0}])
        use = [st for st in wf["steps"] if st["type"] == "use_items"]
        self.assertEqual(len(use), 1)
        self.assertEqual(use[0]["items"], "chaos_totem")
        self.assertTrue(use[0]["ignore_items_enabled"] and use[0]["ignore_throttle"])
        labels = [st.get("label") for st in wf["steps"] if st["type"] == "read_metrics"]
        self.assertEqual(labels, ["buffzone_before", "buffzone_after"])

    def test_setting_is_registered_live_and_acting_by_default(self):
        setting = next(x for x in registry.SETTINGS if x.key == "BUFF_ZONE_MODE") \
            if hasattr(registry, "SETTINGS") else None
        if setting is not None:
            self.assertEqual(setting.default, "act")
            self.assertEqual(tuple(setting.choices), ("off", "observe", "act"))
        self.assertIn("BUFF_ZONE_MODE", registry.LIVE_KEYS)
        self.assertEqual(getattr(s, "BUFF_ZONE_MODE"), "act")


class RechargeTemplateTests(unittest.TestCase):
    """Real frames 2026-12-10 22:58 on saturn: the 10x Bomb Recharge row (Elixir,
    0:57 left) and the same column a minute later without it (2x Exp, star)."""

    def test_template_exists_and_matches_the_buff_row(self):
        self.assertTrue(os.path.exists(os.path.join(buff_zone.IMG_DIR, buff_zone.RECHARGE_TPL)))
        gray = cv2.cvtColor(frame("bomb_recharge_buff_active.png"), cv2.COLOR_BGR2GRAY)
        self.assertTrue(buff_zone.recharge_visible(gray))

    def test_template_ignores_other_buff_rows(self):
        for name in ("bomb_recharge_buff_absent.png", "star_gen_buff_active.png", "no_star_gen_buff.png"):
            gray = cv2.cvtColor(frame(name), cv2.COLOR_BGR2GRAY)
            self.assertFalse(buff_zone.recharge_visible(gray), name)



class Exp3xTemplateTests(unittest.TestCase):
    """images/workflows/hud/exp_3x_buff_tpl.png (Elixir 3x Experience buff,
    owner 2026-12-11 "grab shot, get exp gain template"), cut from a live frame
    (floor 58, 1:22 left, third buff row) as im[656:685, 14:43]. Scores 1.00 on screenshots and
    >= 0.81 on star stream frames with the buff in any row, <= 0.57 on 1,516 other saved frames
    (temp/catch_debug, temp/buffzone). Used by floor_buffs.exp_buff (ExpBuffDetectorTests below)."""
    HUD = Path(__file__).parent / "data" / "hud"
    TPL = Path(__file__).parent.parent / "images" / "workflows" / "hud" / "exp_3x_buff_tpl.png"

    def score(self, name):
        img = cv2.imread(str(self.HUD / name), cv2.IMREAD_GRAYSCALE)
        tpl = cv2.imread(str(self.TPL), cv2.IMREAD_GRAYSCALE)
        self.assertIsNotNone(img, name)
        self.assertIsNotNone(tpl)
        return cv2.minMaxLoc(cv2.matchTemplate(img[500:900, 0:200], tpl, cv2.TM_CCOEFF_NORMED))[1]

    def test_buff_frames(self):
        for name in ("exp_3x_buff_floor58.png", "exp_3x_buff_row2.png"):
            self.assertGreater(self.score(name), 0.8, name)

    def test_frames_without_it(self):
        for name in ("super_star_buff_floor9.png", "star_gen_buff_active.png", "no_star_gen_buff.png",
                     "bomb_recharge_buff_active.png"):
            self.assertLess(self.score(name), 0.7, name)

class ExpBuffDetectorTests(unittest.TestCase):
    """floor_buffs.exp_buff / note_buffs and the exp_buff watcher (owner 2026-12-11)."""
    NONE = ("super_star_buff_floor9.png", "star_gen_buff_active.png", "no_star_gen_buff.png",
            "bomb_recharge_buff_active.png", "bomb_recharge_buff_absent.png",
            "super_star_with_telescope_and_autocatch.png")

    def setUp(self):
        buff_zone.reset()
        self.patches = [mock.patch.object(state, "buff_frame_ts", 0.0, create=True),
                        mock.patch.object(state, "exp_buff_seen_ts", 0.0, create=True),
                        mock.patch.object(state, "star_buff_seen_ts", 0.0, create=True),
                        mock.patch.object(s, "BUFF_ZONE_MODE", "act", create=True),
                        mock.patch.object(floors.S, "_applied", None),
                        mock.patch.object(buff_zone, "bot_log")]
        self.log = [p.start() for p in self.patches][-1]
        self.addCleanup(lambda: [p.stop() for p in self.patches])

    @staticmethod
    def gray(name):
        return cv2.cvtColor(frame(name), cv2.COLOR_BGR2GRAY)

    def test_buff_fixtures(self):
        for name in ("exp_3x_buff_floor58.png", "exp_3x_buff_row2.png"):
            self.assertTrue(floor_buffs.exp_buff(self.gray(name)), name)

    def test_frames_without_it(self):
        for name in self.NONE:
            self.assertFalse(floor_buffs.exp_buff(self.gray(name)), name)

    def test_note_buffs_and_staleness(self):
        exp, _star = floor_buffs.note_buffs(self.gray("exp_3x_buff_floor58.png"), now=100.0)
        self.assertTrue(exp)
        self.assertTrue(floor_buffs.exp_buff_active(100.0))
        floor_buffs.note_buffs(self.gray("no_star_gen_buff.png"), now=104.0)    # a missed frame or two
        self.assertTrue(floor_buffs.exp_buff_active(105.0))
        self.assertTrue(floor_buffs.buff_frame_fresh(105.0))
        self.assertFalse(floor_buffs.exp_buff_active(100.0 + floor_buffs.BUFF_SEEN_S + 0.5))
        self.assertFalse(floor_buffs.star_buff_active(105.0))
        floor_buffs.note_buffs(self.gray("star_gen_buff_active.png"), now=106.0)
        self.assertTrue(floor_buffs.star_buff_active(106.0))

    def test_a_menu_over_the_mine_does_not_end_the_star_buff(self):
        """2026-12-29 04:39:49: a menu hid the buff column for 40 s; the star
        park fell back to `climb` and the miner left the star floor."""
        floor_buffs.note_buffs(self.gray("star_gen_buff_active.png"), now=100.0)
        for now in (110.0, 110.5, 121.0, 140.0):
            self.assertTrue(floor_buffs.star_buff_active(now), now)
        self.assertFalse(floor_buffs.star_buff_seen_recently(121.0))      # no new move on it
        self.assertFalse(floor_buffs.star_buff_active(100.0 + floor_buffs.BUFF_HIDDEN_MAX_S + 1))

    def test_a_missed_frame_before_the_menu_does_not_end_it_either(self):
        floor_buffs.note_buffs(self.gray("star_gen_buff_active.png"), now=100.0)
        floor_buffs.note_buffs(self.gray("no_star_gen_buff.png"), now=100.4)
        for now in (110.2, 111.0, 130.0):
            self.assertTrue(floor_buffs.star_buff_active(now), now)

    def test_a_visible_column_without_the_icon_ends_the_star_buff(self):
        floor_buffs.note_buffs(self.gray("star_gen_buff_active.png"), now=100.0)
        for k in range(1, 12):
            floor_buffs.note_buffs(self.gray("no_star_gen_buff.png"), now=100.0 + k)
        self.assertFalse(floor_buffs.star_buff_active(111.0))
        # and when it ended behind the menu: the first look afterwards says so
        floor_buffs.note_buffs(self.gray("star_gen_buff_active.png"), now=200.0)
        self.assertTrue(floor_buffs.star_buff_active(240.0))
        floor_buffs.note_buffs(self.gray("no_star_gen_buff.png"), now=241.0)
        self.assertFalse(floor_buffs.star_buff_active(241.0))

    def test_the_rising_edge_is_logged_and_queues_nothing(self):
        """The detector keeps the buff state fresh and logs the start; it never
        hits, so no floor manager run is queued for the buff."""
        on, off = frame("exp_3x_buff_floor58.png"), frame("no_star_gen_buff.png")
        out = [buff_zone.exp_buff_detect(make_frame(i, ts=1000.0 + k))
               for k, i in enumerate([off, on, on, on])]
        self.assertEqual(out, [None, None, None, None])
        texts = [str(c.args[0]) for c in self.log.call_args_list]
        self.assertEqual(sum("3x Experience buff started" in t for t in texts), 1)
        self.assertGreater(state.exp_buff_seen_ts, 0.0)

    def test_mode_off_does_nothing(self):
        with mock.patch.object(s, "BUFF_ZONE_MODE", "off", create=True):
            self.assertIsNone(buff_zone.exp_buff_detect(
                make_frame(frame("exp_3x_buff_floor58.png"), ts=10.0)))
        self.assertEqual(state.exp_buff_seen_ts, 0.0)

    def test_in_the_watch_list_and_no_workflow_triggers_on_it(self):
        """The watcher keeps the buff state fresh for the prestige hold on every
        frame. It never hits, so the floor manager's trigger on it was removed."""
        w = watch_list.get("exp_buff")
        self.assertEqual((w.needs_mine, w.every_s), (True, 0.0))
        for slug, workflow in cw.WORKFLOWS.items():
            self.assertFalse([t for t in workflow.get("triggers", ())
                              if t.get("watcher") == "exp_buff"], slug)


class StarburstTests(unittest.TestCase):
    """Owner 2026-12-18: the Starburst drone fuel buff catches stars itself, so
    the star logic is skipped while it runs (mode act only)."""

    OTHERS = ("exp_3x_buff_floor58.png", "exp_3x_buff_row2.png", "no_star_gen_buff.png",
              "star_gen_buff_active.png", "super_star_buff_floor9.png",
              "super_star_with_telescope_and_autocatch.png", "bomb_recharge_buff_active.png")

    def setUp(self):
        buff_zone.reset()
        self.addCleanup(buff_zone.reset)
        self.raw = True
        for p in (mock.patch.object(buff_zone, "bot_log"),
                  mock.patch.object(s, "BUFF_ZONE_MODE", "act", create=True)):
            p.start()
            self.addCleanup(p.stop)
        self.gray = np.zeros((10, 10), np.uint8)

    @staticmethod
    def gray_of(name):
        return cv2.cvtColor(frame(name), cv2.COLOR_BGR2GRAY)

    def test_the_template_finds_the_icon_and_nothing_else(self):
        self.assertTrue(floor_buffs.starburst_buff(self.gray_of("starburst_buff_active.png")))
        for name in self.OTHERS:
            self.assertFalse(floor_buffs.starburst_buff(self.gray_of(name)), name)

    def run_detect(self, values, start=100.0, step=0.5):
        with mock.patch.object(floor_buffs, "starburst_buff", side_effect=lambda g: values.pop(0)):
            n = len(values)
            for k in range(n):
                buff_zone.starburst_detect(
                    make_frame(None, gray=self.gray, ts=start + step * k))

    def test_a_buff_already_on_at_start_skips_stars_at_once(self):
        self.run_detect([True])
        self.assertTrue(state.starburst_buff_on)
        self.assertTrue(buff_zone.skip_stars())
        self.assertTrue(state.buff_zone["starburst"])

    def test_rise_needs_two_frames_and_fall_four_misses_over_1_5_s(self):
        self.run_detect([False, True])
        self.assertFalse(buff_zone.skip_stars())
        self.run_detect([True], start=101.0)
        self.assertTrue(buff_zone.skip_stars())
        self.run_detect([False, False, False], start=101.5)
        self.assertTrue(buff_zone.skip_stars(), "a banner over the column is not the end")
        self.run_detect([False], start=103.0)
        self.assertFalse(buff_zone.skip_stars())

    def test_observe_tracks_the_buff_but_keeps_the_star_logic(self):
        with mock.patch.object(s, "BUFF_ZONE_MODE", "observe", create=True):
            self.run_detect([True])
            self.assertTrue(state.starburst_buff_on)
            self.assertFalse(buff_zone.skip_stars())

    def test_mode_off_clears_the_state(self):
        self.run_detect([True])
        with mock.patch.object(s, "BUFF_ZONE_MODE", "off", create=True):
            buff_zone.starburst_detect(make_frame(None, gray=self.gray, ts=101.0))
            self.assertFalse(state.starburst_buff_on)
            self.assertFalse(buff_zone.skip_stars())

    def test_the_watcher_runs_on_every_mine_frame(self):
        w = watch_list.get("starburst_buff")
        self.assertEqual((w.every_s, w.needs_mine), (0.0, True))
        self.assertFalse(any(t.get("watcher") == "starburst_buff"
                             for wf in cw.WORKFLOWS.values() for t in wf.get("triggers", [])))


if __name__ == "__main__":
    unittest.main()


class GapFallTests(unittest.TestCase):
    """A buff that ends while the frame loop is not feeding this watcher must
    still produce a "fall".

    Live defect, 2026-12-27: the gap branch adopted the new raw value
    silently, so the end was dropped, the caller never cleared its rise_ts,
    and no later "rise" could be logged. The star buff read "running" for
    21.6 min and then logged a SECOND "started" with no end between them --
    impossible for an edge tracker. run_review counts rising edges, so two
    runs reported "stars: 0 buff(s)" while the game granted buffs normally."""

    def test_a_buff_gone_after_a_gap_falls(self):
        e = buff_zone.Edge()
        e.update(True, 0.0)
        self.assertTrue(e.present)
        self.assertEqual(e.update(False, 300.0), "fall")
        self.assertFalse(e.present)
        self.assertEqual(e.gap_fall_s, 300.0)

    def test_a_buff_still_there_after_a_gap_is_no_edge(self):
        # Nothing ended, so nothing to report; the baseline just restarts.
        e = buff_zone.Edge()
        e.update(True, 0.0)
        self.assertIsNone(e.update(True, 300.0))
        self.assertTrue(e.present)
        self.assertEqual(e.gap_fall_s, 0.0)

    def test_a_buff_absent_before_the_gap_is_still_only_a_baseline(self):
        # Unchanged behaviour: we cannot tell a rise from a buff that was
        # already running, so adopting it quietly is right here.
        e = buff_zone.Edge()
        e.update(False, 0.0)
        self.assertIsNone(e.update(True, 300.0))
        self.assertTrue(e.present)

    def test_a_rise_can_follow_a_gap_fall(self):
        # The actual symptom: before the fix no rise could ever follow,
        # because present stayed True.
        e = buff_zone.Edge()
        e.update(True, 0.0)
        self.assertEqual(e.update(False, 300.0), "fall")
        self.assertIsNone(e.update(True, 300.5))
        self.assertEqual(e.update(True, 301.0), "rise")

    def test_gap_fall_s_does_not_leak_into_a_later_ordinary_fall(self):
        e = buff_zone.Edge()
        e.update(True, 0.0)
        self.assertEqual(e.update(False, 300.0), "fall")
        self.assertEqual(e.gap_fall_s, 300.0)
        self.assertIsNone(e.update(True, 300.5))
        self.assertEqual(e.update(True, 301.0), "rise")
        self.assertEqual(e.gap_fall_s, 0.0, "a real fall must not look gap-inferred")
        for t in (302.0, 302.5, 303.0, 304.0):
            e.update(False, t)
        self.assertFalse(e.present)
        self.assertEqual(e.gap_fall_s, 0.0)


class GapFallLoggingTests(StarBuffStartTests):
    """The gap-inferred end must not be given a duration: rise_ts predates the
    gap, so it would count menu time as buff time (the live 1051s)."""

    def _logged(self):
        return " | ".join(str(c.args[0]) for c in self.log.call_args_list if c.args)

    def test_the_end_is_logged_without_a_duration_and_no_metric(self):
        with mock.patch("features.metrics.record") as rec:
            self.run_frames([self.off, self.on, self.on])        # buff starts
            buff_zone.star_buff_start_detect(make_frame(self.off, ts=1000.0 + 400))
            msg = self._logged()
            self.assertIn("gap in frames", msg)
            self.assertIn("duration unknown", msg)
            self.assertNotIn("ended after", msg)
            self.assertFalse([c for c in rec.call_args_list
                              if c.args and c.args[0] == "buffzone_star_seconds"],
                             "a gap-inferred end has no usable duration")

    def test_the_pre_gap_time_is_what_was_seen_not_the_span_across_the_gap(self):
        # Frames at 1000.0 .. 1004.0 (dt 0.5): the rise fires on the second
        # consecutive hit (1001.0) and the last frame to see the icon is at
        # 1004.0, so 3s of running was actually observed. The absent frame
        # lands at 1400.0, making the gap 396s and `now - rise_ts` 399s.
        # Reporting 399s would claim the whole menu as buff time -- the exact
        # inflation the comment above the log line warns about.
        self.run_frames([self.off] + [self.on] * 8)
        buff_zone.star_buff_start_detect(make_frame(self.off, ts=1400.0))
        msg = self._logged()
        self.assertIn("seen running 3s before the gap", msg)
        self.assertNotIn("399", msg)

    def test_an_ordinary_end_still_reports_its_duration_and_metric(self):
        # The guard must not suppress the normal path.
        with mock.patch("features.metrics.record") as rec:
            self.run_frames([self.off, self.on, self.on])
            for k, t in enumerate((2.0, 2.5, 3.0, 4.0)):
                buff_zone.star_buff_start_detect(make_frame(self.off, ts=1000.0 + t))
            msg = self._logged()
            self.assertIn("ended after", msg)
            self.assertNotIn("gap in frames", msg)
            self.assertTrue([c for c in rec.call_args_list
                             if c.args and c.args[0] == "buffzone_star_seconds"])
