"""Drone pause mode button (features/drone_pause.py)."""
import itertools
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import numpy as np

from features import drone_pause as dp
from tests.frame_helpers import make_frame

ROOT = Path(__file__).resolve().parents[1]


def _frame(mode):
    img = np.zeros((1600, 900, 3), np.uint8)
    if mode is not None:
        x1, y1, x2, y2 = dp.ROI
        img[y1:y2, x1:x2] = dp._load()[mode].astype(np.uint8)
    return img


class DronePauseTest(unittest.TestCase):
    def setUp(self):
        dp._last_mode = None
        dp._saved = 0.0

    def test_each_mode_is_recognised_exactly(self):
        for mode in dp.MODES:
            self.assertEqual(dp.classify(_frame(mode))[0], mode)

    def test_golden_and_rainbow_stay_apart(self):
        img = _frame("golden")
        x1, y1, x2, y2 = dp.ROI
        img[y1:y2, x1:x2] = np.clip(img[y1:y2, x1:x2].astype(int) + 4, 0, 255)   # a changed look
        self.assertIsNone(dp.classify(img)[0])

    def test_detector_hits_on_a_mode_change(self):
        with mock.patch.object(dp, "bot_log"):
            self.assertEqual(dp.detect(make_frame(_frame("off"))), "mode off")
            self.assertIsNone(dp.detect(make_frame(_frame("off"))))
            self.assertEqual(dp.detect(make_frame(_frame("grainbow"))), "mode grainbow")

    def test_watch_logs_changes_and_saves_an_unknown_look(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(dp.s, "TEMP_DIR", Path(tmp)), \
                mock.patch.object(dp, "bot_log") as log:
            self.assertEqual(dp.watch(_frame("off"), lambda: True), "off")
            self.assertEqual(dp.watch(_frame("off"), lambda: True), "off")
            self.assertEqual(log.call_count, 1)                       # only the change
            self.assertEqual(dp.watch(_frame("grainbow"), lambda: True), "grainbow")
            self.assertIn("grainbow (was off)", log.call_args.args[0])
            self.assertIsNone(dp.watch(_frame(None), lambda: False))  # panel closed: ignored
            self.assertEqual(log.call_count, 2)
            self.assertIsNone(dp.watch(_frame(None), lambda: True))
            self.assertIn("looks different", log.call_args.args[0])
            self.assertEqual(len(list(Path(tmp, "catch_debug").glob("dronepause_*.png"))), 1)

    def test_set_mode_taps_until_the_wanted_mode(self):
        order = list(dp.MODES)
        state = {"i": 0}
        taps = []

        def tap(x, y):
            taps.append((x, y))
            state["i"] = (state["i"] + 1) % len(order)

        ok = dp.set_mode(lambda: _frame(order[state["i"]]), tap, lambda _s: None, "grainbow", log=lambda _m: None)
        self.assertTrue(ok)
        self.assertEqual(taps, [dp.BUTTON] * 3)
        self.assertFalse(dp.set_mode(lambda: _frame(None), tap, lambda _s: None, "off", log=lambda _m: None))


class BombSelectTest(unittest.TestCase):
    """Gold selection frame (features/bomb_select.py) before a Fire All."""

    def _frame(self, cx, cy):
        import cv2
        img = np.zeros((1600, 900, 3), np.uint8)
        cv2.rectangle(img, (cx - 39, cy - 40), (cx + 40, cy + 39), (75, 196, 236), 5)
        return img

    def test_frame_must_surround_the_tapped_slot(self):
        from features import bomb_select
        img = self._frame(231, 1139)                         # Cherry selected (2026-12-04 frame)
        self.assertTrue(bomb_select.selected_at(img, 231, 1140)[0])
        self.assertFalse(bomb_select.selected_at(img, 139, 1131)[0])      # Gem tapped: not selected
        self.assertFalse(bomb_select.selected_at(np.zeros((1600, 900, 3), np.uint8), 139, 1131)[0])

    def test_click_template_verify_retries_then_fails(self):
        from features import workflows
        # The verification polls a few frames per attempt (2026-12-14), so the
        # source repeats: this slot is never Gem here.
        frames = itertools.repeat(self._frame(231, 1139))
        taps = []
        with mock.patch.object(workflows, "get_screen", side_effect=lambda *a, **k: (next(frames), 900, 1600)), \
                mock.patch.object(workflows, "tap", side_effect=lambda x, y, **k: taps.append((x, y)) or True), \
                mock.patch.object(workflows, "_interruptible_sleep"), mock.patch.object(workflows, "_log_step"):
            self.assertFalse(workflows._verify_bomb_selected("gem", 139, 1131, 3, {}))
        self.assertEqual(len(taps), 1)                                    # one more tap, then fail
        frames = itertools.repeat(self._frame(139, 1131))
        with mock.patch.object(workflows, "get_screen", side_effect=lambda *a, **k: (next(frames), 900, 1600)), \
                mock.patch.object(workflows, "_interruptible_sleep"), mock.patch.object(workflows, "_log_step"):
            self.assertTrue(workflows._verify_bomb_selected("gem", 139, 1131, 3, {}))

    def test_rotation_selects_are_verified(self):
        from config import config_workflows
        # bomb_gem_chain is one bomb_chain step since 2026-12-05 (it always verifies;
        # tests/test_bomb_chain.py); the excess-clearing selects stay click_template.
        self.assertEqual([st["type"] for st in config_workflows.WORKFLOWS["bomb_gem_chain"]["steps"]], ["bomb_chain"])
        for slug in ("bomb_rotation_fire",):
            steps = config_workflows.WORKFLOWS[slug]["steps"]
            flat = []
            def walk(ss):
                for st in ss or []:
                    flat.append(st)
                    for br in st.get("branches") or []:
                        walk(br.get("steps"))
                    walk(st.get("else_steps"))
            walk(steps)
            selects = [st for st in flat if str(st.get("note", "")).startswith("select the")]
            self.assertTrue(selects, slug)
            self.assertTrue(all(st.get("verify_selected") for st in selects), slug)


class WatchHookTest(unittest.TestCase):
    """drone_pause.watch (the drone_pause watcher on the watch list)."""

    def setUp(self):
        dp._last_mode = None
        dp._saved = 0.0

    def tearDown(self):
        dp._last_mode = None   # a set pause mode would make the lootbug wait in later tests

    def test_unknown_look_with_a_pause_mode_calls_on_active(self):
        calls = []
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(dp.s, "TEMP_DIR", Path(tmp)), \
                mock.patch.object(dp, "bot_log"):
            dp.watch(_frame("off"), lambda: True, on_active=calls.append)
            dp.watch(_frame(None), lambda: True, on_active=calls.append)
            self.assertEqual(calls, [])                          # mode off: no pause expected
            dp.watch(_frame("grainbow"), lambda: True, on_active=calls.append)
            dp.watch(_frame(None), lambda: True, on_active=calls.append)
            dp.watch(_frame(None), lambda: True, on_active=calls.append)   # not rate-limited here
            self.assertEqual(len(calls), 2)
            self.assertIn("mode grainbow", calls[0])


DATA = Path(__file__).parent / "data" / "grainbow"


class RainbowDetectorTest(unittest.TestCase):
    def frames(self, kind):
        import cv2
        return [cv2.imread(str(DATA / f"{kind}_{i}.png")) for i in range(3)]

    def test_flower_floor_and_founders_crates_are_not_rainbow(self):
        """2026-12-05 05:05 and 08:44: a Founders crate on floor 40 (flower
        ores, robot heads) read as rainbow (7 buckets, entropy 1.8), so two
        Grainbow runs never saw it gone and timed out after 60 s."""
        import cv2
        from features import catcher
        img = {n: cv2.imread(str(DATA / f"{n}.png"))
               for n in ("floor40_crate_0", "floor40_crate_1", "floor40_plain", "floor40_rainbow", "crates_dark_floor")}
        for name in ("floor40_crate_0", "floor40_crate_1", "floor40_plain", "crates_dark_floor"):
            self.assertFalse(catcher.rainbow_burst(img[name])[0], name)
        self.assertTrue(catcher.rainbow_burst(img["floor40_rainbow"])[0])     # a real rainbow set on floor 40
        for kind in ("paused", "running", "snow"):
            self.assertTrue(all(catcher.rainbow_burst(f)[0] for f in self.frames(kind)), kind)


class PauseModeTest(unittest.TestCase):
    """floors._manage_drone_mode keeps the pause mode off now that the
    hunting workflow is gone (docs/COMBO_ROWS_PLAN.md PR 1)."""

    def frames(self, kind):
        import cv2
        return [cv2.imread(str(DATA / f"{kind}_{i}.png")) for i in range(3)]

    def test_a_guessed_floor_changes_no_mode(self):
        """Owner: only fall back to safer actions - a guessed or unknown floor
        changes nothing (the drone table answers None there)."""
        from features import floors
        with mock.patch("features.drone_pause.set_mode") as set_mode, \
                mock.patch("features.drone_pause.classify", return_value=("rainbow", 0.0)):
            floors._manage_drone_mode(None, None, None, self.frames("running")[0],
                                      lambda m: None, want=None, why="guard 1")
        set_mode.assert_not_called()

    def test_the_pause_mode_goes_off_with_a_rainbow_showing(self):
        """The rainbow-skip (leave the mode on for the hunting run) went with
        Grainbow: a mode found on is switched off even with a rainbow floor on
        the screen."""
        from features import floors
        snow, logs = self.frames("snow")[0], []
        with mock.patch("features.drone_pause.classify", return_value=("rainbow", 0.0)), \
                mock.patch("features.drone_pause.set_mode", return_value=True) as set_mode:
            floors._manage_drone_mode(lambda: snow, None, None, snow, logs.append,
                                      want="off", why="guard 4")
        set_mode.assert_called_once()
        self.assertEqual(set_mode.call_args.args[3], "off")
        self.assertIn("[DRONE] drone pause mode rainbow -> off", logs[0])


class FixTogglesTest(unittest.TestCase):
    """The toggle helper taps only the toggle it was told to change."""

    def test_fix_toggles_pauses_the_right_toggle(self):
        from unittest import mock
        taps = []
        looks = iter(["running", "paused"])
        with mock.patch.object(dp, "toggle_state",
                               side_effect=lambda name, img: next(looks) if name == "right" else None):
            dp.fix_toggles(lambda: "img", lambda x, y: taps.append((x, y)), lambda s: None,
                                    "img", lambda m: None, want={"chain": None, "right": "paused"})
        self.assertEqual(taps, [dp.TOGGLES["right"]["button"]])


class DronesOnBeforeLeavingTest(unittest.TestCase):
    """Owner 2026-12-12: drones back on before any tap that leaves the mine
    (core.tapper leave hook), never while the owner's pause is on."""

    def setUp(self):
        from features import floors
        self.floors = floors
        self.saved = floors.S._drones_paused

    def tearDown(self):
        self.floors.S._drones_paused = self.saved

    def test_leave_boxes(self):
        from core import tapper
        for xy in ((450, 1508), (100, 1511), (765, 1512), (816, 1407), (843, 1027)):
            self.assertTrue(tapper.leaves_mine(*xy), xy)
        for xy in ((816, 1302), (681, 1073), (430, 810), (658, 1413), (843, 660)):
            self.assertFalse(tapper.leaves_mine(*xy), xy)
        self.assertIs(tapper._leave_hook, self.floors._leave_mine_hook)

    def run_resume(self, panel_open=True, look="paused", paused_owner=False, on_mine=True):
        import config.app_state as state
        f = self.floors
        f.S._drones_paused = True
        img = np.zeros((1600, 900, 3), np.uint8)
        taps = []
        panel = {"open": panel_open}

        def found(gray, tpl, roi, thr):
            if tpl == f.EXP_BOMB:
                return {"found": panel["open"]}
            return {"found": True, "cx": 816, "cy": 1302}

        def tap(x, y):
            taps.append((x, y))
            panel["open"] = not panel["open"] if (x, y) == (816, 1302) else panel["open"]
        with mock.patch.object(f, "on_mine", return_value=on_mine), \
                mock.patch.object(f, "_found", side_effect=found), \
                mock.patch.object(dp, "right_state", return_value=look), \
                mock.patch.object(dp, "fix_toggle", side_effect=lambda *a, **k: taps.append("toggle") or True), \
                mock.patch.object(state, "automation_paused", paused_owner, create=True):
            ok = f.resume_drones_for_leaving(lambda m: None, lambda: img, tap, lambda s: None)
        return ok, taps

    def test_panel_open_toggle_only(self):
        ok, taps = self.run_resume()
        self.assertTrue(ok)
        self.assertEqual(taps, ["toggle"])
        self.assertFalse(self.floors.S._drones_paused)
        # Phase 4c: the drone table's "leaving the mine: running" row is the
        # authority this hook acts on (owner 2026-12-12).
        self.assertEqual(self.floors.S.last_trace.get("right_leave"), "running")
        self.assertIn("leaving the mine", self.floors.S.last_trace.get("right_leave_because", ""))

    def test_panel_closed_opens_toggles_and_closes(self):
        ok, taps = self.run_resume(panel_open=False)
        self.assertTrue(ok)
        self.assertEqual(taps, [(816, 1302), "toggle", (816, 1302)])

    def test_no_taps_when_paused_by_owner_or_off_the_mine_or_not_paused(self):
        self.assertEqual(self.run_resume(paused_owner=True), (False, []))
        self.assertEqual(self.run_resume(on_mine=False), (False, []))
        self.floors.S._drones_paused = False
        self.assertFalse(self.floors.resume_drones_for_leaving(lambda m: None, lambda: None, None))

    def test_tap_runs_the_hook_once(self):
        from core import tapper
        calls = []
        with mock.patch.object(tapper, "_leave_hook", lambda x, y: calls.append((x, y)) or tapper.tap(816, 1302)), \
                mock.patch.object(tapper, "send_input"), mock.patch.object(tapper.stuck_guard, "note_tap"):
            tapper.tap(450, 1508)
            tapper.tap(430, 810)
        self.assertEqual(calls, [(450, 1508)])
