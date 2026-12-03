"""Floor tracking (features/detect_floor.py): events, persistence, profile
matching on real frames, and the floor_* workflow conditions."""
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch

import cv2
import numpy as np

import config.app_state as state
import config.settings as s
from features import detect_floor as df
from features import workflows

DATA = Path(__file__).parent / "data"
# The "6" in this file name is the rock counter, not the floor: Magma with
# Topaz and Obsidian is floor 15 or 16. Within these tests it is a stand-in.
FLOOR6 = DATA / "floors" / "mine_floor6_no_sign.png"
FLOOR44 = DATA / "floors" / "mine_deepest_floor.png"         # Deep Sea, floor 44 (box 234)
FLOOR18 = DATA / "floors" / "mine_floor_not_deepest.png"     # Magma, Obsidian/Demonite 50/50
FLOOR27 = DATA / "floors" / "mine_floor27_space.png"         # Space (scrolling background)
REPO = Path(__file__).resolve().parents[1]


def _img(path):
    img = cv2.imread(str(path))
    assert img is not None, path
    return img


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.img_dir = tempfile.TemporaryDirectory()
        self.patches = [patch.object(s, "TEMP_DIR", Path(self.tmp.name)),
                        patch.object(s, "IMG_DIR", Path(self.img_dir.name)),
                        patch.object(df, "bot_log", lambda *a, **k: None)]
        for p in self.patches:
            p.start()
        self.saved = {k: getattr(state, k) for k in (
            "current_floor", "current_floor_ts", "current_floor_source", "current_floor_stale",
            "detect_floor_profiles", "detect_floor_last_match")}
        state.current_floor = None
        state.current_floor_stale = False
        state.current_floor_source = ""
        df._profiles, df._shipped, df._learned = {}, {}, {}
        df._pending = df._candidate = None
        df._misses = 0

    def tearDown(self):
        for p in self.patches:
            p.stop()
        for k, v in self.saved.items():
            setattr(state, k, v)
        df._profiles, df._shipped, df._learned = {}, {}, {}
        df._pending = df._candidate = None
        self.tmp.cleanup()
        self.img_dir.cleanup()


class EventTests(Base):
    def test_note_publishes_persists_and_restores_as_stale(self):
        with patch("features.metrics.record"):
            df.note(17, "move")
        self.assertEqual((state.current_floor, state.current_floor_source, state.current_floor_stale),
                         (17, "move", False))
        self.assertEqual(df.known_floor(), 17)
        self.assertIsNotNone(df._pending)       # a sample follows after the banner
        saved = json.loads((Path(self.tmp.name) / "floor_state.json").read_text())
        self.assertEqual(saved["floor"], 17)
        state.current_floor = None
        self.assertEqual(df.restore_after_restart(), 17)
        self.assertTrue(state.current_floor_stale)
        self.assertIsNone(df.known_floor())    # stale: conditions stay false

    def test_prestige_sets_floor_one_without_a_sample(self):
        with patch("features.metrics.record"):
            df.reset_after_prestige()
        self.assertEqual(state.current_floor, 1)
        self.assertIsNone(df._pending)

    def test_bad_values_are_ignored(self):
        for value in (None, "x", 0, -3, 10000):
            df.note(value, "panel")
        self.assertIsNone(state.current_floor)

    def test_note_panel_reads_the_green_button(self):
        with patch("features.metrics.record"):
            self.assertEqual(df.note_panel(_img(DATA / "targets" / "floor_panel_on_9.png")), 9)
            self.assertEqual(state.current_floor, 9)
            self.assertEqual(df.note_panel(_img(DATA / "floors" / "floor_panel_world2_current_44.png")), 44)
            self.assertEqual(state.current_floor, 44)
        self.assertIsNone(df.note_panel(None))

    def test_a_mine_frame_with_the_event_is_learned_at_once(self):
        with patch("features.metrics.record"):
            df.note(6, "panel", img=_img(FLOOR6))
        self.assertIsNone(df._pending)
        self.assertEqual(list(df._profiles), [6])
        self.assertEqual(len(list((Path(self.tmp.name) / "floor_samples").glob("f006_*.png"))), 1)
        df._profiles, df._learned = {}, {}
        self.assertEqual(df.load_profiles(), 1)  # persisted in temp/floor_profiles.json


class MatchTests(Base):
    def setUp(self):
        super().setUp()
        with patch("features.metrics.record"):
            df.learn(6, _img(FLOOR6))
            df.learn(44, _img(FLOOR44))

    def test_real_frames_match_their_own_floor(self):
        for path, floor in ((FLOOR6, 6), (FLOOR44, 44)):
            sig = df.signature(df.crop(_img(path)))
            self.assertEqual(df.match(sig)[0][1], floor)
            self.assertEqual(df.judge(sig, None)[:2], ("change", floor))
            self.assertEqual(df.judge(sig, floor)[:2], ("confirm", floor))

    def test_shifted_frame_still_matches(self):
        img = np.roll(_img(FLOOR6), 40, axis=0)    # rocks move, the zone stays
        sig = df.signature(df.crop(img))
        self.assertEqual(df.match(sig)[0][1], 6)

    def test_samples_are_capped_per_floor(self):
        for _ in range(df.SAMPLES_PER_FLOOR + 3):
            df.learn(6, _img(FLOOR6))
        self.assertEqual(len(df._learned[6]), df.SAMPLES_PER_FLOOR)
        self.assertLessEqual(len(list((Path(self.tmp.name) / "floor_samples").glob("f006_*.png"))),
                             df.SAMPLES_PER_FLOOR)

    def test_shipped_profiles_merge_with_learned_ones(self):
        shipped = Path(self.img_dir.name) / "floors" / "profiles.npz"
        sig = df.signature(df.crop(_img(FLOOR44)))
        df.write_npz_profiles(str(shipped), {43: [sig]})
        self.assertEqual(df.load_profiles(), 3)
        with patch.object(df, "SIGNATURE", "old"):
            df.write_npz_profiles(str(shipped), {1: [sig]})
        self.assertEqual(df.load_profiles(), 2)  # another signature version is ignored

    def test_rebuild_from_samples(self):
        (Path(self.tmp.name) / "floor_profiles.json").unlink()
        self.assertEqual(df.rebuild_learned_from_samples(), 2)
        self.assertEqual(sorted(df._profiles), [6, 44])


class LookTests(Base):
    """_look() decisions on synthetic one-hot signatures (floors 9/10 share
    an ore pair, 11 is the next pair, 20 is far away)."""
    def _sig(self, bin_):
        v = np.zeros(240, np.float32)
        v[bin_] = 1.0
        return v

    def setUp(self):
        super().setUp()
        df._profiles = {9: [self._sig(0)], 10: [self._sig(0)], 11: [self._sig(1)], 20: [self._sig(2)]}
        self.next_sig = None
        self.p = [patch.object(df, "crop", lambda img: img),
                  patch.object(df, "signature", lambda img: self.next_sig),
                  patch("features.metrics.record")]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()
        super().tearDown()

    def look(self, bin_):
        self.next_sig = self._sig(bin_)
        return df._look(object())

    def test_odd_and_even_floor_of_a_pair_are_not_told_apart(self):
        df.note(9, "banner")
        self.assertEqual(self.look(0), "confirm")
        self.assertEqual((state.current_floor, state.current_floor_stale), (9, False))

    def test_next_pair_down_is_floor_autos_exact_step(self):
        df.note(10, "banner")
        self.assertEqual(self.look(1), "change")
        self.assertEqual((state.current_floor, state.current_floor_source, state.current_floor_stale),
                         (11, "look", False))

    def test_a_jump_needs_two_looks_and_stays_approximate(self):
        df.note(10, "panel")
        self.assertEqual(self.look(2), "candidate")
        self.assertEqual(state.current_floor, 10)
        self.assertEqual(self.look(2), "change")
        self.assertEqual((state.current_floor, state.current_floor_source, state.current_floor_stale),
                         (20, "look?", True))
        self.assertEqual(self.look(2), "confirm")
        self.assertTrue(state.current_floor_stale)    # only a banner or event makes it exact
        df.note(20, "banner")
        self.assertFalse(state.current_floor_stale)

    def test_a_jump_counts_looks_per_pair(self):
        df._profiles[19] = [self._sig(3)]
        df.note(10, "panel")
        self.assertEqual(self.look(2), "candidate")   # floor 20 closest
        self.assertEqual(self.look(3), "change")      # floor 19 closest: same pair
        self.assertEqual(df.pair_of(state.current_floor), df.pair_of(20))

    def test_unknown_picture_marks_the_floor_stale_after_two_looks(self):
        df.note(10, "panel")
        self.assertEqual(self.look(5), "unsure")
        self.assertFalse(state.current_floor_stale)
        self.look(5)
        self.assertTrue(state.current_floor_stale)
        self.assertEqual(state.current_floor, 10)   # kept, but not trusted
        self.assertEqual(self.look(0), "confirm")
        self.assertFalse(state.current_floor_stale)

    def test_restored_floor_is_confirmed_by_its_pair(self):
        state.current_floor, state.current_floor_source, state.current_floor_stale = 10, "restored", True
        self.assertEqual(self.look(0), "confirm")
        self.assertFalse(state.current_floor_stale)

    def test_floor_without_profile_is_never_marked_stale(self):
        df.note(30, "panel")
        self.look(5)
        self.look(5)
        self.assertFalse(state.current_floor_stale)


class BannerTests(Base):
    def setUp(self):
        super().setUp()
        self.p = patch.object(s, "IMG_DIR", REPO / "images")
        self.p.start()
        df._banner_tpl = None

    def tearDown(self):
        self.p.stop()
        df._banner_tpl = None
        super().tearDown()

    def test_banner_numbers(self):
        for name, floor in (("banner_floor_17.png", 17), ("banner_floor_38.png", 38), ("banner_floor_9.png", 9)):
            self.assertEqual(df.read_banner(_img(DATA / "floors" / name)), floor, name)

    def test_no_banner_on_mine_frames(self):
        for path in (FLOOR6, FLOOR18, FLOOR44, FLOOR27):
            img = _img(path)
            self.assertFalse(df.banner_visible(img), path.name)
            self.assertIsNone(df.read_banner(img))

    def test_check_banner_reads_each_new_frame_once(self):
        img = _img(DATA / "floors" / "banner_floor_17.png")
        df._last_banner_frame = 0.0
        with patch.object(df, "_newest_mtime", return_value=100.0), \
             patch.object(df, "get_latest_cached_screen", return_value=(img, 900, 1600, "star_scr", 0.2)) as get, \
             patch("features.metrics.record"):
            self.assertEqual(df._check_banner(), 17)
            self.assertEqual((state.current_floor, state.current_floor_source), (17, "banner"))
            self.assertIsNone(df._check_banner())    # same file, not decoded again
            self.assertEqual(get.call_count, 1)
        self.assertIsNone(df._pending)              # no samples from banners


class BannerGuardTests(Base):
    def setUp(self):
        super().setUp()
        self.p = [patch.object(s, "IMG_DIR", REPO / "images"), patch("features.metrics.record")]
        for p in self.p:
            p.start()
        df._banner_tpl = None
        df._banner_doubt = None
        df._last_banner_frame = 0.0

    def tearDown(self):
        for p in self.p:
            p.stop()
        df._banner_tpl = None
        super().tearDown()

    def test_a_fading_banner_is_not_read(self):
        img = _img(DATA / "floors" / "banner_floor_38.png")
        _sc, x, _y = df._banner_word(img)
        dx = x - 386
        for y1, y2 in ((363, 368), (397, 401)):          # the mine shows through the box
            img[y1:y2, 340 + dx:556 + dx] = (60, 70, 80)
        self.assertTrue(df.banner_visible(img))
        self.assertIsNone(df.read_banner(img))

    def check(self, img, mtime):
        with patch.object(df, "_newest_mtime", return_value=mtime), \
             patch.object(df, "get_latest_cached_screen", return_value=(img, 900, 1600, "star_scr", 0.1)):
            return df._check_banner()

    def test_a_deep_jump_needs_a_second_frame(self):
        df.note(17, "banner")
        img = _img(DATA / "floors" / "banner_floor_38.png")
        self.assertIsNone(self.check(img, 100.0))
        self.assertEqual(state.current_floor, 17)
        self.assertEqual(self.check(img, 101.0), 38)
        self.assertEqual(state.current_floor, 38)

    def test_next_floor_and_jumps_up_are_taken_at_once(self):
        df.note(16, "banner")
        self.assertEqual(self.check(_img(DATA / "floors" / "banner_floor_17.png"), 100.0), 17)
        df.note(30, "banner")
        self.assertEqual(self.check(_img(DATA / "floors" / "banner_floor_9.png"), 101.0), 9)


class UnusualBannerTests(Base):
    """Banners are compared with the sweep's banner of the same floor
    (images/floors/banners.npz) to catch the first Golden / Rainbow one."""
    def setUp(self):
        super().setUp()
        self.p = patch.object(s, "IMG_DIR", REPO / "images")
        self.p.start()
        df._banner_tpl = df._banner_refs = None
        df._banner_seen = (None, 0.0)
        state.floor_banner_unusual = None

    def tearDown(self):
        self.p.stop()
        df._banner_tpl = df._banner_refs = None
        state.floor_banner_unusual = None
        super().tearDown()

    def test_normal_banners_match_their_reference(self):
        for name, floor in (("banner_floor_17.png", 17), ("banner_floor_38.png", 38), ("banner_floor_9.png", 9)):
            self.assertLessEqual(df.banner_diff(_img(DATA / "floors" / name), floor), 2.5, name)

    def test_a_recoloured_banner_is_flagged_and_saved_once(self):
        img = _img(DATA / "floors" / "banner_floor_17.png")
        x1, y1, x2, y2 = df.BANNER_SPLIT
        img[y1:y2, x1:x2] = (0, 200, 255)        # a gold ore-split row (look unknown)
        self.assertGreater(df.banner_diff(img, 17), df.BANNER_UNUSUAL_DIFF)
        df._collect_banner(img, 17)
        self.assertEqual(state.floor_banner_unusual["floor"], 17)
        df._collect_banner(img, 17)              # same banner, next frame: not again
        files = list((Path(self.tmp.name) / "floor_banners").glob("*_UNUSUAL.png"))
        self.assertEqual(len(files), 1)

    def test_normal_banner_is_kept_as_a_crop_without_a_flag(self):
        df._collect_banner(_img(DATA / "floors" / "banner_floor_38.png"), 38)
        self.assertIsNone(state.floor_banner_unusual)
        self.assertEqual(len(list((Path(self.tmp.name) / "floor_banners").glob("*_f038_d*.png"))), 1)

    def test_a_notification_strip_over_the_split_row_is_not_unusual(self):
        img = _img(DATA / "floors" / "banner_floor_17.png")
        img[420:440, :] = (5, 5, 5)                  # black full-width strip
        self.assertLessEqual(df.banner_diff(img, 17), 2.5)

    def test_no_reference_beyond_the_sweep(self):
        self.assertIsNone(df.banner_diff(_img(DATA / "floors" / "banner_floor_17.png"), 50))


class ShippedProfileTests(Base):
    """images/floors/profiles.npz (2026-12-03 sweep) on frames from other days."""
    def setUp(self):
        super().setUp()
        self.p = patch.object(s, "IMG_DIR", REPO / "images")
        self.p.start()
        self.assertEqual(df.load_profiles(), 44)

    def tearDown(self):
        self.p.stop()
        super().tearDown()

    def test_pairs_of_older_frames(self):
        for path, floor in ((FLOOR18, 18), (FLOOR44, 44)):
            action, found, _info = df.judge(df.signature(df.crop(_img(path))), None)
            self.assertEqual(action, "change", path.name)
            self.assertEqual(df.pair_of(found), df.pair_of(floor), path.name)
        # Floor 15/16 at level 78 (other rocks, Chain Bomb tab): right pair,
        # but too close to the next one to count as a confident change.
        ranked = df.match(df.signature(df.crop(_img(FLOOR6))))
        self.assertEqual(df.pair_of(ranked[0][1]), df.pair_of(16))


class ConditionTests(Base):
    def cond(self, kind, value):
        return workflows._eval_condition({"kind": kind, "value": value}, {}, True, "false")

    def test_floor_conditions(self):
        self.assertEqual(self.cond("floor_gte", 1), (False, False))     # unknown
        with patch("features.metrics.record"):
            df.note(40, "move")
        self.assertEqual(self.cond("floor_eq", 40), (True, False))
        self.assertEqual(self.cond("floor_gte", 41), (False, False))
        self.assertEqual(self.cond("floor_lte", 40), (True, False))
        self.assertEqual(self.cond("floor_eq", "x"), (False, False))
        state.current_floor_stale = True
        self.assertEqual(self.cond("floor_eq", 40), (False, False))


if __name__ == "__main__":
    unittest.main()
