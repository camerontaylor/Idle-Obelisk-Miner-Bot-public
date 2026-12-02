"""Core-loop helpers added 2026-12-02: run tracking and prestige timing,
event ore slots on a live frame, and affordable-button detection."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import cv2

import config.app_state as state
from features import event_collect, run_tracker, workflows

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests/data"


class RunTrackerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patches = [patch.object(run_tracker.s, "TEMP_DIR", Path(self.tmp.name)),
                   patch.object(run_tracker, "bot_log", lambda *a, **k: None)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)
        run_tracker.reset_for_tests()
        state.current_level = 100
        state.current_level_ts = 0.0

    def feed(self, readings, start=1000.0, step=60.0):
        ts = start
        for level in readings:
            run_tracker.note_level(level, ts)
            ts += step
        return ts - step

    def test_single_misread_is_filtered(self):
        self.feed([50, 51, 52, 3, 53, 54])
        snap = run_tracker._run
        self.assertEqual(snap["best_level"], 53)
        self.assertEqual(snap["run_start_ts"], 1000.0)

    def test_confirmed_drop_starts_a_new_run(self):
        last = self.feed([120, 121, 122, 30, 45, 60])
        self.assertLess(run_tracker._run["best_level"], 100)
        self.assertGreater(run_tracker._run["run_start_ts"], 1000.0)
        self.assertLessEqual(run_tracker._run["run_start_ts"], last)

    def test_prestige_due_when_stall_exceeds_ratio_of_run_time(self):
        run_tracker.mark_prestige()
        start = run_tracker._run["run_start_ts"]
        run_tracker._run.update(best_level=130, last_levelup_ts=start + 1500)
        state.current_level_ts = start + 1600
        due, why = run_tracker.prestige_due(now=start + 1600)       # stall 100 s < 120 s minimum
        self.assertFalse(due, why)
        state.current_level_ts = start + 1700
        due, why = run_tracker.prestige_due(now=start + 1700)       # stall 200 s >= 0.08 * 1700 s
        self.assertTrue(due, why)

    def test_not_due_below_min_level_or_without_fresh_reading(self):
        run_tracker.mark_prestige()
        start = run_tracker._run["run_start_ts"]
        run_tracker._run.update(best_level=40, last_levelup_ts=start)
        state.current_level_ts = start + 3000
        self.assertFalse(run_tracker.prestige_due(now=start + 3000)[0])
        run_tracker._run.update(best_level=130)
        state.current_level_ts = start
        due, why = run_tracker.prestige_due(now=start + 3000)
        self.assertFalse(due)
        self.assertIn("no recent level reading", why)

    def test_mark_prestige_resets_best_level(self):
        self.feed([140, 141, 142])
        run_tracker.mark_prestige()
        self.assertEqual(run_tracker._run["best_level"], 0)


class EventSlotsTest(unittest.TestCase):
    def test_live_frame_occupied_slots(self):
        img = cv2.imread(str(DATA / "event/event_fight_16_ores.png"))
        found = set(event_collect.occupied_slots(img))
        self.assertEqual(len(found), 16)
        for empty in [(250, 357), (250, 597), (250, 917), (250, 1157), (650, 917), (650, 1077)]:
            self.assertNotIn(empty, found)

    def test_fight_page_detection(self):
        event = cv2.imread(str(DATA / "event/event_fight_16_ores.png"))
        mine = cv2.imread(str(DATA / "event/mine_with_event_button.png"))
        self.assertTrue(event_collect.on_fight_page(event))
        self.assertFalse(event_collect.on_fight_page(mine))


class LitButtonsTest(unittest.TestCase):
    def test_only_the_affordable_artifact_upgrade_is_lit(self):
        img = cv2.imread(str(DATA / "prestige/prestige_artifacts_one_lit.png"))
        lit = workflows._lit_buttons(img, (640, 150, 870, 1465), 130)
        self.assertEqual(len(lit), 1)
        x, y = lit[0]
        self.assertTrue(740 <= x <= 810 and 580 <= y <= 640, lit)

    def test_red_tier2_card_is_not_a_button(self):
        img = cv2.imread(str(DATA / "prestige/prestige_tier2_red_card.png"))
        self.assertEqual(workflows._lit_buttons(img, (640, 150, 870, 1465), 130), [])


class TapLitButtonsConfirmTest(unittest.TestCase):
    @staticmethod
    def frame(balance):
        import numpy as np
        img = np.zeros((1600, 900, 3), np.uint8)
        img[600:670, 680:860] = (42, 30, 166)          # one lit button
        img[180:220, 730:898] = balance                  # balance display
        return img

    def test_keeps_buying_while_the_balance_changes(self):
        frames = [self.frame(10), self.frame(60), self.frame(60), self.frame(60), self.frame(60)]
        taps = []
        step = {"roi": [640, 150, 870, 1465], "max_taps": 30, "wait_s": 0,
                "confirm_roi": [730, 180, 898, 220]}
        with patch.object(workflows, "get_screen", side_effect=lambda *a, **k: (frames.pop(0), 900, 1600)), \
                patch.object(workflows, "tap", side_effect=lambda x, y, **k: taps.append((x, y)) or True), \
                patch.object(workflows, "_log_step", lambda *a, **k: None):
            self.assertTrue(workflows._step_tap_lit_buttons(step, {}))
        # tap, (changed) tap, (unchanged 1) tap, (unchanged 2) stop
        self.assertEqual(len(taps), 3)


if __name__ == "__main__":
    unittest.main()
