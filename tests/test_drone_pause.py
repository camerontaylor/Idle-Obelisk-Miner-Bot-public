"""Drone pause mode button (features/drone_pause.py)."""
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import numpy as np

from features import drone_pause as dp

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
        frames = [self._frame(231, 1139), self._frame(231, 1139)]        # never Gem
        taps = []
        with mock.patch.object(workflows, "get_screen", side_effect=lambda *a, **k: (frames.pop(0), 900, 1600)), \
                mock.patch.object(workflows, "tap", side_effect=lambda x, y, **k: taps.append((x, y)) or True), \
                mock.patch.object(workflows, "_interruptible_sleep"), mock.patch.object(workflows, "_log_step"):
            self.assertFalse(workflows._verify_bomb_selected("gem", 139, 1131, 3, {}))
        self.assertEqual(len(taps), 1)                                    # one more tap, then fail
        frames = [self._frame(139, 1131)]
        with mock.patch.object(workflows, "get_screen", side_effect=lambda *a, **k: (frames.pop(0), 900, 1600)), \
                mock.patch.object(workflows, "_interruptible_sleep"), mock.patch.object(workflows, "_log_step"):
            self.assertTrue(workflows._verify_bomb_selected("gem", 139, 1131, 3, {}))

    def test_rotation_selects_are_verified(self):
        from config import config_workflows
        for slug in ("bomb_gem_chain", "bomb_rotation_fire"):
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


class GrainbowWiringTest(unittest.TestCase):
    def setUp(self):
        dp._last_mode = None
        dp._saved = 0.0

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

    def test_grainbow_workflow_and_step_validate(self):
        from config import config_workflows, validation
        from features import workflows
        self.assertIn("farm_pulse", workflows._STEP_EXECUTORS)
        wf = config_workflows.WORKFLOWS["grainbow_fire"]
        self.assertEqual([st["type"] for st in wf["steps"]][-1], "farm_pulse")
        out = validation.validate_workflows({"grainbow_fire": wf})     # raises on a bad step
        self.assertEqual(out["grainbow_fire"]["steps"][-1]["type"], "farm_pulse")


if __name__ == "__main__":
    unittest.main()
