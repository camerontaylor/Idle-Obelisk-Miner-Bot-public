"""features/overlay_guard: a window left over the game is cleared safely or reported
(owner 2026-12-12, "add hardening", after the 2026-12-11 23:20 Play dialog stall)."""
import threading
import unittest
from pathlib import Path
from unittest import mock

import cv2

import config.app_state as state
import config.settings as s
from features import overlay_guard as og

DATA = Path(__file__).resolve().parent / "data"


def _img(name):
    img = cv2.imread(str(DATA / name))
    assert img is not None, name
    return img


class ClassifyTest(unittest.TestCase):
    def test_play_billing_sheet(self):
        img = _img("overlay/play_billing_error_sheet.png")     # live frame 2026-12-11 23:55
        self.assertGreater(og.white_fraction(img), 0.7)
        self.assertEqual(og.classify(img), "system_sheet")

    def test_game_frames_are_never_a_sheet(self):
        # every full game frame in tests/data, snow floors included, scored <= 0.02 (2026-12-12)
        frames = [p for p in DATA.rglob("*.png") if "overlay" not in p.parts]
        checked = 0
        for p in frames:
            img = cv2.imread(str(p))
            if img is None or img.shape[:2] != (1600, 900):
                continue
            checked += 1
            self.assertLess(og.white_fraction(img), 0.1, p.name)
        self.assertGreater(checked, 100)

    def test_pages(self):
        self.assertEqual(og.classify(_img("floors/mine_deepest_floor.png")), "mine")
        self.assertEqual(og.classify(_img("freebies/store_freebie_pack.png")), "menu_page")
        self.assertEqual(og.classify(None), "no screenshot")


class RunningIconTest(unittest.TestCase):
    """The guard starts only when core.game_state's running icon is missing:
    game menus keep it (a menu opened by hand is never closed; automator
    review 2026-12-12), the Play sheet hides it."""

    def test_menus_keep_the_running_icon(self):
        from core.vision import find_template
        roi = tuple(getattr(s, "RUNNING_ROI", (8, 3, 48, 43)))
        tpl = getattr(s, "RUNNING_TEMPLATE", "game_running.png")
        for name in ("targets/workshop_page.png", "freebies/store_freebie_pack.png", "targets/main_menu.png",
                     "items/chests_page.png", "floors/floor_panel_world1_floors_1_17.png"):
            gray = cv2.imread(str(DATA / name), cv2.IMREAD_GRAYSCALE)
            self.assertTrue(find_template(gray, tpl, roi=roi, threshold=0.8)["found"], name)
        gray = cv2.imread(str(DATA / "overlay/play_billing_error_sheet.png"), cv2.IMREAD_GRAYSCALE)
        self.assertFalse(find_template(gray, tpl, roi=roi, threshold=0.8)["found"])


class _IO:
    def __init__(self, kinds, running=False, focus="com.android.vending"):
        self.kinds = list(kinds)          # classify() results, in turn (last repeats)
        self.running = running
        self.focus = focus                # focused package (None: unreadable)
        self.calls = []
        self.io = {"running": lambda: self.running,
                   "focus": lambda: self.focus,
                   "screen": lambda: "frame",
                   "back": lambda: self.calls.append("back"),
                   "close_menus": lambda log: self.calls.append("close") or "mine",
                   "incident": lambda reason, detail: self.calls.append(("incident", reason)),
                   "save": lambda img, kind: None,
                   "sleep": lambda _s: None}

    def classify(self, _img):
        return self.kinds.pop(0) if len(self.kinds) > 1 else self.kinds[0]


class FocusTest(unittest.TestCase):
    def test_focus_package(self):
        self.assertEqual(og.focus_package("  mCurrentFocus=Window{261704e u0 com.checkbox.minershminer/"
                                          "com.checkbox.minershminer.RunnerActivity}"), "com.checkbox.minershminer")
        self.assertEqual(og.focus_package("mCurrentFocus=Window{9 u0 com.android.vending/com.google.android"
                                          ".finsky.billing.acquire.SheetUiBuilderHostActivity}"), "com.android.vending")
        self.assertIsNone(og.focus_package("mCurrentFocus=null"))
        self.assertIsNone(og.focus_package(""))


class StepTest(unittest.TestCase):
    def setUp(self):
        self.lock = threading.Lock()
        patches = [mock.patch.object(s, "OVERLAY_GUARD", "on", create=True),
                   mock.patch.object(state, "automation_paused", False),
                   mock.patch.object(state, "emulator_restarting", False, create=True),
                   mock.patch.object(state, "workflows_waiting", {}),
                   mock.patch.object(state, "ingame_action_lock", self.lock),
                   mock.patch.object(og, "white_fraction", return_value=0.8)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def run_steps(self, io, times):
        host, logs = og._Host(), []
        with mock.patch.object(og, "classify", side_effect=io.classify):
            for t in times:
                og.step(host, io=io.io, log=logs.append, now=t)
        return host, logs

    def test_running_game_is_left_alone(self):
        io = _IO(["system_sheet"], running=True)
        host, logs = self.run_steps(io, [0, 100, 400])
        self.assertEqual((io.calls, logs), ([], []))

    def test_waits_a_minute_before_looking(self):
        io = _IO(["system_sheet"])
        self.run_steps(io, [0, 30, 59])
        self.assertEqual(io.calls, [])

    def test_foreign_window_gets_one_back_key_then_a_report(self):
        # the Play sheet stays: one Back press (never a tap), then a report after 5 min
        io = _IO(["system_sheet"])
        host, logs = self.run_steps(io, [0, 60, 70, 80, 90, 310, 320])
        self.assertEqual(io.calls, ["back", ("incident", "overlay_stall")])
        self.assertTrue(any("never a tap" in m for m in logs))
        self.assertTrue(any("focus com.android.vending" in m for m in logs))
        self.assertTrue(any(m.startswith("[OVERLAY] stalled:") for m in logs))

    def test_foreign_focus_without_a_white_sheet_still_gets_back(self):
        io = _IO(["unknown"], focus="com.android.vending")
        self.run_steps(io, [0, 60])
        self.assertEqual(io.calls, ["back"])

    def test_never_back_while_the_game_has_the_focus(self):
        # even a white frame gets no Back when the focus is the game (automator note 2026-12-12)
        io = _IO(["system_sheet"], focus="com.checkbox.minershminer")
        host, logs = self.run_steps(io, [0, 60, 70, 310])
        self.assertEqual(io.calls, [("incident", "overlay_stall")])

    def test_unreadable_focus_falls_back_to_the_white_sheet(self):
        io = _IO(["system_sheet"], focus=None)
        self.run_steps(io, [0, 60])
        self.assertEqual(io.calls, ["back"])
        io = _IO(["unknown"], focus=None)
        self.run_steps(io, [0, 60])
        self.assertEqual(io.calls, [])

    def test_back_then_store_underneath_is_closed(self):
        # 23:20 case: Play sheet over the Store -> Back, then the Store's X
        io = _IO(["system_sheet", "menu_page"])
        orig = io.io["back"]

        def back():
            orig()
            io.focus = "com.checkbox.minershminer"      # the sheet is gone
        io.io["back"] = back
        self.run_steps(io, [0, 60])
        self.assertEqual(io.calls, ["back", "close"])

    def test_menu_left_open_is_closed(self):
        io = _IO(["menu_page"], focus="com.checkbox.minershminer")
        self.run_steps(io, [0, 60])
        self.assertEqual(io.calls, ["close"])

    def test_unknown_screen_gets_no_input_and_one_report(self):
        io = _IO(["unknown"], focus="com.checkbox.minershminer")
        host, logs = self.run_steps(io, [0, 60, 200, 300, 400, 900])
        self.assertEqual(io.calls, [("incident", "overlay_stall")])

    def test_lock_busy_means_no_input(self):
        io = _IO(["system_sheet"])
        self.lock.acquire()
        try:
            self.run_steps(io, [0, 60, 70])
        finally:
            self.lock.release()
        self.assertEqual(io.calls, [])

    def test_paused_or_off_resets(self):
        io = _IO(["system_sheet"])
        with mock.patch.object(state, "automation_paused", True):
            host, _ = self.run_steps(io, [0, 60, 400])
        self.assertEqual(io.calls, [])
        self.assertIsNone(host.since)
        with mock.patch.object(s, "OVERLAY_GUARD", "off", create=True):
            self.run_steps(io, [0, 60, 400])
        self.assertEqual(io.calls, [])

    def test_recovery_resets_and_logs(self):
        io = _IO(["unknown"], focus="com.checkbox.minershminer")
        host, logs = og._Host(), []
        with mock.patch.object(og, "classify", side_effect=io.classify):
            og.step(host, io=io.io, log=logs.append, now=0)
            og.step(host, io=io.io, log=logs.append, now=60)
            io.running = True
            og.step(host, io=io.io, log=logs.append, now=90)
        self.assertIn("[OVERLAY] game visible again after 1.5 min", logs)
        self.assertIsNone(host.since)


if __name__ == "__main__":
    unittest.main()


class TapToContinueTest(unittest.TestCase):
    """2026-12-20 02:21: "WORLD 3 UNLOCKED! ... Tap anywhere to continue" after the
    World 3 Monument was built held the bot 40 min on "game not running"."""

    def test_the_celebration_is_its_own_kind(self):
        img = _img("overlay/world3_unlocked.png")
        self.assertEqual(og.classify(img), "tap_to_continue")
        x, y = og.continue_label(img)
        self.assertLess(abs(x - 450) + abs(y - 1250), 10)
        for other in ("overlay/play_billing_error_sheet.png", "floors/mine_deepest_floor.png",
                      "freebies/store_freebie_pack.png", "targets/main_menu.png"):
            self.assertIsNone(og.continue_label(_img(other)), other)

    def test_one_tap_on_the_label_then_menus_closed(self):
        lock = threading.Lock()
        img = _img("overlay/world3_unlocked.png")
        frames = [img, _img("targets/main_menu.png")]
        calls, logs = [], []
        io = {"running": lambda: False, "focus": lambda: "com.checkbox.minershminer",
              "screen": lambda: frames.pop(0) if len(frames) > 1 else frames[0],
              "back": lambda: calls.append("back"), "tap": lambda x, y: calls.append(("tap", x, y)),
              "close_menus": lambda log: calls.append("close") or "mine",
              "incident": lambda r, d: calls.append("incident"), "save": lambda i, k: None,
              "sleep": lambda _s: None}
        with mock.patch.object(s, "OVERLAY_GUARD", "on", create=True), \
                mock.patch.object(state, "automation_paused", False), \
                mock.patch.object(state, "emulator_restarting", False, create=True), \
                mock.patch.object(state, "workflows_waiting", {}), \
                mock.patch.object(state, "ingame_action_lock", lock):
            host = og._Host()
            og.step(host, io=io, log=logs.append, now=0)
            og.step(host, io=io, log=logs.append, now=60)
        self.assertEqual([c[0] if isinstance(c, tuple) else c for c in calls], ["tap", "close"])
        self.assertNotIn("back", calls)
        self.assertTrue(any("Tap anywhere to continue" in m for m in logs))
