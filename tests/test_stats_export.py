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


if __name__ == "__main__":
    unittest.main()
