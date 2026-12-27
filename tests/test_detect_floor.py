"""Floor tracking (features/detect_floor.py): events, persistence, profile
matching on real frames, and the floor_* workflow conditions."""
from pathlib import Path
import json
import tempfile
import time
import unittest
from unittest.mock import patch

import cv2
import numpy as np

import config.app_state as state
import config.settings as s
from features import detect_floor as df
from tests.frame_helpers import make_frame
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
            "detect_floor_profiles", "detect_floor_last_match", "detect_floor_checks",
            "current_floor_stale_since", "floor_recheck_now",
            "floor_recheck_failures", "floor_recheck_warning",
            "detect_floor_next_check_ts")}
        state.detect_floor_checks = {}
        state.floor_recheck_now = False
        state.floor_recheck_failures = 0
        state.floor_recheck_warning = ""
        state.detect_floor_next_check_ts = 0.0
        df._last_mine_frame = None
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

    def test_a_confirming_look_keeps_the_age_of_the_exact_read(self):
        df.note(9, "banner")
        state.current_floor_ts = 1000.0
        self.assertEqual(self.look(0), "confirm")
        self.assertEqual((state.current_floor, state.current_floor_ts), (9, 1000.0))

    def test_unknown_picture_marks_the_floor_stale_after_two_looks(self):
        df.note(10, "panel")
        self.assertEqual(self.look(5), "unsure")
        self.assertFalse(state.current_floor_stale)
        self.look(5)
        self.assertTrue(state.current_floor_stale)
        self.assertEqual(state.current_floor, 10)   # kept, but not trusted
        self.assertEqual(self.look(0), "confirm")
        self.assertFalse(state.current_floor_stale)

    def test_restored_floor_stays_approximate_after_a_pair_look(self):
        # The miner can descend during a restart (63 -> 64, 54 -> 59 on 2026-12-04).
        state.current_floor, state.current_floor_source, state.current_floor_stale = 10, "restored", True
        self.assertEqual(self.look(0), "confirm")
        self.assertTrue(state.current_floor_stale)
        df.note(10, "banner")
        self.assertFalse(state.current_floor_stale)

    def test_a_look_does_not_move_an_exact_floor_without_profile(self):
        df.note(48, "banner")                        # deep floor, no profile yet
        self.assertEqual(self.look(2), "no profile for the current floor")
        self.assertEqual(self.look(2), "no profile for the current floor")
        self.assertEqual((state.current_floor, state.current_floor_stale), (48, False))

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

    def test_banner_is_read_from_an_offered_frame(self):
        img = _img(DATA / "floors" / "banner_floor_17.png")
        df._shipped = {17: [np.zeros(240, np.float32)]}   # a floor of the sweep
        with patch("features.metrics.record"):
            self.assertEqual(df.offer_frame(make_frame(img, ts=100.0)), 17)
            self.assertEqual((state.current_floor, state.current_floor_source), (17, "banner"))
        self.assertIsNone(df._pending)              # no samples from banners


class BannerGuardTests(Base):
    def setUp(self):
        super().setUp()
        self.p = [patch.object(s, "IMG_DIR", REPO / "images"), patch("features.metrics.record")]
        for p in self.p:
            p.start()
        df._banner_tpl = None
        df._banner_doubt = None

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
        return df.offer_frame(make_frame(img, ts=mtime))

    def test_a_deep_jump_needs_a_second_frame(self):
        df.note(17, "banner")
        img = _img(DATA / "floors" / "banner_floor_38.png")
        self.assertIsNone(self.check(img, 100.0))
        self.assertEqual(state.current_floor, 17)
        self.assertEqual(self.check(img, 101.0), 38)
        self.assertEqual(state.current_floor, 38)

    def test_the_next_banners_confirm_a_deep_jump(self):
        df.note(1, "prestige")
        b17 = _img(DATA / "floors" / "banner_floor_17.png")
        b38 = _img(DATA / "floors" / "banner_floor_38.png")
        df.note(14, "banner")
        state.current_floor = 14
        with patch.object(df, "read_banner", side_effect=[17, 18]):
            self.assertIsNone(self.check(b17, 100.0))  # 14 -> 17: doubtful
            self.assertEqual(self.check(b17, 101.0), 18)  # 18 follows 17: taken
        self.assertEqual(state.current_floor, 18)
        df._banner_doubt = None
        with patch.object(df, "read_banner", return_value=38):
            self.assertIsNone(self.check(b38, 200.0))
            self.assertIsNone(self.check(b38, 200.0 + df.BANNER_DOUBT_S + 1))  # too late: doubt again

    def test_next_floor_and_jumps_up_are_taken_at_once(self):
        df.note(16, "banner")
        self.assertEqual(self.check(_img(DATA / "floors" / "banner_floor_17.png"), 100.0), 17)
        df.note(30, "banner")
        self.assertEqual(self.check(_img(DATA / "floors" / "banner_floor_9.png"), 101.0), 9)


class MenuBannerTests(Base):
    """Over a menu (main menu, Upgrades, Construct, the Event screen) the
    floor banner is drawn top-left (captured 2026-12-15 on floors 1 -> 9
    and 43)."""
    FRAMES = (("menu_banner_floor_3.png", 3), ("menu_banner_floor_43.png", 43),
              ("event_banner_floor_4.png", 4))

    def setUp(self):
        super().setUp()
        self.p = [patch.object(s, "IMG_DIR", REPO / "images"), patch("features.metrics.record")]
        for p in self.p:
            p.start()
        df._banner_tpl = None
        df._banner_doubt = None

    def tearDown(self):
        for p in self.p:
            p.stop()
        df._banner_tpl = None
        super().tearDown()

    def test_menu_and_event_banners_are_read(self):
        for name, floor in self.FRAMES:
            img = _img(DATA / "floors" / name)
            _sc, _x, y = df._banner_word(img)
            self.assertEqual(y, 218, name)
            self.assertEqual(df.read_banner(img), floor, name)

    def test_older_menu_frames_carry_the_banner(self):
        for path, floor in ((DATA / "metrics" / "upgrades_early_world2_heading_dimmed.png", 34),
                            (DATA / "targets" / "construct_statues.png", 17),
                            (DATA / "lootbug" / "bank_counter_on_upgrades_page.png", 24)):
            self.assertEqual(df.read_banner(_img(path)), floor, path.name)

    def test_floor_select_panels_are_not_banners(self):
        for name in ("floor_panel_world1_floors_1_17.png", "floor_panel_world2_current_44.png",
                     "floor_panel_world2_locked.png", "floor_select_left_open_19_56.png"):
            self.assertIsNone(df.read_banner(_img(DATA / "floors" / name)), name)

    def test_a_fading_menu_banner_is_not_read(self):
        img = _img(DATA / "floors" / "menu_banner_floor_43.png")
        _sc, x, y = df._banner_word(img)
        dx, dy = df._banner_shift(x, y)
        self.assertEqual(dy, -150)
        for y1, y2 in ((363, 368), (397, 401)):
            img[y1 + dy:y2 + dy, 340 + dx:556 + dx] = (60, 70, 80)
        self.assertIsNone(df.read_banner(img))

    def test_a_menu_frame_notes_the_floor(self):
        img = _img(DATA / "floors" / "menu_banner_floor_3.png")
        self.assertEqual(df.offer_frame(make_frame(img, ts=100.0)), 3)
        self.assertEqual((state.current_floor, state.current_floor_source), (3, "banner"))
        self.assertFalse(state.current_floor_stale)


class StreamFrameTests(Base):
    """Frame loop frames (features/watch_loop.py + the watch list) handed to the
    tracker: the 2026-12-05 17:37:05 climb, banners 34, 35, 36 on three
    frames 0.43 s apart, and a fading banner (2026-12-11 10:35:55)."""
    def setUp(self):
        super().setUp()
        self.p = [patch.object(s, "IMG_DIR", REPO / "images"), patch("features.metrics.record")]
        for p in self.p:
            p.start()
        df._banner_tpl = None
        df._banner_doubt = None
        self.saved_enabled = getattr(state, "detect_floor_enabled", True)
        state.detect_floor_enabled = True
        self.frames = [_img(DATA / "floors" / f"stream_banner_floor_{f}.png") for f in (34, 35, 36)]

    def tearDown(self):
        for p in self.p:
            p.stop()
        df._banner_tpl = None
        state.detect_floor_enabled = self.saved_enabled
        super().tearDown()

    def test_a_climb_on_stream_frames_ends_exact(self):
        df.note(31, "banner")
        got = [df.offer_frame(make_frame(img, ts=100.0 + 0.43 * i))
               for i, img in enumerate(self.frames)]
        self.assertEqual(got, [None, 35, 36])     # 31 -> 34 waits; 35 follows it
        self.assertEqual((state.current_floor, state.current_floor_source, state.current_floor_stale),
                         (36, "banner", False))

    def test_a_stale_floor_takes_the_first_banner(self):
        df.note(29, "banner")
        state.current_floor_stale = True
        self.assertEqual(df.offer_frame(make_frame(self.frames[0], ts=100.0)), 34)
        self.assertFalse(state.current_floor_stale)

    def test_a_fading_banner_is_not_read_and_the_frame_kept(self):
        df.note(32, "banner")
        img = _img(DATA / "floors" / "stream_banner_fading_32.png")
        self.assertIsNone(df.offer_frame(make_frame(img, ts=100.0, on_mine=True)))
        self.assertIs(df._last_mine_frame[1], img)

    def test_nothing_is_read_while_tracking_is_off_or_on_a_bad_frame(self):
        state.detect_floor_enabled = False
        self.assertIsNone(df.offer_frame(make_frame(self.frames[0], ts=100.0)))
        state.detect_floor_enabled = True
        self.assertIsNone(df.offer_frame(make_frame(None, ts=100.0)))
        self.assertIsNone(df.offer_frame(make_frame(np.zeros((10, 10), np.uint8), ts=100.0)))
        with patch.object(df, "read_banner", side_effect=RuntimeError("boom")):
            self.assertIsNone(df.offer_frame(make_frame(self.frames[0], ts=100.0)))   # never raises

    def test_looks_use_the_offered_frame_and_the_look_interval(self):
        img = self.frames[0]
        state.current_floor = 18
        df._profiles = {18: [object()]}
        with patch.object(df, "banner_visible", return_value=False), \
                patch.object(df, "_on_mine", return_value=True), \
                patch.object(df, "_look", return_value="confirm") as look:
            self.assertIsNone(df.floor_look(make_frame(img, ts=100.0)))
            self.assertIsNone(df.floor_look(make_frame(img, ts=101.0)))  # not due yet
            look.assert_called_once_with(img)
            self.assertIsNone(df.floor_look(make_frame(img, ts=110.0)))
            self.assertEqual(look.call_count, 2)

    def test_pending_sample_is_tried_between_looks_and_preserved(self):
        df._pending = (49, time.time() + 30.0, time.time() + 60.0)
        keep = df._pending
        state.current_floor = 49
        state.detect_floor_next_check_ts = time.time() + 100.0
        self.assertIsNone(df.floor_look(make_frame(self.frames[0], ts=time.time())))
        self.assertEqual(df._pending, keep)          # due later: kept
        df._pending = (49, 0.0, time.time() + 60.0)
        df._shipped = {49: [np.zeros(240, np.float32)]}
        df._profiles = {}
        self.assertIsNone(df.floor_look(make_frame(_img(FLOOR18), ts=time.time())))
        self.assertIsNone(df._pending)
        self.assertIn(49, df._learned)               # sampled before the next look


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

    def test_no_reference_beyond_the_shipped_banners(self):
        self.assertIsNone(df.banner_diff(_img(DATA / "floors" / "banner_floor_17.png"), 99))

    def test_menu_banners_match_the_mine_reference(self):
        for name, floor in (("menu_banner_floor_3.png", 3), ("menu_banner_floor_43.png", 43),
                            ("event_banner_floor_4.png", 4)):
            self.assertLessEqual(df.banner_diff(_img(DATA / "floors" / name), floor), 3.0, name)

    def test_menu_banner_crop_is_taken_at_the_menu_position(self):
        df._collect_banner(_img(DATA / "floors" / "menu_banner_floor_43.png"), 43)
        files = list((Path(self.tmp.name) / "floor_banners").glob("*_f043_d*.png"))
        self.assertEqual(len(files), 1)
        self.assertEqual(cv2.imread(str(files[0])).shape[:2], (250, 375))   # clipped at the left edge


class ShippedProfileTests(Base):
    """images/floors/profiles.npz (2026-12-03 sweep, floors 45-72 and the
    samples saturn learned, merged 2026-12-15) on frames from other days."""
    def setUp(self):
        super().setUp()
        self.p = patch.object(s, "IMG_DIR", REPO / "images")
        self.p.start()
        self.assertEqual(df.load_profiles(), 72)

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


class AuditTests(Base):
    """Floor Select reads score the tracker (temp/metrics.csv floor_check)."""
    def setUp(self):
        super().setUp()
        self.rec = patch("features.metrics.record")
        self.record = self.rec.start()

    def tearDown(self):
        self.rec.stop()
        super().tearDown()

    def checks(self):
        return [c.args[1] for c in self.record.call_args_list if c.args[0] == "floor_check"]

    def test_outcomes(self):
        df.note(5, "panel")                          # nothing tracked yet
        df.note(5, "panel")                          # agree
        df.note(6, "banner")
        df.note(7, "panel")                          # deeper, seconds old: behind a fast descent
        df.note(9, "banner")
        state.current_floor_ts = time.time() - 100
        df.note(10, "panel")                         # deeper but old: wrong
        df.note(12, "banner")
        df.note(11, "panel")                         # shallower: wrong at any age
        state.current_floor_stale = True
        df.note(11, "panel")                         # approx-agree
        self.assertEqual(self.checks(), ["unknown|None|5||", "agree|5|5|panel|0", "behind|6|7|banner|0",
                                         "wrong|9|10|banner|100", "wrong|12|11|banner|0",
                                         "approx-agree|11|11|panel|0"])
        self.assertEqual(state.detect_floor_checks,
                         {"unknown": 1, "agree": 1, "behind": 1, "wrong": 2, "approx-agree": 1})

    def test_a_wrong_floor_keeps_the_last_mine_frame(self):
        df._last_mine_frame = (0.0, _img(FLOOR18))
        df.note(39, "banner")
        df.note(36, "panel")
        files = list((Path(self.tmp.name) / "floor_audit").glob("*_tracked39_banner_panel36.png"))
        self.assertEqual(len(files), 1)

    def test_audit_tool_report(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("audit_tool", REPO / "tools" / "audit_floor_tracking.py")
        tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tool)
        csv_path = Path(self.tmp.name) / "metrics.csv"
        csv_path.write_text("2026-12-05 00:59:00,floor_check,behind|50|53|banner|4\n"
                            "2026-12-05 01:00:00,floor_check,agree|44|44|banner\n"
                            "2026-12-05 01:05:00,floor_check,wrong|40|41|banner\n"
                            "2026-12-05 01:06:00,level,140\n"
                            "2026-12-05 01:07:00,floor_check,approx-wrong|47|48|look?\n")
        text = tool.report(tool.load(str(csv_path)))
        self.assertIn("exact tracked floor right: 1/3 (33.3%); behind a fast descent: 1; wrong: 1", text)
        self.assertIn("tracked 40 (banner), panel 41, off by 1", text)
        self.assertEqual(len(tool.load(str(csv_path), since="2026-12-05 01:06")), 1)


class NewFloorTests(Base):
    """Passive collection for floors without a shipped profile (45+)."""
    def setUp(self):
        super().setUp()
        self.p = [patch.object(s, "IMG_DIR", REPO / "images"), patch("features.metrics.record")]
        for p in self.p:
            p.start()
        df._banner_tpl = None
        df._shipped = {44: [np.zeros(240, np.float32)]}

    def tearDown(self):
        for p in self.p:
            p.stop()
        df._banner_tpl = None
        super().tearDown()

    def test_banner_on_a_new_floor_schedules_a_sample(self):
        df.note(44, "banner")
        self.assertIsNone(df._pending)               # shipped floor: no banner samples
        df.note(49, "banner")
        self.assertEqual(df._pending[0], 49)
        self.assertGreaterEqual(df._pending[1] - time.time(), df.MOVE_SETTLE_S - 1)

    def test_pending_sample_saves_frame_and_learns(self):
        df.note(49, "banner")
        df._pending = (49, 0.0, time.time() + 30)
        self.assertTrue(df._take_pending(make_frame(_img(FLOOR18), ts=time.time())))
        self.assertIn(49, df._learned)
        self.assertEqual(len(list((Path(self.tmp.name) / "floor_new").glob("f049_*.png"))), 1)

    def test_sample_is_dropped_when_the_floor_changed(self):
        df.note(49, "banner")
        df._pending = (49, 0.0, time.time() + 30)
        state.current_floor = 50
        self.assertFalse(df._take_pending(make_frame(_img(FLOOR18), ts=time.time())))
        self.assertNotIn(49, df._learned)

    def test_first_banner_is_kept_once_and_frames_are_capped(self):
        img = _img(DATA / "floors" / "banner_floor_17.png")
        self.assertIsNotNone(df._save_new_floor(49, img, banner=True))
        self.assertIsNone(df._save_new_floor(49, img, banner=True))
        for i in range(df.NEW_FLOOR_FRAMES + 2):
            with patch.object(df.time, "time", return_value=1000.0 + i):
                df._save_new_floor(49, img)
        self.assertEqual(len(list((Path(self.tmp.name) / "floor_new").glob("f049_1*.png"))), df.NEW_FLOOR_FRAMES)


class ContractTests(Base):
    """The Contracts page's floor button shows the target floor; the page
    hides the floor-change banner (2026-12-04 20:50, 63 -> 5)."""
    FRAMES = (("contracts_after_prestige_locked.png", 23), ("contracts_w2_lit.png", 30),
              ("contracts_exp_gain_maxed.png", 30))

    def setUp(self):
        super().setUp()
        self.rec = patch("features.metrics.record")
        self.rec.start()

    def tearDown(self):
        self.rec.stop()
        super().tearDown()

    def test_reads_the_button_in_colour_and_gray(self):
        for name, floor in self.FRAMES:
            img = _img(DATA / "contracts" / name)
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            for frame in (img, gray):
                for dx, dy in ((0, 0), (-3, 3), (4, -4)):
                    self.assertEqual(df.read_contract_button(frame, 163 + dx, 363 + dy), floor, name)

    def test_no_number_elsewhere(self):
        self.assertIsNone(df.read_contract_button(_img(FLOOR18), 163, 363))

    def test_note_contract_sets_an_exact_floor_and_a_sample(self):
        df.note(63, "banner")
        self.assertEqual(df.note_contract(_img(DATA / "contracts" / "contracts_w2_lit.png"), 163, 363), 30)
        self.assertEqual((state.current_floor, state.current_floor_source, state.current_floor_stale),
                         (30, "contract", False))
        self.assertEqual(df._pending[0], 30)         # learned once the mine shows again

    def test_click_template_on_the_contract_button_tells_the_tracker(self):
        img = cv2.cvtColor(_img(DATA / "contracts" / "contracts_w2_lit.png"), cv2.COLOR_BGR2GRAY)
        step = {"template": "menu/this_prestige/contracts/contract_floor_btn_tpl", "roi": [110, 330, 260, 400]}
        with patch.object(workflows, "_wf_screen", return_value=img), \
             patch.object(workflows, "find_template", return_value={"found": True, "score": 0.97, "cx": 163, "cy": 363}), \
             patch.object(workflows, "tap", return_value=True), \
             patch.object(workflows, "_log_step"):
            self.assertTrue(workflows._step_click_template(step, {}))
        self.assertEqual((state.current_floor, state.current_floor_source), (30, "contract"))


class FloorConfirmStepTests(Base):
    """floor_confirm: a Floor Select read only when the floor has been
    unknown or stale long enough."""
    def setUp(self):
        super().setUp()
        self.p = [patch("features.metrics.record"), patch.object(workflows, "_log_step")]
        for p in self.p:
            p.start()
        self.taps = []
        mine = _img(FLOOR18)
        self.panel = _img(DATA / "targets" / "floor_panel_on_9.png")
        io = (lambda: mine, lambda x, y: self.taps.append((x, y)), lambda t: None)
        self.p2 = [patch.object(workflows, "_game_io", return_value=io),
                   patch("features.floors._open_panel", return_value=self.panel)]
        for p in self.p2:
            p.start()

    def tearDown(self):
        for p in self.p + self.p2:
            p.stop()
        super().tearDown()

    def test_known_floor_opens_nothing(self):
        df.note(9, "banner")
        self.assertTrue(workflows._step_floor_confirm({"min_stale_s": 60}, {}))
        self.assertEqual(self.taps, [])

    def test_long_stale_floor_is_read_from_the_panel(self):
        from features import floors
        state.current_floor, state.current_floor_source = 30, "restored"
        state.current_floor_stale, state.current_floor_stale_since = True, time.time() - 120
        self.assertGreaterEqual(df.stale_for(), 119)
        self.assertTrue(workflows._step_floor_confirm({"min_stale_s": 60}, {}))
        self.assertEqual((state.current_floor, state.current_floor_stale), (9, False))
        self.assertEqual(self.taps, [floors.PANEL_CLOSE])
        self.assertEqual(state.detect_floor_checks.get("approx-wrong"), 1)

    def test_possibly_paused_rainbow_floor_is_left_alone(self):
        from features import catcher, drone_pause
        state.current_floor, state.current_floor_stale, state.current_floor_stale_since = 30, True, time.time() - 120
        with patch.object(drone_pause, "_last_mode", "grainbow"), patch.object(catcher, "rainbow_lasting", return_value=12.0):
            workflows._step_floor_confirm({"min_stale_s": 60}, {})
        self.assertEqual(self.taps, [])
        self.assertTrue(state.current_floor_stale)
        with patch.object(drone_pause, "_last_mode", "off"), patch.object(catcher, "rainbow_lasting", return_value=12.0):
            workflows._step_floor_confirm({"min_stale_s": 60}, {})
        self.assertEqual(state.current_floor, 9)     # pause off: the read goes ahead

    def test_resume_after_a_pause_reads_the_panel_at_once(self):
        """Live 2026-12-13 06:05: moved 60 -> 2 by hand while paused; on resume
        the bot still believed 60 (source move) and floor_confirm said known."""
        from features import floors
        with patch("features.metrics.record"):
            df.note(60, "move")
        self.assertEqual(df.known_floor(), 60)
        df.recheck_after_pause()
        self.assertIsNone(df.known_floor())                 # nothing acts on the old belief
        self.assertTrue(workflows._step_floor_confirm({"min_stale_s": 60}, {}))
        self.assertEqual((state.current_floor, state.current_floor_stale), (9, False))
        self.assertEqual(self.taps, [floors.PANEL_CLOSE])
        self.assertFalse(state.floor_recheck_now)
        self.taps.clear()
        workflows._step_floor_confirm({"min_stale_s": 60}, {})
        self.assertEqual(self.taps, [])                     # once only

    def test_a_stuck_resume_read_warns_once_and_clears_on_success(self):
        from features import catcher, drone_pause, floors
        df.note(60, "move")
        df.recheck_after_pause()
        with patch.object(workflows, "bot_log") as logged, \
                patch.object(floors, "_open_panel", return_value=None), \
                patch.object(drone_pause, "_last_mode", None), \
                patch.object(catcher, "rainbow_lasting", return_value=0.0):
            for _ in range(workflows.FLOOR_RECHECK_WARN_AFTER - 1):
                workflows._step_floor_confirm({"min_stale_s": 60}, {})
            self.assertEqual(state.floor_recheck_failures, 4)
            self.assertEqual(state.floor_recheck_warning, "")
            self.assertEqual(logged.call_count, 0)

            workflows._step_floor_confirm({"min_stale_s": 60}, {})
            self.assertEqual(state.floor_recheck_failures, 5)
            self.assertIn("failed 5 times", state.floor_recheck_warning)
            self.assertIn("floor panel did not open", state.floor_recheck_warning)
            logged.assert_called_once()
            workflows._step_floor_confirm({"min_stale_s": 60}, {})
            self.assertEqual(state.floor_recheck_failures, 6)
            logged.assert_called_once()                     # one-shot only
            self.assertTrue(state.floor_recheck_now)        # no timeout

            with patch.object(floors, "_open_panel", return_value=self.panel), \
                    patch.object(df, "note_panel", return_value=None):
                workflows._step_floor_confirm({"min_stale_s": 60}, {})
            self.assertEqual(state.floor_recheck_failures, 7)   # unreadable counts
            self.assertTrue(state.floor_recheck_now)
            self.assertEqual(self.taps[-1], floors.PANEL_CLOSE)
            workflows._log_step.assert_any_call("[WF] floor_confirm: panel floor unreadable", {})

        self.assertTrue(workflows._step_floor_confirm({"min_stale_s": 60}, {}))
        self.assertFalse(state.floor_recheck_now)
        self.assertEqual(state.floor_recheck_failures, 0)
        self.assertEqual(state.floor_recheck_warning, "")
        self.assertEqual(state.current_floor, 9)

    def test_recently_stale_floor_waits(self):
        state.current_floor, state.current_floor_stale, state.current_floor_stale_since = 30, True, time.time() - 10
        # The logged number is pinned rather than measured: against the wall
        # clock, 0.5 s between the two lines rounds it to 11 and fails the
        # assertion (CodeRabbit, PR #245). `stale_for` has its own tests.
        with patch.object(df, "stale_for", return_value=10.0):
            workflows._step_floor_confirm({"min_stale_s": 60}, {})
        self.assertEqual(self.taps, [])
        line = workflows._log_step.call_args[0][0]
        self.assertIn("floor 30 unconfirmed for 10s", line)     # was "floor known (30)"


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
