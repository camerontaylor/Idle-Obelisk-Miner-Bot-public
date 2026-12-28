"""Stats export (features/stats_export.py): the flow on live frames from
2026-12-17 (tests/data/stats_export/ and the bubble frame in tests/data/overlay/, player name blanked), a fake
clipboard, and the gRPC ClipData codec."""
import json
import os
import tempfile
import unittest
from pathlib import Path

import cv2

os.environ.setdefault("OBELISK_NO_DEVICE", "1")

from core import emu_grpc  # noqa: E402
from features import stats_export as se  # noqa: E402

DATA = Path(__file__).resolve().parent / "data" / "stats_export"
EXPORT = {"time": 46373.088651620375, "version": "v2.2.64",
          "stats": {"game_speed_multi": 2.2248, "current_floor": 19.0, "obelisk_level": 39.0,
                    "xp_level_cap": 225.0, "pickaxe_damage": 4.4e17,
                    "contracts_array": [3.0, 8.0, 0.0], "regular_upgrades_array": [92.0, 16.0],
                    "gem_upgrades_array": [17.0, 2.0], "is_drone_midas_equipped": True}}


# The frame with Android's clipboard bubble lives with the other system
# overlays (test_overlay_guard keeps tests/data/overlay out of its game-frame scan).
BUBBLE = Path(__file__).resolve().parent / "data" / "overlay" / "clipboard_bubble_stats_export.png"


def frame(name):
    path = BUBBLE if name == "stats_exported_bubble" else DATA / f"{name}.png"
    img = cv2.imread(str(path))
    assert img is not None, name
    return img


class FakeClipboard:
    def __init__(self, fail=False):
        self.text, self.fail, self.sets = "old clipboard", fail, []

    def get(self):
        return self.text

    def set(self, text):
        if self.fail:
            raise RuntimeError("no gRPC")
        self.sets.append(text)
        self.text = text


class FakeGame:
    """Screens follow the taps the way the game did on 2026-12-17."""

    def __init__(self, clipboard, copies=True, scrolls_needed=1):
        self.page, self.clipboard, self.copies = "mine", clipboard, copies
        self.scrolls_left = scrolls_needed
        self.taps, self.swipes = [], 0

    def screen(self):
        return frame(self.page)

    def tap(self, x, y):
        self.taps.append((self.page, int(x), int(y)))
        near = lambda px, py, r=40: abs(x - px) <= r and abs(y - py) <= r  # noqa: E731
        if self.page == "mine" and near(450, 1508):
            self.page = "main_menu"
        elif self.page == "main_menu" and near(166, 1210):
            self.page = "stats_top"
        elif self.page == "stats_bottom" and near(124, 1064):
            self.page = "stats_bottom_armed"
        elif self.page == "stats_bottom_armed" and near(124, 1064):
            self.page = "stats_exported_bubble"
            if self.copies:
                self.clipboard.text = json.dumps(EXPORT)
        elif self.page != "mine" and near(550, 1512):
            self.page = "mine"
        else:
            raise AssertionError(f"unexpected tap {(x, y)} on {self.page}")

    def swipe(self, area, distance, ms):
        assert self.page.startswith("stats_"), self.page
        self.swipes += 1
        self.scrolls_left -= 1
        if self.scrolls_left <= 0:
            self.page = "stats_bottom"


def run(game, clipboard, out_dir):
    logs = []
    result = se.export(game.screen, game.tap, game.swipe, lambda _s: None, logs.append,
                       clipboard=clipboard, now=0, out_dir=out_dir)
    return result, logs


class ExportFlowTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.out = Path(self._tmp.name)
        self._wait = se.CLIPBOARD_WAIT_S
        se.CLIPBOARD_WAIT_S = 0.3

    def tearDown(self):
        se.CLIPBOARD_WAIT_S = self._wait
        self._tmp.cleanup()

    def test_exports_saves_and_returns_to_the_mine(self):
        clip = FakeClipboard()
        game = FakeGame(clip, scrolls_needed=3)
        result, _ = run(game, clip, self.out)
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(game.page, "mine")
        self.assertEqual(game.swipes, 3)
        self.assertTrue(clip.sets[0].startswith("obelisk-stats-export-"))
        saved = json.loads((self.out / "latest.json").read_text())
        self.assertEqual(saved, EXPORT)
        self.assertTrue(Path(result["path"]).is_file())
        summary = result["summary"]
        self.assertEqual(summary["game_speed_multi"], 2.2248)
        self.assertEqual(summary["contract_levels"], 11)
        self.assertEqual(summary["upgrade_levels"], 108)
        self.assertEqual(summary["exported_utc"], "2026-12-17T02:07:39+00:00")
        # two taps on the export button: arm, then copy
        self.assertEqual([p for p, x, y in game.taps if abs(x - 124) < 30], ["stats_bottom", "stats_bottom_armed"])

    def test_stale_clipboard_is_not_an_export(self):
        clip = FakeClipboard()
        game = FakeGame(clip, copies=False)
        result, _ = run(game, clip, self.out)
        self.assertFalse(result["ok"])
        self.assertIn("no export on the clipboard", result["error"])
        self.assertEqual(game.page, "mine")
        self.assertFalse((self.out / "latest.json").exists())

    def test_no_clipboard_means_no_taps(self):
        clip = FakeClipboard(fail=True)
        game = FakeGame(clip)
        result, _ = run(game, clip, self.out)
        self.assertFalse(result["ok"])
        self.assertIn("clipboard unavailable", result["error"])
        self.assertEqual(game.taps, [])

    def test_button_never_found_gives_up_and_closes(self):
        clip = FakeClipboard()
        game = FakeGame(clip, scrolls_needed=99)
        result, _ = run(game, clip, self.out)
        self.assertFalse(result["ok"])
        self.assertIn("export button not found", result["error"])
        self.assertEqual(game.swipes, se.MAX_SCROLLS)
        self.assertEqual(game.page, "mine")

    def test_success_reports_the_mine(self):
        clip = FakeClipboard()
        result, _ = run(FakeGame(clip), clip, self.out)
        self.assertEqual(result["ended_on"], "mine")

    def test_cleanup_capture_error_keeps_the_result(self):
        clip = FakeClipboard()
        game = FakeGame(clip, copies=False)
        real_screen = game.screen
        calls = {"n": 0}

        def screen():
            if game.page == "stats_exported_bubble" and calls["n"] >= 1:
                raise RuntimeError("adb timeout")
            if game.page == "stats_exported_bubble":
                calls["n"] += 1
            return real_screen()

        logs = []
        result = se.export(screen, game.tap, game.swipe, lambda _s: None, logs.append,
                           clipboard=clip, now=0, out_dir=self.out)
        self.assertFalse(result["ok"])
        self.assertIn("no export on the clipboard", result["error"])
        self.assertTrue(result["ended_on"].startswith("unknown (RuntimeError"))
        self.assertTrue(any("did not get back to the mine" in m for m in logs))

    def test_success_that_cannot_close_says_so(self):
        clip = FakeClipboard()
        game = FakeGame(clip)
        real_tap = game.tap

        def tap(x, y):        # the close X does nothing
            if game.page == "stats_exported_bubble" and abs(x - 550) < 40:
                return
            real_tap(x, y)

        logs = []
        result = se.export(game.screen, tap, game.swipe, lambda _s: None, logs.append,
                           clipboard=clip, now=0, out_dir=self.out)
        self.assertTrue(result["ok"])
        self.assertEqual(result["ended_on"], "menu_page")
        self.assertTrue(any("did not get back to the mine" in m for m in logs))


class ReadersTest(unittest.TestCase):
    def test_templates_and_armed_state_on_live_frames(self):
        for name, export_found, armed in (("main_menu", False, False), ("stats_top", False, False),
                                          ("stats_bottom", True, False), ("stats_bottom_armed", True, True),
                                          ("stats_exported_bubble", True, False), ("mine", False, False)):
            img = frame(name)
            m = se._find(img, se.EXPORT_TPL, se.EXPORT_ROI)
            self.assertEqual(bool(m["found"]), export_found, name)
            self.assertEqual(se.is_armed(img, m), armed, name)
            self.assertEqual(bool(se._find(img, se.STATS_TILE_TPL, se.STATS_TILE_ROI)["found"]), name == "main_menu", name)
            self.assertEqual(bool(se._find(img, se.STATS_HEADER_TPL, se.STATS_HEADER_ROI)["found"]),
                             name.startswith("stats_"), name)

    def test_clipboard_bubble_is_not_a_system_sheet(self):
        # the overlay guard backs out of a system sheet; the bubble over the
        # Stats page must read as the page, so nothing presses BACK on it
        from features import overlay_guard as og
        self.assertEqual(og.classify(frame("stats_exported_bubble")), "menu_page")

    def test_parse_export_rejects_non_exports(self):
        for text in ("", "obelisk-stats-export-x", "[1, 2]", '{"stats": {}}', '{"time": 1}'):
            with self.assertRaises(se.ExportError, msg=text):
                se.parse_export(text)
        self.assertEqual(se.parse_export(json.dumps(EXPORT)), EXPORT)


class ClipCodecTest(unittest.TestCase):
    def test_round_trip_long_and_unicode_text(self):
        for text in ("", "a", "x" * 11490, '{"name": "Ünïcødé ✓"}'):
            self.assertEqual(emu_grpc.decode_clip_text(emu_grpc.encode_clip_text(text)), text)

    def test_empty_message_is_empty_text(self):
        self.assertEqual(emu_grpc.decode_clip_text(b""), "")

    def test_clipboard_calls_are_blocked_without_a_device(self):
        with self.assertRaises(emu_grpc.GrpcUnavailable):
            emu_grpc.get_client("emulator-5554")


class FakeSettings:
    def __init__(self, speed=2.12, on=True):
        self.GAME_SPEED, self.STATS_EXPORT_GAME_SPEED = speed, on


class FakeBar:
    """A clock and a timer bar: frames every `frame_s`, the bar refilling
    every `period_s`; `skip` drops the frames around those clear numbers."""

    def __init__(self, period_s=0.5538, frame_s=0.02, skip=(), jitter=None, readable=True):
        self.t, self.period, self.frame_s, self.skip = 0.0, period_s, frame_s, set(skip)
        self.jitter, self.readable = jitter, readable

    def clock(self):
        return self.t

    def screen(self):
        self.t += self.frame_s
        return "frame"

    def fill(self, _img):
        if not self.readable:
            return None
        t = self.t + (self.jitter(self.t) if self.jitter else 0.0)
        n, phase = divmod(t, self.period)
        if int(n) in self.skip and phase < 0.3 * self.period:
            return None          # bar covered over this clear
        rise = 0.85 * self.period           # live: full for the last ~15% of a tick (~470 of 554 ms)
        return min(1.0, int(phase / rise * 56) / 56)   # 56 steps, like the live bar


class MeasurePeriodTest(unittest.TestCase):
    def measure(self, bar, seconds=12.0):
        return se.measure_period(bar.screen, seconds=seconds, clock=bar.clock, read_fill=bar.fill)

    def test_the_period_is_measured_to_a_fraction_of_a_ms(self):
        period, clears = self.measure(FakeBar())
        self.assertAlmostEqual(period, 553.8, delta=1.0)
        self.assertGreaterEqual(clears, 20)

    def test_a_missed_clear_counts_as_a_whole_tick(self):
        period, clears = self.measure(FakeBar(skip=(5, 11)))
        self.assertAlmostEqual(period, 553.8, delta=1.0)

    def test_no_bar_or_too_few_clears_is_not_a_measurement(self):
        self.assertIsNone(self.measure(FakeBar(readable=False))[0])
        self.assertIsNone(self.measure(FakeBar(), seconds=3.0)[0])

    def test_every_other_clear_hidden_is_not_a_doubled_period(self):
        # review PR #112: the clears alone would give a clean 1107.6 ms
        period, reason = self.measure(FakeBar(skip=range(1, 60, 2)))
        self.assertIsNone(period)
        self.assertIn("hidden clears", reason)

    def test_the_fill_rate_agrees_on_a_real_measurement(self):
        for period_s in (0.4, 0.5538, 0.62):
            period, _ = self.measure(FakeBar(period_s=period_s))
            self.assertAlmostEqual(period, period_s * 1000, delta=1.5, msg=period_s)

    def test_irregular_clears_are_rejected(self):
        wobble = lambda t: 0.2 * ((int(t / 0.5538) * 7) % 3 - 1) * 0.5538  # noqa: E731
        self.assertIsNone(self.measure(FakeBar(jitter=wobble))[0])


class GameSpeedSyncTest(unittest.TestCase):
    """Owner 2026-12-17: log the export's and the measured speed, set the measured one."""

    def sync(self, export, measured, settings, floor=60):
        calls, logs = [], []
        out = se.sync_game_speed({"game_speed_multi": export}, measured, logs.append,
                                 patch=lambda p, source: calls.append((p, source)), settings=settings,
                                 floor=floor)
        return out, calls, logs

    def test_the_floor_modifiers_are_taken_out(self):
        """Owner 2026-12-28: 3.30x in World 1 and 2, 2.31x in World 3, 1.73x on
        floor 92. The setting flipped between 2.3 and 3.28 with the floor."""
        for floor, shown in ((60, 3.30), (84, 2.31), (92, 1.7325)):
            out, _calls, _logs = self.sync(shown, (1250 / shown, 21), FakeSettings(3.0), floor=floor)
            self.assertEqual(out, 3.30, floor)

    def test_a_misread_or_unknown_floor_does_not_change_it(self):
        for floor in (90, 60, None):          # really on a World 3 floor without a speed modifier
            out, calls, _logs = self.sync(2.31, (1250 / 2.31, 21), FakeSettings(3.30), floor=floor)
            self.assertEqual((out, calls), (None, []), floor)

    def test_the_measured_speed_is_set_and_both_are_logged(self):
        out, calls, logs = self.sync(2.2248, (553.8, 21), FakeSettings(2.12))
        self.assertEqual(out, 2.26)
        self.assertEqual(calls, [({"transmute_hold": {"GAME_SPEED": 2.26}}, "stats export")])
        self.assertEqual(logs, ["[STATS] game speed: export 2.2248, measured 2.26 (553.8 ms over 21 clears), "
                                "overall 2.26 (floor 60 runs at 1x); "
                                "GAME_SPEED 2.12 -> 2.26 (period 590 -> 553 ms)"])

    def test_an_unchanged_speed_is_logged_and_not_written(self):
        out, calls, logs = self.sync(2.2248, (553.8, 21), FakeSettings(2.26))
        self.assertIsNone(out)
        self.assertEqual(calls, [])
        self.assertIn("GAME_SPEED 2.26 unchanged", logs[0])

    def test_no_measurement_keeps_the_setting(self):
        out, calls, logs = self.sync(2.2248, (None, "3 clear(s) seen"), FakeSettings(2.26))
        self.assertEqual(calls, [])
        self.assertIn("measured - (3 clear(s) seen)", logs[0])

    def test_a_measurement_far_from_the_export_is_not_trusted(self):
        # e.g. a bar ticking at half speed: twice the period
        out, calls, logs = self.sync(2.2248, (1107.6, 10), FakeSettings(2.26))
        self.assertEqual(calls, [])
        self.assertIn("the export (expected", logs[0])

    def test_switched_off_logs_but_writes_nothing(self):
        out, calls, logs = self.sync(2.2248, (553.8, 21), FakeSettings(2.12, on=False))
        self.assertEqual(calls, [])
        self.assertIn("STATS_EXPORT_GAME_SPEED off", logs[0])

    def test_without_an_export_value_the_measurement_still_counts(self):
        out, calls, _ = self.sync(None, (553.8, 21), FakeSettings(2.12))
        self.assertEqual(out, 2.26)


class GameSpeedSyncPatchTest(unittest.TestCase):
    """Through the real settings patch: saved to user_settings.json, applied live."""

    def setUp(self):
        from unittest.mock import patch as mpatch
        import config.settings as s
        from web import config_api as api
        self.folder = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent.parent)
        self.addCleanup(self.folder.cleanup)
        root = Path(self.folder.name)
        (root / "config").mkdir()
        self.path = root / "config/user_settings.json"
        self.path.write_text(json.dumps({"transmute_hold": {"GAME_SPEED": 2.12}}), encoding="utf-8")
        for target, name, value in ((api, "BASE_DIR", root), (s, "GAME_SPEED", 2.12),
                                    (s, "STATS_EXPORT_GAME_SPEED", True), (api, "_push_log", lambda _m: None)):
            p = mpatch.object(target, name, value, create=True)
            p.start()
            self.addCleanup(p.stop)
        self.s = s

    def test_saved_and_applied(self):
        out = se.sync_game_speed({"game_speed_multi": 2.2248}, (553.8, 21), lambda _m: None, floor=60)
        self.assertEqual(out, 2.26)
        self.assertEqual(self.s.GAME_SPEED, 2.26)
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["transmute_hold"]["GAME_SPEED"], 2.26)

if __name__ == "__main__":
    unittest.main()
