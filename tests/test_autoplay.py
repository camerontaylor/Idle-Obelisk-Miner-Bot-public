import contextlib
"""Core-loop helpers added 2026-12-02: run tracking and prestige timing,
event ore slots on a live frame, and affordable-button detection."""
from features import floor_view
import collections
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest import mock
from unittest.mock import patch

import cv2
import numpy as np

import config.app_state as state
from features import event_collect, founders, run_tracker, workflows
from tests.frame_helpers import isolate_temp, make_frame

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests/data"


def combo_rows(**other):
    """Patch the combo rows an auto-fire check reads: the deep preset's rows,
    with these parts replacing the `other` row's (the row of a plain climb)."""
    from config import strategies
    from features.beliefs import Belief
    from features.policy import combos
    rows = {name: combos.with_defaults(combos.validate_row(value), strategies.COMBO_DEFAULTS)
            for name, value in strategies.COMBO_ROWS["deep"].items()}
    rows["other"] = combos.validate_row({**rows["other"], **other})
    return mock.patch("features.beliefs.combo_rows_belief", return_value=Belief(rows, "test", None))


# A row whose bomb changes with the floor: a guessed floor cannot name its bomb.
FLOOR_STEP_ROW = dict(auto="exp", pulse="off", steps=[{"from": 50, "auto": "mega"}])
SETTLED = {"status": "switched", "want": None, "hold_s": 0.0, "fails": 0, "why": ""}


class RunTrackerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        from features import prestige_hold
        patches = [patch.object(run_tracker.s, "TEMP_DIR", Path(self.tmp.name)),
                   patch.object(run_tracker, "bot_log", lambda *a, **k: None),
                   # the prestige hold (tests/test_prestige_hold.py) would take a screenshot
                   patch.object(prestige_hold, "check", return_value=(False, ""))]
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

    def test_two_misreads_do_not_start_a_new_run(self):
        self.feed([125, 125, 125], start=1000.0, step=5.0)
        start = run_tracker._run["run_start_ts"]
        self.feed([25, 25], start=1015.0, step=5.0)
        self.assertEqual(run_tracker._run["run_start_ts"], start)
        self.assertEqual(run_tracker._run["best_level"], 125)

    def test_a_good_read_between_misreads_does_not_start_a_new_run(self):
        self.feed([125, 125, 125], start=1000.0, step=5.0)
        start = run_tracker._run["run_start_ts"]
        self.feed([25, 125, 25], start=1015.0, step=5.0)
        self.assertEqual(run_tracker._run["run_start_ts"], start)
        self.assertEqual(run_tracker._run["best_level"], 125)

    def test_three_readings_below_best_start_a_new_run(self):
        self.feed([125, 125, 125], start=1000.0, step=5.0)
        start = run_tracker._run["run_start_ts"]
        self.feed([30, 31, 32], start=1015.0, step=5.0)
        self.assertGreater(run_tracker._run["run_start_ts"], start)
        self.assertEqual(run_tracker._run["run_start_ts"], 1025.0)
        self.assertEqual(run_tracker._run["best_level"], 31)

    def test_levelup_dates_from_its_first_reading(self):
        """2026-12-08 12:09: the median filter saw 125 one scan late."""
        self.feed([124, 124, 124, 125, 125], start=1000.0, step=60.0)
        self.assertEqual(run_tracker._run["best_level"], 125)
        self.assertEqual(run_tracker._run["last_levelup_ts"], 1180.0)   # the first 125, not 1240

    def test_manual_prestige_resets_the_floor_state(self):
        """2026-12-07 20:47: a manual prestige (level drop) left the previous
        run's deepest floor in floors, so the climb counted as done."""
        from features import floors
        floors.S._max_floor, floors.S._world1_done = 72, True
        with patch.object(run_tracker, "bot_log", lambda *a, **k: None):
            self.feed([50, 51, 52, 3, 53, 54])          # a misread: no reset
            self.assertEqual(floors.S._max_floor, 72)
            self.feed([120, 121, 122, 30, 45, 60], start=5000.0)
        self.assertIsNone(floors.S._max_floor)
        self.assertFalse(floors.S._world1_done)

    def test_xp_predictor_knows_a_slow_level_at_its_start(self):
        """HUD XP is cumulative: 5e11 XP/min and 6e12 still to go is 12 min,
        over 8% of a 30-min run, so it is due at once (the stall rule would
        wait 2.4 min); a bomb switch starts a new rate window."""
        run_tracker.mark_prestige()
        start = run_tracker._run["run_start_ts"]
        run_tracker._run.update(best_level=140, last_levelup_ts=start + 1790)
        t = start + 1740
        run_tracker.note_xp(139, 3.0e13, 3.04e13, "exp", ts=t)          # crosses a level-up
        run_tracker.note_xp(140, 3.05e13, 3.65e13, "exp", ts=t + 60)
        due, why = run_tracker.predict_due(ratio=0.08, now=t + 60)
        self.assertIsNotNone(due, why)
        self.assertTrue(due, why)
        self.assertEqual(run_tracker._run["predict_first"][1], 140)
        run_tracker.note_xp(140, 3.1e13, 3.65e13, "veinmorph", ts=t + 120)
        due, why = run_tracker.predict_due(ratio=0.08, now=t + 120)
        self.assertIsNone(due, why)                                     # one reading under the new bomb
        self.assertIn("too few readings", why)

    def test_projection_at_a_fixed_rate(self):
        """Cumulative HUD XP (2026-12-08): holding at level 136 after 30 min,
        Exp on (2.6e12 XP/min, floor 46) keeps going to ~143; without Exp
        (6e11) the next level already fails the 8% rule."""
        thr = 250 * (1.2 ** 136 - 1)
        left = thr * 0.2 / 1.2 / 2                       # half a level to go
        lv, t = run_tracker.project(136, left / 2.6e12, thr, 2.6e12, 30.0, 0.08)
        self.assertIn(lv, (142, 143, 144))
        lv, _t = run_tracker.project(136, left / 6e11, thr, 6e11, 30.0, 0.08)
        self.assertLessEqual(lv, 137)

    def test_xp_rule_step_uses_the_prediction_and_falls_back_to_the_stall(self):
        from features import workflows
        step = {"type": "prestige_check", "rule": "xp", "ratio": 0.08}
        with patch.object(workflows, "_log_step"), patch.object(workflows, "_note_hit"), \
                patch.object(workflows, "_saved_target_enabled", return_value=""):
            with patch.object(run_tracker, "predict_due", return_value=(False, "XP predictor: not due")), \
                    patch.object(run_tracker, "prestige_due", return_value=(True, "stall")) as stall:
                workflows._step_prestige_check(step, {})
                self.assertTrue(workflows._last_click_template_missed)    # not due: the prediction wins
                stall.assert_not_called()
            with patch.object(run_tracker, "predict_due", return_value=(None, "XP predictor: no rate")), \
                    patch.object(run_tracker, "prestige_due", return_value=(True, "stall")):
                workflows._last_click_template_missed = False
                workflows._step_prestige_check(step, {})
                self.assertFalse(workflows._last_click_template_missed)   # due by the stall fallback

    def test_target_level_ignores_the_rate(self):
        """Owner 2026-12-08: PRESTIGE_TARGET_LEVEL set -> due exactly from that level."""
        from features import workflows
        step = {"type": "prestige_check", "rule": "xp", "min_run_s": 600}
        snap = {"best_level": 142, "stall_s": 30.0, "run_s": 1800.0}
        with patch.object(workflows, "_log_step"), patch.object(workflows, "_note_hit"), \
                patch.object(workflows, "_saved_target_enabled", return_value=""), \
                patch.object(workflows.s, "PRESTIGE_TARGET_LEVEL", 143, create=True), \
                patch.object(run_tracker, "predict_due", return_value=(True, "rate says due")) as pred:
            with patch.object(run_tracker, "snapshot", return_value=snap):
                workflows._step_prestige_check(step, {})
                self.assertTrue(workflows._last_click_template_missed)       # 142 < 143
            with patch.object(run_tracker, "snapshot", return_value=dict(snap, best_level=143)):
                workflows._last_click_template_missed = False
                workflows._step_prestige_check(step, {})
                self.assertFalse(workflows._last_click_template_missed)      # due at 143
            pred.assert_not_called()

    def test_max_level_buffer_waits_for_the_exp_bomb(self):
        """Owner 2026-12-09 21:40: from the target to PRESTIGE_MAX_LEVEL, prestige once
        the Exp Bomb is out; at the max regardless."""
        from features import workflows
        step = {"type": "prestige_check", "rule": "xp", "min_run_s": 600}
        snap = {"best_level": 164, "stall_s": 30.0, "run_s": 4000.0}

        def check(level, exp):
            workflows._last_click_template_missed = False
            with patch.object(run_tracker, "snapshot", return_value=dict(snap, best_level=level)), \
                    patch.object(workflows, "_exp_stock", return_value=exp):
                workflows._step_prestige_check(step, {})
            return not workflows._last_click_template_missed

        with patch.object(workflows, "_log_step"), patch.object(workflows, "_note_hit"), \
                patch.object(workflows, "_saved_target_enabled", return_value=""), \
                patch.object(workflows.s, "PRESTIGE_TARGET_LEVEL", 162, create=True), \
                patch.object(workflows.s, "PRESTIGE_MAX_LEVEL", 170, create=True):
            self.assertFalse(check(161, 0))            # below the target: never
            self.assertFalse(check(164, 900))          # Exp left: keep levelling
            self.assertFalse(check(164, None))         # unread: keep levelling
            self.assertTrue(check(164, 12))            # Exp out
            self.assertTrue(check(170, 900))           # the max
            with patch.object(workflows.s, "PRESTIGE_MAX_LEVEL", 0, create=True):
                self.assertTrue(check(162, 900))       # off: the target alone

    def test_pets_mode_prestiges_at_its_own_level_without_the_buffer(self):
        """Owner 2026-12-10, FLOOR_PRIORITY pets: a faster cycle at PETS_PRESTIGE_LEVEL;
        PRESTIGE_TARGET_LEVEL and the PRESTIGE_MAX_LEVEL Exp buffer do not apply."""
        from features import floors, workflows
        step = {"type": "prestige_check", "rule": "xp", "min_run_s": 600}
        snap = {"best_level": 150, "stall_s": 30.0, "run_s": 2300.0}

        def check(level, mode="pets", pets=150):
            workflows._last_click_template_missed = False
            with patch.object(run_tracker, "snapshot", return_value=dict(snap, best_level=level)), \
                    patch.object(workflows, "_exp_stock", return_value=900), \
                    patch.object(floors.s, "FLOOR_PRIORITY", mode, create=True), \
                    patch.object(workflows.s, "PETS_PRESTIGE_LEVEL", pets, create=True):
                workflows._step_prestige_check(step, {})
            return not workflows._last_click_template_missed

        with patch.object(workflows, "_log_step"), patch.object(workflows, "_note_hit"), \
                patch.object(workflows, "_saved_target_enabled", return_value=""), \
                patch.object(workflows.s, "PRESTIGE_TARGET_LEVEL", 162, create=True), \
                patch.object(workflows.s, "PRESTIGE_MAX_LEVEL", 185, create=True):
            self.assertFalse(check(149))                       # below the pets level
            self.assertTrue(check(150))                        # due, 900 Exp charges or not
            self.assertFalse(check(150, mode="progression"))   # other modes: 162, then the buffer
            self.assertFalse(check(170, pets=0))               # 0: the usual target + buffer
            self.assertTrue(check(185, pets=0))

    def test_happybot_mode_prestiges_at_its_own_level(self):
        """Owner 2026-12-11, FLOOR_PRIORITY happybot: HAPPYBOT_PRESTIGE_LEVEL, not the pets level."""
        from features import floors, workflows
        step = {"type": "prestige_check", "rule": "xp", "min_run_s": 600}
        snap = {"best_level": 135, "stall_s": 30.0, "run_s": 800.0}

        def check(level, mode="happybot", hb=135):
            workflows._last_click_template_missed = False
            with patch.object(run_tracker, "snapshot", return_value=dict(snap, best_level=level)), \
                    patch.object(workflows, "_exp_stock", return_value=2000), \
                    patch.object(floors.s, "FLOOR_PRIORITY", mode, create=True), \
                    patch.object(workflows.s, "HAPPYBOT_PRESTIGE_LEVEL", hb, create=True), \
                    patch.object(workflows.s, "PETS_PRESTIGE_LEVEL", 163, create=True):
                workflows._step_prestige_check(step, {})
            return not workflows._last_click_template_missed

        with patch.object(workflows, "_log_step"), patch.object(workflows, "_note_hit"), \
                patch.object(workflows, "_saved_target_enabled", return_value=""), \
                patch.object(workflows.s, "PRESTIGE_TARGET_LEVEL", 162, create=True), \
                patch.object(workflows.s, "PRESTIGE_MAX_LEVEL", 185, create=True):
            self.assertFalse(check(134))
            self.assertTrue(check(135))                        # 2000 Exp charges left or not
            self.assertFalse(check(135, mode="pets"))          # pets: 163
            self.assertFalse(check(150, hb=0))                 # 0: the usual target + buffer
            # outside the patch: the default mode is no pets mode
            from features.policy import strategy as policy
            self.assertFalse(policy.current().star_after_climb)
            self.assertFalse(policy.current().buy.buy_all_unlimited)

    def test_happybot_is_a_progression_run(self):
        from features import floors
        from features.policy import strategy as policy
        with patch.object(floors.s, "FLOOR_PRIORITY", "happybot", create=True):
            # "progression": climb first, the stars and hold after it.
            self.assertTrue(policy.current().star_after_climb)
            self.assertEqual((floors.climbs_first(), floors.park_follows()), (True, False))

    def test_prestige_level_watcher_hits_at_the_prestige_level(self):
        """Owner 2026-12-11: the passive check on frame-loop frames queues
        auto_prestige once the prestige level is reached (after min run;
        since plan S2 the strategy's one level, `prestige.at_level`). The separate `level` watcher reads the digits and feeds the run
        tracker; this check only compares the snapshot with the target. A hit
        also needs the prestige interlock (auto_prestige on): the watcher must
        never start a prestige by itself."""
        from features import detect_level, floors
        snap = {"best_level": 137, "run_s": 700.0}
        with patch.object(state, "current_level", 137), \
                patch.object(state, "current_level_ts", 100.0), \
                patch.object(run_tracker, "snapshot", side_effect=lambda: dict(snap)), \
                patch.object(floors.s, "HAPPYBOT_PRESTIGE_LEVEL", 137, create=True), \
                patch.object(floors.state, "workflows", {"auto_prestige": {"enabled": True}}, create=True):
            with patch.object(floors.s, "FLOOR_PRIORITY", "happybot", create=True):
                self.assertIn("137", detect_level.prestige_level_detect(
                    make_frame(np.zeros((1600, 900), np.uint8))))
                snap["run_s"] = 300.0
                self.assertIsNone(detect_level.prestige_level_detect(
                    make_frame(np.zeros((1600, 900), np.uint8))))
                snap.update(run_s=700.0, best_level=136)
                self.assertIsNone(detect_level.prestige_level_detect(
                    make_frame(np.zeros((1600, 900), np.uint8))))
            snap["best_level"] = 200
            with patch.object(floors.s, "FLOOR_PRIORITY", "progression", create=True):
                self.assertIsNone(detect_level.prestige_level_detect(
                    make_frame(np.zeros((1600, 900), np.uint8))))

    def test_prestige_level_watcher_silent_while_auto_prestige_is_off(self):
        """Phase 0 (inv. 5.7): off means no hit, even in happybot above the
        mode's prestige level after the minimum run."""
        from features import detect_level, floors
        with patch.object(state, "current_level", 200), \
                patch.object(state, "current_level_ts", 100.0), \
                patch.object(run_tracker, "snapshot", return_value={"best_level": 200, "run_s": 900.0}), \
                patch.object(floors.s, "HAPPYBOT_PRESTIGE_LEVEL", 137, create=True), \
                patch.object(floors.s, "FLOOR_PRIORITY", "happybot", create=True), \
                patch.object(floors.state, "workflows", {"auto_prestige": {"enabled": False}}, create=True):
            self.assertIsNone(detect_level.prestige_level_detect(
                make_frame(np.zeros((1600, 900), np.uint8))))

    def test_exp_slot_read_on_a_yellow_floor(self):
        """2026-12-11: the old Exp slot template scored 0.68 on a yellow floor (its left edge
        holds the background it was cut on); the icon-interior variant reads it."""
        from features import floor_slot
        img = cv2.imread(str(Path(__file__).parent / "data" / "bombs" / "autofire_slot_exp_yellow_floor.png"))
        self.assertEqual(floor_slot.slot_bomb(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)), "exp")

    def test_xp_predictor_not_due_while_levels_are_quick(self):
        run_tracker.mark_prestige()
        start = run_tracker._run["run_start_ts"]
        run_tracker._run.update(best_level=120, last_levelup_ts=start + 1190)
        run_tracker.note_xp(120, 7.0e11, 7.93e11, "exp", ts=start + 1140)
        run_tracker.note_xp(122, 1.0e12, 1.14e12, "exp", ts=start + 1200)
        due, why = run_tracker.predict_due(ratio=0.08, now=start + 1200)
        self.assertFalse(due, why)

    def test_prestige_due_when_stall_exceeds_ratio_of_run_time(self):
        run_tracker.mark_prestige()
        start = run_tracker._run["run_start_ts"]
        run_tracker._run.update(best_level=130, last_levelup_ts=start + 1500)
        state.current_level = 130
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
        state.current_level = 40
        state.current_level_ts = start + 3000
        self.assertFalse(run_tracker.prestige_due(now=start + 3000)[0])
        run_tracker._run.update(best_level=130)
        state.current_level_ts = start
        due, why = run_tracker.prestige_due(now=start + 3000)
        self.assertFalse(due)
        self.assertIn("no recent level reading", why)

    def test_mark_prestige_resets_best_level(self):
        self.feed([140, 141, 142])
        state.current_level, state.current_level_ts = 142, 2000.0
        run_tracker.mark_prestige()
        self.assertEqual(run_tracker._run["best_level"], 0)
        self.assertIsNone(state.current_level)
        self.assertEqual(state.current_level_ts, 0.0)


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

    def test_no_hold_once_the_page_has_closed(self):
        """2026-12-04 09:43: holds went on over the mine (one paused the drones)."""
        event = cv2.imread(str(DATA / "event/event_fight_16_ores.png"))
        mine = cv2.imread(str(DATA / "event/mine_with_event_button.png"))
        frames = [event, event, event, mine]          # the frame taken during the third hold shows the mine
        seen = []

        def screen():
            img = frames.pop(0) if frames else mine
            seen.append("event" if img is event else "mine")
            return img

        with mock.patch.object(event_collect, "_screen", side_effect=screen), \
                mock.patch.object(event_collect, "tap", side_effect=lambda x, y, **k: seen.append("tap") or True), \
                mock.patch.object(event_collect, "_catch_flakes", return_value=0):
            event_collect.collect(hold_ms=event_collect.CAPTURE_S * 1000, log=lambda m: None)
        self.assertEqual(seen.count("tap"), 3)
        self.assertNotIn("tap", seen[seen.index("mine"):])

    def test_next_frame_is_taken_during_the_hold(self):
        event = cv2.imread(str(DATA / "event/event_fight_16_ores.png"))
        spans, shots = [], []

        def hold(x, y, **k):
            start = time.time()
            time.sleep(k["hold_ms"] / 1000.0)
            spans.append((start, time.time()))
            return True

        with mock.patch.object(event_collect, "_screen", side_effect=lambda: shots.append(time.time()) or event), \
                mock.patch.object(event_collect, "tap", side_effect=hold):
            ok, _img, _ts = event_collect._hold_then_frame(250, 357, 300)
        self.assertTrue(ok)
        self.assertEqual(len(spans), 1)
        self.assertTrue(spans[0][0] < shots[-1] < spans[0][1], (spans, shots))

    def test_collect_logs_arrival_occupancy(self):
        event = cv2.imread(str(DATA / "event/event_fight_16_ores.png"))
        lines = []
        with mock.patch.object(event_collect, "_screen", return_value=event), \
                mock.patch.object(event_collect, "tap", return_value=True), \
                mock.patch.object(event_collect, "CAPTURE_S", 1.0), \
                mock.patch.object(event_collect, "_catch_flakes", return_value=0):
            event_collect.collect(hold_ms=1, max_passes=1, max_holds=1, log=lines.append)
        self.assertIn("16 slot(s) occupied on arrival", lines[-1])
        self.assertIn("16 hold(s) on 16 slot(s)", lines[-1])
        self.assertIn("0 cleared, 16 still occupied (16 after 1 holds)", lines[-1])

    def test_snowflakes_off_taps_no_flake(self):
        """Owner 2026-12-09: the event's 100% auto-collect was bought; the built-in
        step has snowflakes False and collect() then never looks for flakes."""
        from config import config_workflows as cw
        step = [st for st in cw.WORKFLOWS["event_collect"]["steps"] if st["type"] == "event_collect"][0]
        self.assertIs(step["snowflakes"], False)
        event = cv2.imread(str(DATA / "event/event_fight_16_ores.png"))
        with mock.patch.object(event_collect, "_screen", return_value=event), \
                mock.patch.object(event_collect, "tap", return_value=True), \
                mock.patch.object(event_collect, "CAPTURE_S", 1.0), \
                mock.patch.object(event_collect, "_tap_flakes", side_effect=AssertionError("flake tap")), \
                mock.patch.object(event_collect, "_catch_flakes", side_effect=AssertionError("flake look")):
            ok, _held = event_collect.collect(hold_ms=1, max_passes=1, max_holds=1, log=lambda m: None,
                                              snowflakes=False)
        self.assertTrue(ok)


class EventOverDialogTest(unittest.TestCase):
    """2027-01-01, the Christmas event at the month rollover: the Fight page
    shows "The Event Is Over!" and its panel covers the six slots at
    (250/650, 747/827/907). occupied_slots() read them as ore, the page check
    still passed and every visit clicked the panel 36 times and logged six dud
    rounds (210 warnings from 10:00 to 11:01)."""

    def tearDown(self):
        event_collect._set_layout(0)

    def test_dialog_is_recognised_and_other_event_frames_are_not(self):
        img = cv2.imread(str(DATA / "event/event_over.png"))
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        self.assertTrue(event_collect.event_over(gray))
        for name in ("event_fight_16_ores.png", "event_fight_v2_2_62.png",
                     "event_refinery_page.png", "mine_with_event_button.png"):
            other = cv2.imread(str(DATA / "event" / name))
            self.assertFalse(event_collect.event_over(cv2.cvtColor(other, cv2.COLOR_BGR2GRAY)), name)

    def test_the_six_dialog_slots_read_as_ore_without_the_guard(self):
        img = cv2.imread(str(DATA / "event/event_over.png"))
        self.assertTrue(event_collect.on_fight_page(img))
        self.assertEqual(sorted(event_collect.occupied_slots(img)),
                         [(250, 747), (250, 827), (250, 907), (650, 747), (650, 827), (650, 907)])

    def test_collect_returns_without_tapping_and_logs_once(self):
        img = cv2.imread(str(DATA / "event/event_over.png"))
        lines = []
        with mock.patch.object(event_collect, "_frame", return_value=(img, time.time())), \
                mock.patch.object(event_collect, "tap", side_effect=AssertionError("tap on the dialog")), \
                mock.patch.object(event_collect, "_event_over_ts", 0.0):
            ok, held = event_collect.collect(mode="click", snowflakes=False, log=lines.append)
        self.assertEqual((ok, held), (True, 0))
        self.assertEqual(sum("the event is over" in m for m in lines), 1)
        self.assertFalse([m for m in lines if m.startswith("[EVENT] round")])

    def test_the_over_line_is_rate_limited(self):
        img = cv2.imread(str(DATA / "event/event_over.png"))
        lines = []
        with mock.patch.object(event_collect, "_frame", return_value=(img, time.time())), \
                mock.patch.object(event_collect, "tap", side_effect=AssertionError("tap on the dialog")), \
                mock.patch.object(event_collect, "_event_over_ts", 0.0):
            event_collect.collect(mode="click", snowflakes=False, log=lines.append)
            event_collect.collect(mode="click", snowflakes=False, log=lines.append)
        self.assertEqual(sum("the event is over" in m for m in lines), 1)

    def test_a_reward_toast_over_the_title_still_counts(self):
        """15:29 and 15:40 on 2027-01-01: the title alone missed twice and each
        visit clicked the dialog 36 times. The toast sits over the title; the
        message lines below it are clear."""
        img = cv2.imread(str(DATA / "event/event_over_toast.png"))
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        self.assertFalse(event_collect.find_template(gray, event_collect.EVENT_OVER_TPL,
                                                     roi=event_collect.EVENT_OVER_ROI, threshold=0.85)["found"])
        self.assertTrue(event_collect.event_over(gray))

    def test_clicks_stop_when_the_dialog_shows_up_mid_visit(self):
        # the arrival frame passes as a Fight page with two ores; the dialog is
        # seen on the next frame (event_over True from the second call on)
        frames = [np.full((4, 4, 3), i, np.uint8) for i in range(3)]
        a, b = (250, 427), (650, 427)
        taps, lines, seen = [], [], []

        def over(_gray):
            seen.append(1)
            return len(seen) > 2      # False for collect() and round 1

        def screen():
            return frames.pop(0) if len(frames) > 1 else frames[0]

        with mock.patch.object(event_collect, "_screen", side_effect=screen), \
                mock.patch.object(event_collect, "on_fight_page", return_value=True), \
                mock.patch.object(event_collect, "occupied_slots", return_value=[a, b]), \
                mock.patch.object(event_collect, "event_over", side_effect=over), \
                mock.patch.object(event_collect, "tap", side_effect=lambda x, y, **k: taps.append((x, y)) or True), \
                mock.patch.object(event_collect, "CLICK_SETTLE_S", 0.0), \
                mock.patch.object(event_collect, "_save_rate_limited", return_value=""), \
                mock.patch.object(event_collect, "_event_over_ts", 0.0):
            event_collect.collect(mode="click", snowflakes=False, field_cap=0, log=lines.append)
        self.assertEqual(taps, [a, b])          # the first round only


class EventMissedVisitTest(unittest.TestCase):
    """2026-12-25: a visit that never reached the Fight page used to cost a
    whole interval. A close that did not settle left a menu over the mine, and
    the next visit 202 s later found 19 of 20 slots occupied."""

    def setUp(self):
        self._saved = workflows._event_missed_visits
        workflows._event_missed_visits = 0

    def tearDown(self):
        workflows._event_missed_visits = self._saved

    def _run(self, ok, step=None):
        queued = []
        with mock.patch.object(workflows, "queue_run",
                               side_effect=lambda slug, **kw: queued.append((slug, kw)) or True), \
                mock.patch("features.event_collect.collect", return_value=(ok, 0)):
            handled = workflows._step_event_collect(
                dict(step or {"optional": True}),
                {"triggers": [{"every_s": 100}], "name": "Event: Collect Ores"})
        return handled, queued

    def test_a_missed_visit_queues_one_more_run(self):
        handled, queued = self._run(ok=False)
        self.assertTrue(handled)                       # optional: the run still completes
        self.assertEqual(len(queued), 1, queued)
        self.assertEqual(queued[0][0], "event_collect")
        self.assertEqual(queued[0][1].get("expires_s"), 60.0)

    def test_a_second_miss_in_a_row_does_not_queue_again(self):
        self._run(ok=False)
        _handled, queued = self._run(ok=False)
        self.assertEqual(queued, [])

    def test_a_reached_visit_resets_the_budget(self):
        self._run(ok=False)
        self.assertEqual(workflows._event_missed_visits, 1)
        self._run(ok=True)
        self.assertEqual(workflows._event_missed_visits, 0)
        _handled, queued = self._run(ok=False)
        self.assertEqual(len(queued), 1)

    def test_retry_on_miss_false_never_queues(self):
        _handled, queued = self._run(ok=False, step={"optional": True, "retry_on_miss": False})
        self.assertEqual(queued, [])

    def test_a_reached_visit_queues_nothing(self):
        _handled, queued = self._run(ok=True)
        self.assertEqual(queued, [])

    def test_the_step_passes_the_workflow_interval_as_the_expected_gap(self):
        seen = {}

        def fake(**kw):
            seen.update(kw)
            return True, 0

        with mock.patch("features.event_collect.collect", side_effect=fake):
            workflows._step_event_collect({"optional": True},
                                          {"triggers": [{"every_s": 100}]})
        self.assertEqual(seen.get("expected_gap_s"), 100.0)

    def test_a_workflow_without_a_timer_passes_no_expected_gap(self):
        seen = {}

        def fake(**kw):
            seen.update(kw)
            return True, 0

        with mock.patch("features.event_collect.collect", side_effect=fake):
            workflows._step_event_collect({"optional": True}, {"triggers": []})
        self.assertEqual(seen.get("expected_gap_s"), 0.0)


class EventTimingTest(unittest.TestCase):
    """2026-12-25: visits every 100 s with an error on a full field (150 s from
    2026-12-14 let the field reach the cap of 20 and lose ores: the measured
    spawn rate of 0.088 /s put 13.1 of 20 on the field per visit),
    and the visit's timing reduced for gRPC (fresh-frame arrival poll,
    measured capture time, no adb overhead in the path estimate)."""

    def setUp(self):
        self.event = cv2.imread(str(DATA / "event/event_fight_16_ores.png"))
        self.mine = cv2.imread(str(DATA / "event/mine_with_event_button.png"))
        self.other = cv2.imread(str(DATA / "event/event_refinery_page.png"))
        event_collect._capture_s = None

    def tearDown(self):
        event_collect._capture_s = None
        event_collect._set_layout(0)

    def test_workflow_visits_every_100_s_and_polls_for_the_page(self):
        from config import config_workflows as cw
        wf = cw.WORKFLOWS["event_collect"]
        self.assertEqual(wf["triggers"], [{"every_s": 100}])
        templates = [st.get("template") for st in wf["steps"]]
        self.assertNotIn("event/event_fight_tab_tpl", templates)
        self.assertNotIn("event/event_away_popup_tpl", templates)
        step = [st for st in wf["steps"] if st["type"] == "event_collect"][0]
        self.assertGreater(step["arrive_s"], 0)
        self.assertEqual(step["field_cap"], 20)
        self.assertEqual(step["mode"], "click")
        from config import validation
        validation.validate_workflows({"event_collect": wf})      # raises on an unknown or bad key

    def test_full_field_on_arrival_logs_an_error(self):
        logged = []
        with mock.patch.object(event_collect, "_screen", return_value=self.event), \
                mock.patch.object(event_collect, "tap", return_value=True), \
                mock.patch.object(event_collect, "CAPTURE_S", 1.0), \
                mock.patch.object(event_collect, "_save_rate_limited", return_value=""), \
                mock.patch.object(event_collect, "bot_log", side_effect=lambda m, *a: logged.append(m)), \
                mock.patch.object(event_collect, "_catch_flakes", return_value=0):
            event_collect.collect(hold_ms=1, max_passes=1, max_holds=1, log=lambda m: None, field_cap=16)
            self.assertEqual([m for m in logged if "ERROR" in m and "16 occupied, cap 16" in m], [logged[0]])
            logged.clear()
            event_collect.collect(hold_ms=1, max_passes=1, max_holds=1, log=lambda m: None, field_cap=20)
            event_collect.collect(hold_ms=1, max_passes=1, max_holds=1, log=lambda m: None, field_cap=0)
        self.assertFalse([m for m in logged if "ERROR" in m])

    def _collect(self, logged, cap, expected_gap_s=0.0, last_visit_ago=None):
        if last_visit_ago is None:
            event_collect._last_visit_end = None
        else:
            event_collect._last_visit_end = time.time() - last_visit_ago
        with mock.patch.object(event_collect, "_screen", return_value=self.event), \
                mock.patch.object(event_collect, "tap", return_value=True), \
                mock.patch.object(event_collect, "CAPTURE_S", 1.0), \
                mock.patch.object(event_collect, "_save_rate_limited", return_value=""), \
                mock.patch.object(event_collect, "bot_log", side_effect=lambda m, *a: logged.append(m)), \
                mock.patch.object(event_collect, "_catch_flakes", return_value=0):
            event_collect.collect(hold_ms=1, max_passes=1, max_holds=1, log=lambda m: None,
                                  field_cap=cap, expected_gap_s=expected_gap_s)

    def test_a_near_full_field_is_reported_when_the_visit_arrived_late(self):
        # The fixture shows 16 ores. cap 17 makes that near full (ceil(0.9*17)
        # = 16) without reaching the cap, which is the 19-of-20 case that the
        # bare ">= cap" check let through silently on 2026-12-25.
        logged = []
        self._collect(logged, cap=17, expected_gap_s=100.0, last_visit_ago=400.0)
        errors = [m for m in logged if "ERROR" in m]
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("effectively full", errors[0])
        self.assertIn("16 occupied, cap 17", errors[0])
        self.assertIn("4.0x the 100s interval", errors[0])

    def test_a_near_full_field_on_a_punctual_visit_is_left_alone(self):
        # Same field, arriving on time: a burst, not evidence that the field
        # reached the cap, so it must not cry wolf.
        logged = []
        self._collect(logged, cap=17, expected_gap_s=100.0, last_visit_ago=100.0)
        self.assertFalse([m for m in logged if "ERROR" in m])

    def test_a_late_visit_to_a_half_empty_field_is_left_alone(self):
        logged = []
        self._collect(logged, cap=40, expected_gap_s=100.0, last_visit_ago=400.0)
        self.assertFalse([m for m in logged if "ERROR" in m])

    def test_without_an_expected_interval_only_the_cap_still_reports(self):
        # expected_gap_s 0 = unknown: the near-full rule cannot judge lateness,
        # so behaviour falls back to exactly what it was before.
        logged = []
        self._collect(logged, cap=17, expected_gap_s=0.0, last_visit_ago=400.0)
        self.assertFalse([m for m in logged if "ERROR" in m])
        logged.clear()
        self._collect(logged, cap=16, expected_gap_s=0.0, last_visit_ago=400.0)
        self.assertEqual([m for m in logged if "ERROR" in m and "was full on arrival" in m],
                         [m for m in logged if "ERROR" in m])

    def test_a_full_field_reports_the_cap_error_not_the_late_one(self):
        logged = []
        self._collect(logged, cap=16, expected_gap_s=100.0, last_visit_ago=400.0)
        errors = [m for m in logged if "ERROR" in m]
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("was full on arrival", errors[0])
        self.assertNotIn("effectively full", errors[0])

    def test_arrive_returns_on_the_first_fight_frame(self):
        frames = [self.mine, self.mine, self.event, self.mine]
        taps = []
        with mock.patch.object(event_collect, "_screen", side_effect=lambda: frames.pop(0)), \
                mock.patch.object(event_collect, "tap", side_effect=lambda x, y, **k: taps.append((x, y)) or True), \
                mock.patch.object(event_collect, "ARRIVE_POLL_S", 0.0):
            img, _ts = event_collect.arrive(5.0, log=lambda m: None)
        self.assertIs(img, self.event)
        self.assertEqual(taps, [])
        self.assertEqual(len(frames), 1)

    def test_arrive_taps_the_fight_tab_on_another_event_page(self):
        frames = [self.other, self.event]
        taps = []
        with mock.patch.object(event_collect, "_screen", side_effect=lambda: frames.pop(0)), \
                mock.patch.object(event_collect, "tap", side_effect=lambda x, y, **k: taps.append((x, y)) or True), \
                mock.patch.object(event_collect, "ARRIVE_POLL_S", 0.0):
            img, _ts = event_collect.arrive(5.0, log=lambda m: None)
        self.assertIs(img, self.event)
        self.assertEqual(len(taps), 1)
        x, y = taps[0]
        x1, y1, x2, y2 = event_collect.FIGHT_TAB_ROI
        self.assertTrue(x1 <= x <= x2 and y1 <= y <= y2, taps)

    def test_arrive_never_accepts_a_frame_with_the_away_summary(self):
        frames = [self.event, self.event]
        shown = [True, False]                      # the summary over the first frame only
        real = event_collect.find_template
        def find(gray, tpl, **k):
            if tpl == event_collect.AWAY_POPUP_TPL:
                return {"found": shown.pop(0), "cx": 475, "cy": 525}
            return real(gray, tpl, **k)
        taps = []
        with mock.patch.object(event_collect, "_screen", side_effect=lambda: frames.pop(0)), \
                mock.patch.object(event_collect, "find_template", side_effect=find), \
                mock.patch.object(event_collect, "tap", side_effect=lambda x, y, **k: taps.append((x, y)) or True), \
                mock.patch.object(event_collect, "ARRIVE_POLL_S", 0.0):
            img, _ts = event_collect.arrive(5.0, log=lambda m: None)
        self.assertIs(img, self.event)
        self.assertEqual(taps, [(475, 525)])        # closed, then the next clear frame accepted
        self.assertEqual(frames, [])

    def test_arrive_returns_no_frame_while_the_summary_stays_open(self):
        with mock.patch.object(event_collect, "_screen", return_value=self.event), \
                mock.patch.object(event_collect, "find_template",
                                  return_value={"found": True, "cx": 475, "cy": 525}), \
                mock.patch.object(event_collect, "tap", return_value=True), \
                mock.patch.object(event_collect, "ARRIVE_POLL_S", 0.0):
            img, _ts = event_collect.arrive(0.05, log=lambda m: None)
        self.assertIsNone(img)

    def test_arrive_gives_up_on_the_mine_and_never_taps_it(self):
        taps = []
        with mock.patch.object(event_collect, "_screen", return_value=self.mine), \
                mock.patch.object(event_collect, "tap", side_effect=lambda x, y, **k: taps.append((x, y)) or True), \
                mock.patch.object(event_collect, "ARRIVE_POLL_S", 0.0), \
                mock.patch.object(event_collect, "ARRIVE_MINE_S", 0.0):
            img, _ts = event_collect.arrive(30.0, log=lambda m: None)
        self.assertIs(img, self.mine)
        self.assertEqual(taps, [])

    def test_hold_frame_timed_by_the_measured_capture(self):
        self.assertEqual(event_collect._capture_estimate(), event_collect.CAPTURE_S)
        clock = mock.Mock(side_effect=[10.0, 10.05, 20.0, 20.5])
        with mock.patch.object(event_collect.time, "time", clock):
            with mock.patch.object(event_collect, "_screen", return_value=self.event):
                event_collect._frame()
            self.assertAlmostEqual(event_collect._capture_estimate(), 0.05)
            with mock.patch.object(event_collect, "_screen", return_value=None):
                event_collect._frame()             # a failed capture keeps the estimate
        self.assertAlmostEqual(event_collect._capture_estimate(), 0.05)

    def test_path_estimate_has_no_adb_overhead_over_grpc(self):
        seen = []
        pts = [(250, 427, 260), (250, 507, 260)]
        with mock.patch.object(event_collect, "_act_then_frame", side_effect=lambda act, d: seen.append(d)):
            with mock.patch.object(event_collect.tapper, "input_method", return_value="grpc"):
                event_collect._path_then_frame(pts)
            with mock.patch.object(event_collect.tapper, "input_method", return_value="adb"):
                event_collect._path_then_frame(pts)
        self.assertAlmostEqual(seen[0], 0.52)
        self.assertAlmostEqual(seen[1], 0.52 + 2 * event_collect.ADB_PATH_STOP_S + event_collect.ADB_PATH_START_S)


class EventClickModeTest(unittest.TestCase):
    """Owner 2026-12-14: one ordinary tap per ore, sequentially, then again
    on what remains; logs that show when the clicks do not register."""

    def run_visit(self, occupied_by_frame, **kw):
        """collect(mode="click") over a scripted frame sequence: each frame is
        a distinct array; occupied_by_frame[i] lists the slots frame i shows
        (the last one repeats). Returns (result, taps, log lines, bot_log lines)."""
        frames = [np.full((4, 4, 3), i, np.uint8) for i in range(len(occupied_by_frame))]
        seq = list(range(len(frames)))
        def screen():
            i = seq.pop(0) if len(seq) > 1 else seq[0]
            return frames[i]
        taps, lines, errors = [], [], []
        with mock.patch.object(event_collect, "_screen", side_effect=screen), \
                mock.patch.object(event_collect, "on_fight_page", return_value=True), \
                mock.patch.object(event_collect, "occupied_slots",
                                  side_effect=lambda img, t=0.3: list(occupied_by_frame[int(img[0, 0, 0])])), \
                mock.patch.object(event_collect, "tap", side_effect=lambda x, y, **k: taps.append((x, y, k)) or True), \
                mock.patch.object(event_collect, "CLICK_SETTLE_S", 0.0), \
                mock.patch.object(event_collect, "_save_rate_limited", return_value=""), \
                mock.patch.object(event_collect, "bot_log", side_effect=lambda m, *a: errors.append(m)):
            result = event_collect.collect(mode="click", snowflakes=False, field_cap=0,
                                           log=lines.append, **kw)
        return result, taps, lines, errors

    def test_one_default_tap_per_ore_then_the_rest(self):
        a, b, c = (250, 427), (650, 427), (250, 507)
        result, taps, lines, errors = self.run_visit([[a, b, c], [b], []], max_holds=6)
        # round 1 taps all three in order (no frame check: 3 < CLICK_CHECK_EVERY),
        # round 2 only the survivor
        self.assertEqual([(x, y) for x, y, _k in taps], [a, b, c, b])
        for _x, _y, k in taps:
            self.assertNotIn("hold_ms", k)          # the default press (TAP_HOLD_MS) and gap
        self.assertEqual(result, (True, 4))
        rounds = [m for m in lines if m.startswith("[EVENT] round")]
        self.assertIn("3 click(s) -> 2 cleared, still there [(650, 427)]", rounds[0])
        self.assertIn("1 click(s) -> 1 cleared", rounds[1])
        self.assertIn("3 cleared (75% of clicks)", lines[-1])
        self.assertEqual(errors, [])

    def test_clicks_that_clear_nothing_are_a_warning(self):
        a, b = (250, 427), (650, 427)
        result, taps, lines, errors = self.run_visit([[a, b]], max_holds=2)
        self.assertEqual(len(taps), 4)              # two rounds, then both slots are capped
        self.assertEqual(len([m for m in errors if "WARNING" in m and "cleared no ore" in m]), 2)
        self.assertIn("0 cleared (0% of clicks), 2 still occupied (2 after 2 clicks), 2 round(s) clearing nothing",
                      lines[-1])

    def test_hud_row_slots_last_each_after_its_own_frame(self):
        risky = (250, 1077)
        safe = [(250, 427), (650, 427), (250, 507), (650, 507), (250, 587)]
        # frames: arrival, the check before the 5th blind click, the risky slot's own, the judging one
        result, taps, lines, _e = self.run_visit([[risky] + safe] * 3 + [[]], max_holds=1)
        self.assertEqual([(x, y) for x, y, _k in taps], safe + [risky])

    def test_a_closed_page_stops_the_clicks(self):
        a, b = (250, 427), (650, 427)
        frames = []
        pages = [True, False]
        with mock.patch.object(event_collect, "CLICK_CHECK_EVERY", 1):
            with mock.patch.object(event_collect, "_screen", return_value=np.zeros((4, 4, 3), np.uint8)), \
                    mock.patch.object(event_collect, "on_fight_page", side_effect=lambda img: pages.pop(0) if pages else False), \
                    mock.patch.object(event_collect, "occupied_slots", return_value=[a, b]), \
                    mock.patch.object(event_collect, "tap", side_effect=lambda x, y, **k: frames.append((x, y)) or True):
                lines = []
                event_collect.collect(mode="click", snowflakes=False, field_cap=0, log=lines.append)
        self.assertEqual(frames, [a])               # the frame before b showed another page
        self.assertTrue(any("left the Fight page" in m for m in lines))


class EventLayoutV2262Test(unittest.TestCase):
    """v2.2.62 (2026-12-06) moved the Seasonal bar above the field and the field
    70 px down; the bot held 70 px above every ore and two empty top-row slots
    6 times per visit (owner 2026-12-09: "periods of inactivity")."""

    def slots(self, name):
        img = cv2.imread(str(DATA / "event" / name))
        self.assertTrue(event_collect.on_fight_page(img), name)
        return event_collect.layout_dy, sorted(event_collect.occupied_slots(img, 0.3))

    def tearDown(self):
        event_collect._set_layout(0)

    def test_new_layout_slots_are_the_visible_ores(self):
        # gingerbread and sleigh bell beside the player, one bauble bottom left
        self.assertEqual(self.slots("event_fight_v2_2_62_three_ores.png"),
                         (70, [(250, 667), (250, 1227), (650, 667)]))
        # gold ore, holly, two cookies, gingerbread, two baubles
        self.assertEqual(self.slots("event_fight_v2_2_62_seven_ores.png"),
                         (70, [(250, 747), (250, 907), (250, 1227), (650, 507), (650, 587), (650, 1147), (650, 1227)]))
        self.assertEqual(sorted(event_collect.RISKY_SLOTS),
                         [(250, 1067), (250, 1147), (250, 1227), (650, 1067), (650, 1147), (650, 1227)])

    def test_old_frames_keep_the_old_layout(self):
        self.slots("event_fight_v2_2_62_three_ores.png")
        dy, found = self.slots("event_fight_16_ores.png")
        self.assertEqual((dy, len(found)), (0, 16))
        self.assertIn((650, 357), found)
        self.assertEqual(event_collect.RISKY_SLOTS, frozenset({(250, 1077), (650, 1077), (250, 1157), (650, 1157)}))


class EventCorruptedStageTest(unittest.TestCase):
    """2026-12-05 05:56: the event's "corrupted" stage tinted the field pink
    (every pixel saturation ~107) and reset the click damage. The snow rule
    read all 22 slots as occupied; each visit spent 66 holds and 41 s, mostly
    on empty ground, and logged "22 still occupied"."""

    def test_corrupted_frame_occupied_slots(self):
        img = cv2.imread(str(DATA / "event/event_fight_corrupted.png"))
        self.assertEqual(set(event_collect.occupied_slots(img)),
                         {(250, 357), (250, 677), (650, 677), (250, 837), (250, 1077)})

    def test_thorn_cluster_scenery_is_not_an_ore(self):
        # 2026-12-05 12:25: a teal-crystal thorn cluster in slot (650, 837)
        # was held 5 times; nothing else on the field.
        img = cv2.imread(str(DATA / "event/event_fight_scenery_only.png"))
        self.assertEqual(event_collect.occupied_slots(img), [])
        # Real ores (milk, gingerbread, cookies) stay; the cluster at (250, 757) does not.
        img = cv2.imread(str(DATA / "event/event_fight_scenery_and_ores.png"))
        self.assertEqual(set(event_collect.occupied_slots(img)),
                         {(650, 597), (250, 677), (650, 1077), (250, 1157)})

    def test_corrupted_frame_is_the_fight_page(self):
        img = cv2.imread(str(DATA / "event/event_fight_corrupted.png"))
        self.assertTrue(event_collect.on_fight_page(img))
        self.assertTrue(event_collect.plain_bauble(img, (250, 1077)))
        self.assertFalse(event_collect.plain_bauble(img, (250, 677)))

    def test_other_event_pages_are_not_the_fight_page(self):
        """The Fight tab template also matched the Refinery and Training pages
        (2026-12-05 05:36 and 05:56 visits held slots there)."""
        for name in ("event_refinery_page.png", "event_training_page.png"):
            img = cv2.imread(str(DATA / "event" / name))
            self.assertFalse(event_collect.on_fight_page(img), name)

    def test_hold_durations_grow_to_the_cap(self):
        self.assertEqual([event_collect.hold_duration(n, 500, 2000) for n in range(6)],
                         [500, 1000, 1500, 2000, 2000, 2000])
        self.assertEqual(event_collect.hold_duration(3, 500, 100), 500)   # cap below hold_ms

    def _visit(self, frames, **kw):
        """Run collect() on a scripted frame sequence (the last frame repeats);
        returns the (x, y, hold_ms) of every hold and the log lines."""
        frames = list(frames)
        holds, lines = [], []

        def screen():
            return frames.pop(0) if len(frames) > 1 else frames[0]

        with mock.patch.object(event_collect, "_screen", side_effect=screen), \
                mock.patch.object(event_collect, "tap",
                                  side_effect=lambda x, y, **k: holds.append((x, y, k.get("hold_ms"))) or True), \
                mock.patch.object(event_collect, "CAPTURE_S", 10.0), \
                mock.patch.object(event_collect, "_catch_flakes", return_value=0):
            event_collect.collect(log=lines.append, **kw)
        return holds, lines

    def test_a_slot_is_held_again_until_it_empties(self):
        full = cv2.imread(str(DATA / "event/event_fight_corrupted.png"))
        empty = full.copy()
        # Paint the (250, 357) ore over with ground from an empty slot.
        empty[357 - 30:357 + 30, 250 - 28:250 + 28] = full[437 - 30:437 + 30, 250 - 28:250 + 28]
        holds, lines = self._visit([full, full, full, empty], mode="hold", hold_ms=100,
                                   max_hold_ms=250, max_holds=6, max_passes=1)
        first = [h for h in holds if (h[0], h[1]) == (250, 357)]
        self.assertEqual([ms for _x, _y, ms in first], [100, 200, 250])
        self.assertEqual(holds[:3], first)                     # held at once, not on the next pass
        self.assertIn("1 cleared", lines[-1])

    def test_a_slot_that_never_empties_stops_at_max_holds(self):
        full = cv2.imread(str(DATA / "event/event_fight_corrupted.png"))
        holds, lines = self._visit([full], mode="hold", hold_ms=1, max_hold_ms=1, max_holds=4, max_passes=3)
        per_slot = {}
        for x, y, _ms in holds:
            per_slot[(x, y)] = per_slot.get((x, y), 0) + 1
        self.assertEqual(per_slot, {xy: 4 for xy in event_collect.occupied_slots(full)})
        self.assertIn("5 still occupied (5 after 4 holds)", lines[-1])
        self.assertTrue(any(line.startswith("[EVENT] pass 1:") for line in lines))

    def test_risky_slots_keep_the_base_hold(self):
        full = cv2.imread(str(DATA / "event/event_fight_corrupted.png"))
        img = full.copy()
        # Put the (250, 677) ore onto the HUD-row slot (250, 1157).
        img[1157 - 30:1157 + 30, 250 - 28:250 + 28] = full[677 - 30:677 + 30, 250 - 28:250 + 28]
        self.assertIn((250, 1157), event_collect.occupied_slots(img))
        holds, _lines = self._visit([img], mode="path", hold_ms=100, max_hold_ms=2000, max_holds=4, max_passes=1)
        risky = [ms for x, y, ms in holds if (x, y) == (250, 1157)]
        self.assertEqual(risky, [100, 100, 100, 100])
        self.assertIn(400, [ms for x, y, ms in holds if (x, y) == (250, 677)])

    def test_urgent_trigger_ends_the_visit(self):
        full = cv2.imread(str(DATA / "event/event_fight_corrupted.png"))
        holds = []

        def tap(x, y, **k):
            holds.append((x, y))
            state.workflows_waiting_urgent = frozenset({"lootbug"})   # queued during the first hold
            return True

        lines = []
        old = state.workflows_waiting_urgent
        self.addCleanup(setattr, state, "workflows_waiting_urgent", old)
        state.workflows_waiting_urgent = frozenset()
        with mock.patch.object(event_collect, "_screen", return_value=full), \
                mock.patch.object(event_collect, "tap", side_effect=tap), \
                mock.patch.object(event_collect, "CAPTURE_S", 10.0), \
                mock.patch.object(event_collect, "_catch_flakes", return_value=0):
            event_collect.collect(mode="hold", hold_ms=1, max_hold_ms=1, max_holds=6, max_passes=8,
                                  log=lines.append)
        self.assertEqual(len(holds), 1)
        self.assertTrue(any("urgent workflow(s) waiting ['lootbug']" in line for line in lines))

    def test_time_budget_ends_the_visit(self):
        full = cv2.imread(str(DATA / "event/event_fight_corrupted.png"))
        clock = [1000.0]

        def fake_time():
            clock[0] += 5.0
            return clock[0]

        with mock.patch.object(event_collect.time, "time", side_effect=fake_time):
            holds, _lines = self._visit([full], mode="hold", hold_ms=1, max_hold_ms=1,
                                        max_holds=50, max_passes=50, max_seconds=60)
        self.assertLess(len(holds), 12)


class EventPathModeTest(unittest.TestCase):
    """Path mode (owner/automator 2026-12-04): short one-column segments,
    HUD-row slots never in a path, a Fight-page frame before every action,
    the finger always lifted."""

    def test_segments_skip_risky_slots_and_stay_short(self):
        stops = [(x, y, 260) for x, y in event_collect.slots()]
        segs = event_collect.segments(stops)
        flat = [(x, y) for seg in segs for x, y, _ms in seg]
        self.assertFalse(set(flat) & event_collect.RISKY_SLOTS)
        self.assertEqual(len(flat), 22 - len(event_collect.RISKY_SLOTS))
        for seg in segs:
            self.assertLessEqual(len(seg), event_collect.SEGMENT_MAX_SLOTS)
            self.assertLessEqual(sum(ms for _x, _y, ms in seg), event_collect.SEGMENT_MAX_MS)
            self.assertEqual(len({x for x, _y, _ms in seg}), 1)            # one column
            ys = [y for _x, y, _ms in seg]
            self.assertEqual(ys, sorted(ys))                              # top to bottom

    def test_long_stop_gets_its_own_segment(self):
        segs = event_collect.segments([(250, 357, 260), (250, 437, 1500), (250, 517, 260)])
        self.assertEqual([len(s) for s in segs], [1, 1, 1])

    def test_plain_bauble_by_colour(self):
        img = cv2.imread(str(DATA / "event/event_fight_golden_ores.png"))
        for blue in [(250, 597), (250, 677), (650, 1157)]:
            self.assertTrue(event_collect.plain_bauble(img, blue), blue)
        for gold in [(650, 357), (250, 517), (250, 917)]:                # golden ores
            self.assertFalse(event_collect.plain_bauble(img, gold), gold)

    def test_hybrid_paths_only_plain_baubles(self):
        img = cv2.imread(str(DATA / "event/event_fight_golden_ores.png"))
        seen = []
        with mock.patch.object(event_collect, "_screen", return_value=img), \
                mock.patch.object(event_collect, "tap_path", side_effect=lambda pts: seen.append(("path", pts)) or True), \
                mock.patch.object(event_collect, "tap", side_effect=lambda x, y, **k: seen.append(("hold", (x, y))) or True), \
                mock.patch.object(event_collect, "CAPTURE_S", 0.0), \
                mock.patch.object(event_collect, "_catch_flakes", return_value=0):
            event_collect.collect(mode="path", dwell_ms=50, hold_ms=1, max_passes=1, log=lambda m: None)
        in_paths = {(x, y) for k, pts in seen if k == "path" for x, y, _ms in pts}
        held = {xy for k, xy in seen if k == "hold"}
        self.assertTrue(in_paths)
        self.assertTrue(all(event_collect.plain_bauble(img, xy) for xy in in_paths))
        for gold in [(650, 357), (250, 517), (250, 917)]:
            self.assertIn(gold, held)
            self.assertNotIn(gold, in_paths)
        self.assertFalse(in_paths & event_collect.RISKY_SLOTS)

    def test_path_sends_up_when_the_script_fails(self):
        from core import tapper
        calls = []

        def adb(*args):
            calls.append(args)
            if len(calls) == 1:
                raise RuntimeError("adb died mid-gesture")

        with mock.patch.object(tapper, "adb", side_effect=adb):
            self.assertFalse(tapper.path([(250, 357, 260), (250, 437, 260)], jitter=0))
        script = calls[0][1]
        self.assertTrue(script.startswith("input motionevent DOWN 250 357"))
        self.assertTrue(script.endswith("input motionevent UP 250 437"))
        self.assertEqual(calls[1], ("shell", "input", "motionevent", "UP", "250", "437"))

    def run_path(self, frames, paused_after=None):
        event = cv2.imread(str(DATA / "event/event_fight_16_ores.png"))
        mine = cv2.imread(str(DATA / "event/mine_with_event_button.png"))
        seen = []

        def screen():
            img = frames.pop(0) if frames else event
            seen.append(("frame", "event" if event_collect.on_fight_page(img) else "mine"))
            return img

        def path(points):
            seen.append(("path", [(x, y) for x, y, _ms in points]))
            if paused_after and sum(1 for k, _ in seen if k == "path") >= paused_after:
                state.automation_paused = True
            return True

        try:
            with mock.patch.object(event_collect, "_screen", side_effect=screen), \
                    mock.patch.object(event_collect, "tap_path", side_effect=path), \
                    mock.patch.object(event_collect, "tap", side_effect=lambda x, y, **k: seen.append(("hold", (x, y))) or True), \
                    mock.patch.object(event_collect, "CAPTURE_S", 0.0), \
                    mock.patch.object(event_collect, "_catch_flakes", return_value=0):
                # CAPTURE_S 0: each mocked action is logged before its frame.
                event_collect.collect(mode="path", dwell_ms=50, hold_ms=1, max_passes=1, log=lambda m: None)
        finally:
            state.automation_paused = False
        return seen, event, mine

    def test_path_mode_holds_risky_slots_singly_after_a_fresh_frame(self):
        seen, _e, _m = self.run_path([])
        paths = [pts for k, pts in seen if k == "path"]
        self.assertTrue(paths)
        for pts in paths:
            self.assertFalse(set(pts) & event_collect.RISKY_SLOTS)
        risky = 0
        for i, (k, v) in enumerate(seen):
            if k == "hold" and v in event_collect.RISKY_SLOTS:
                risky += 1
                # the previous action's frame, then a fresh frame of its own
                self.assertEqual(seen[i - 2:i], [("frame", "event"), ("frame", "event")])
        self.assertTrue(risky)

    def test_no_gesture_after_a_non_fight_frame(self):
        event = cv2.imread(str(DATA / "event/event_fight_16_ores.png"))
        mine = cv2.imread(str(DATA / "event/mine_with_event_button.png"))
        seen, _e, _m = self.run_path([event, event, mine])
        acts = [k for k, _ in seen]
        self.assertEqual(acts.count("path"), 2)
        after_mine = [k for k, _v in seen[seen.index(("frame", "mine")):]]
        self.assertNotIn("path", after_mine)
        self.assertNotIn("hold", acts)

    def test_pause_stops_between_segments(self):
        seen, _e, _m = self.run_path([], paused_after=1)
        self.assertEqual(sum(1 for k, _ in seen if k == "path"), 1)
        self.assertNotIn("hold", [k for k, _ in seen])


class ExcessClearSettingTest(unittest.TestCase):
    def test_rotation_excess_clearing_follows_the_setting(self):
        cond = {"kind": "bomb_count_gt", "bomb": "mega"}
        frame = cv2.imread(str(DATA / "metrics/bomb_panel_maxed_yellow_1327.png"))
        with mock.patch.object(workflows, "get_screen", return_value=(frame, 900, 1600)), \
                mock.patch.object(workflows, "_log_step"):
            with mock.patch.object(workflows.s, "BOMB_EXCESS_CLEAR", False, create=True):
                self.assertEqual(workflows._eval_condition(cond, {}, True, "false"), (False, False))
            with mock.patch.object(workflows.s, "BOMB_EXCESS_CLEAR", True, create=True), \
                    mock.patch.object(workflows.s, "stocks.excess", 1050, create=True):
                ok, _ = workflows._eval_condition({"kind": "bomb_count_gt", "bomb": "basic"}, {}, True, "false")
                self.assertTrue(ok)                                     # 1327 > 1050
                ok, _ = workflows._eval_condition({"kind": "bomb_count_gt", "bomb": "basic", "value": 2000},
                                                  {}, True, "false")
                self.assertFalse(ok)
            # value "excess" (Chain, owner 2026-12-06): stocks.excess even with the clearing switch off
            with mock.patch.object(workflows.s, "BOMB_EXCESS_CLEAR", False, create=True):
                for excess, want in ((1050, True), (1500, False)):
                    with mock.patch.object(workflows.s, "stocks.excess", excess, create=True):
                        ok, _ = workflows._eval_condition({"kind": "bomb_count_gt", "bomb": "basic",
                                                           "value": "excess"}, {}, True, "false")
                        self.assertEqual(ok, want, excess)                # 1327 vs the excess count


class DroneRightToggleTest(unittest.TestCase):
    def test_paused_and_running_looks(self):
        from features import drone_pause
        paused = cv2.imread(str(DATA / "metrics/bomb_panel_maxed_yellow_1327.png"))
        running = cv2.imread(str(DATA / "floors/drones_running_bomb_panel.png"))
        self.assertEqual(drone_pause.right_state(paused), "paused")
        self.assertEqual(drone_pause.right_state(running), "running")
        self.assertIsNone(drone_pause.right_state(np.zeros((1600, 900, 3), np.uint8)))
        taps = []
        ok = drone_pause.resume_right(lambda: running, lambda x, y: taps.append((x, y)), lambda s: None,
                                      paused, log=lambda m: None)
        self.assertTrue(ok)
        self.assertEqual(taps, [drone_pause.RIGHT_BUTTON])
        self.assertFalse(drone_pause.resume_right(lambda: running, taps.append, lambda s: None, running,
                                                  log=lambda m: None))

    def test_cherry_stack_toggle_is_kept_green(self):
        """Owner 2026-12-04: 'Auto bomber consumes cherry stacks' (beside Stop) always off (green)."""
        from features import drone_pause
        red = cv2.imread(str(DATA / "metrics/bomb_panel_maxed_yellow_1327.png"))      # consuming
        green = cv2.imread(str(DATA / "floors/bomb_panel_cherry_paused.png"))
        other = cv2.imread(str(DATA / "targets/workshop_world2_megabomb_1_7.png"))   # not a panel frame
        self.assertEqual(drone_pause.toggle_state("cherry", green), "paused")
        self.assertEqual(drone_pause.toggle_state("cherry", red), "consuming")
        self.assertIsNone(drone_pause.toggle_state("cherry", other))
        taps = []
        self.assertTrue(drone_pause.fix_toggle("cherry", lambda: green, lambda x, y: taps.append((x, y)),
                                               lambda s: None, red, log=lambda m: None))
        self.assertEqual(taps, [(187, 1077)])

    def test_chain_pause_follows_the_wanted_look(self):
        """The (525,1332) toggle is the Chain bomb pause: paused low, running deep."""
        from features import drone_pause
        paused = cv2.imread(str(DATA / "metrics/bomb_panel_maxed_yellow_1327.png"))
        self.assertEqual(drone_pause.toggle_state("chain", paused), "paused")
        x1, y1, x2, y2 = drone_pause.TOGGLES["chain"]["roi"]
        running = paused.copy()
        running[y1:y2, x1:x2] = drone_pause._toggle_tpls["chain"]["running"].astype(np.uint8)
        taps = []
        tap = lambda x, y: taps.append((x, y))
        self.assertFalse(drone_pause.fix_toggle("chain", lambda: paused, tap, lambda s: None, paused,
                                                log=lambda m: None))                 # default: paused
        self.assertTrue(drone_pause.fix_toggle("chain", lambda: running, tap, lambda s: None, paused,
                                               log=lambda m: None, want="running"))
        self.assertTrue(drone_pause.fix_toggle("chain", lambda: paused, tap, lambda s: None, running,
                                               log=lambda m: None))
        self.assertEqual(taps, [(525, 1332), (525, 1332)])


class BombFireModeTest(unittest.TestCase):
    MODE_ROI = [590, 1290, 740, 1370]

    def _visible(self, frame, name):
        with mock.patch.object(workflows, "get_screen", return_value=(frame, 900, 1600)), \
                mock.patch.object(workflows, "_log_step"):
            ok, _ = workflows._eval_condition(
                {"kind": "template_visible", "template": f"bomb_interface/mode/{name}",
                 "roi": self.MODE_ROI, "threshold": 0.8}, {}, False, "false")
        return ok

    def test_fire_mode_icons_are_told_apart(self):
        """2026-12-05: the mode button was left on slow, so Fire All missed and the rotation aborted."""
        slow = cv2.imread(str(DATA / "metrics/bomb_panel_fire_slow.png"), cv2.IMREAD_GRAYSCALE)
        all_mode = cv2.imread(str(DATA / "metrics/bomb_panel_maxed_yellow_1327.png"), cv2.IMREAD_GRAYSCALE)
        self.assertTrue(self._visible(slow, "slow_mode_tpl"))
        self.assertFalse(self._visible(slow, "rapid_mode_tpl"))
        self.assertFalse(self._visible(slow, "fireall_mode_tpl"))
        self.assertTrue(self._visible(all_mode, "fireall_mode_tpl"))
        self.assertFalse(self._visible(all_mode, "slow_mode_tpl"))
        self.assertFalse(self._visible(all_mode, "rapid_mode_tpl"))

    def test_guard_runs_before_the_rotation_fires(self):
        from config import config_workflows as cw
        guard = cw.WORKFLOWS["bomb_fire_mode_all"]
        self.assertEqual(len(guard["steps"]), 4)
        for step in guard["steps"]:
            self.assertEqual(step["type"], "if")
            cond = step["branches"][0]["condition"]
            self.assertEqual(cond["roi"], self.MODE_ROI)
            self.assertIn(cond["template"], ("bomb_interface/mode/slow_mode_tpl",
                                             "bomb_interface/mode/rapid_mode_tpl"))
        targets = [s.get("target") for s in cw.WORKFLOWS["bomb_rotation_fire"]["steps"]]
        self.assertIn("bomb_fire_mode_all", targets)
        cherry = cw.WORKFLOWS["bomb_spend_cherry"]["steps"]
        nested = cherry[1]["branches"][0]["steps"]
        self.assertIn("bomb_fire_mode_all", [s.get("target") for s in nested])
        self.assertIn("bomb_fire_mode_all", [s.get("target") for s in cherry[1]["else_steps"]])


    def _rotation_conds(self):
        from config import config_workflows as cw
        steps = cw.WORKFLOWS["bomb_rotation_fire"]["steps"]
        return {s["branches"][0]["condition"]["bomb"]: s["branches"][0]["condition"]
                for s in steps if s["type"] == "if" and "bomb" in s["branches"][0]["condition"]}

    def test_chain_and_basic_fire_above_excess_without_the_clear_switch(self):
        # Owner 2026-12-15: Basic back in the rotation like Chain, above
        # BOMB_EXCESS without needing BOMB_EXCESS_CLEAR. Mega and Infinity were
        # here too until owner 2026-12-27 (see the test below).
        conds = self._rotation_conds()
        for bomb in ("chain", "basic"):
            self.assertEqual(conds[bomb].get("value"), "excess", bomb)

    def test_founders_fires_from_30000_charges(self):
        # Owner 2026-12-31: in the rotation "if it has 30k charges".
        from config import config_workflows as cw
        step = next(s for s in cw.WORKFLOWS["bomb_rotation_fire"]["steps"] if s["type"] == "if"
                    and s["branches"][0]["condition"].get("bomb") == "founders")
        cond, fire = step["branches"][0]["condition"], step["branches"][0]["steps"]
        for count, fires in ((None, False), (29999, False), (30000, True), (90922, True)):
            with mock.patch.object(workflows, "get_screen", return_value=(np.zeros((1600, 900, 3), np.uint8), 0, 0)), \
                    mock.patch.object(workflows, "_slot_count", return_value=count):
                self.assertEqual(workflows._eval_condition(cond, {}, True, "false")[0], fires, count)
        self.assertTrue(fire[0]["verify_selected"])       # else Fire All spends the previous selection
        self.assertEqual([s["template"] for s in fire],
                         ["bomb_interface/founders_bomb_tpl", "bomb_interface/fire_all_bomb_tpl"])

    def test_mega_and_infinity_are_not_in_the_rotation(self):
        # Owner 2026-12-27: "Please disable mega and infinity on the bomb
        # rotation." A Bombs & drones row can still put them on auto-fire;
        # what stops is the panel pass emptying them on every run.
        conds = self._rotation_conds()
        self.assertNotIn("mega", conds)
        self.assertNotIn("infinity", conds)
        # and no step selects their tiles any more
        from config import config_workflows as cw
        import json
        blob = json.dumps(cw.WORKFLOWS["bomb_rotation_fire"])
        self.assertNotIn("mega_bomb_tpl", blob)
        self.assertNotIn("infinity_bomb_tpl", blob)

    def test_chain_fires_after_the_gem_chain(self):
        # Owner 2026-12-08: Battery first spends any free Cherry charges,
        # Chain comes after D20.
        from config import config_workflows as cw
        steps = cw.WORKFLOWS["bomb_rotation_fire"]["steps"]
        gem = next(i for i, s in enumerate(steps) if s.get("target") == "bomb_gem_chain")
        chain = next(i for i, s in enumerate(steps) if s["type"] == "if"
                     and s["branches"][0]["condition"].get("bomb") == "chain")
        self.assertLess(gem, chain)
        gem_steps = cw.WORKFLOWS["bomb_gem_chain"]["steps"]
        self.assertEqual(gem_steps[0]["bombs"].split(",")[0], "battery")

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



class FloorAutoStepTest(unittest.TestCase):
    """Owner 2026-12-08: the prestige switches floor Auto on first."""

    def run_step(self, reads):
        from features import floor_auto
        reads = list(reads)
        taps, logs = [], []
        with patch.object(workflows, "get_screen", side_effect=lambda *a, **k: (object(), 900, 1600)), \
                patch.object(floor_auto, "_read", side_effect=lambda img: reads.pop(0)), \
                patch.object(workflows, "tap", side_effect=lambda x, y, **k: taps.append((x, y)) or True), \
                patch.object(workflows.time, "sleep", lambda *_: None), \
                patch.object(workflows, "_log_step", lambda msg, wf: logs.append(msg)):
            self.assertTrue(workflows._step_floor_auto({}, {}))
        return taps, logs

    def test_off_is_tapped_on_and_verified(self):
        taps, logs = self.run_step([(False, (843, 867)), (True, (843, 867))])
        self.assertEqual(taps, [(843, 867)])
        self.assertIn("switched on", logs[-1])

    def test_already_on_is_left_alone(self):
        taps, _logs = self.run_step([(True, (843, 867))])
        self.assertEqual(taps, [])

    def test_hidden_toggle_never_fails_the_prestige(self):
        taps, logs = self.run_step([(None, None)])
        self.assertEqual(taps, [])
        self.assertIn("skipped", logs[-1])

    def test_prestige_switches_floor_auto_on_last(self):
        """Owner 2026-12-09: floor Auto first made the climb drop the menu taps
        (16:04); it now comes after the prestige and the page close."""
        from config import config_workflows as cw
        steps = cw.WORKFLOWS["prestige"]["steps"]
        self.assertEqual(steps[-1]["type"], "floor_auto")
        self.assertEqual([st["type"] for st in steps].count("floor_auto"), 1)

    def test_prestige_sells_and_buys_drone_points_before_prestiging(self):
        """Owner 2026-12-09: Sell All, then the drone point exchange, then the prestige."""
        from config import config_workflows as cw
        notes = [st.get("note", "") for st in cw.WORKFLOWS["prestige"]["steps"]]
        tpls = [st.get("template", "") for st in cw.WORKFLOWS["prestige"]["steps"]]
        arm = notes.index("Sell All (arm: the button turns orange)")
        self.assertTrue(notes[arm + 1].startswith("Sell All (confirm"))
        exchange = tpls.index("menu/permanent/drones/drone_exchange_tpl")
        prestige = tpls.index("menu/permanent/prestige/prestige_btn_tpl")
        self.assertLess(arm, exchange)
        self.assertLess(exchange, prestige)
        # nothing between the Sell tile and the Prestige page may block the prestige
        sell_tile = tpls.index("menu/this_prestige/sell_tpl")
        for st in cw.WORKFLOWS["prestige"]["steps"][sell_tile + 1:exchange + 1]:
            if st["type"] == "click_template":
                self.assertTrue(st.get("optional"), st["note"])


class PrestigePrepTemplateTest(unittest.TestCase):
    """Live frames 2026-12-09 (tests/data/prestige_prep)."""

    def score(self, frame, tpl, roi):
        import cv2
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        img = cv2.imread(os.path.join(root, "tests/data/prestige_prep", frame), cv2.IMREAD_GRAYSCALE)
        t = cv2.imread(os.path.join(root, "images/workflows", tpl + ".png"), cv2.IMREAD_GRAYSCALE)
        x1, y1, x2, y2 = roi
        res = cv2.matchTemplate(img[y1:y2, x1:x2], t, cv2.TM_CCOEFF_NORMED)
        _, best, _, loc = cv2.minMaxLoc(res)
        return best, (x1 + loc[0] + t.shape[1] // 2, y1 + loc[1] + t.shape[0] // 2)

    def test_sell_all_label_tap_lands_on_the_button(self):
        for frame in ("sell_page.png", "sell_page_armed.png"):
            best, (x, y) = self.score(frame, "menu/this_prestige/sell/sell_all_label_tpl", (380, 1380, 640, 1480))
            self.assertGreater(best, 0.9)
            # the Sell All button spans about x 612-755, y 1392-1458
            self.assertTrue(612 < x + 170 < 755 and 1392 < y - 19 < 1458, (x, y))
        best, _ = self.score("main_menu.png", "menu/this_prestige/sell/sell_all_label_tpl", (380, 1380, 640, 1480))
        self.assertLess(best, 0.9)

    def test_drone_exchange_templates(self):
        best, _ = self.score("drone_upgrades.png", "menu/permanent/drones/drone_max_tpl", (600, 200, 830, 300))
        self.assertGreater(best, 0.7)
        best, _ = self.score("drone_upgrades.png", "menu/permanent/drones/drone_exchange_tpl", (140, 300, 760, 410))
        self.assertGreater(best, 0.9)
        best, _ = self.score("drones_fuel_tab.png", "menu/permanent/drones/nav/Upgrades_tpl", (130, 1360, 340, 1470))
        self.assertGreater(best, 0.9)
        best, _ = self.score("sell_page.png", "pins/drones_pin_tpl", (40, 1465, 360, 1560))
        self.assertGreater(best, 0.9)
        for frame in ("drones_fuel_tab.png", "sell_page.png"):
            best, _ = self.score(frame, "menu/permanent/drones/drone_exchange_tpl", (140, 300, 760, 410))
            self.assertLess(best, 0.9, frame)


class CraftBuySettingTest(unittest.TestCase):
    """Owner 2026-12-08: settings CRAFT_BUY_UPGRADES switches the Buy part of
    Craft + Buy off (challenge run); crafting still runs."""

    def test_buy_part_is_gated_by_the_setting(self):
        from config import config_workflows as cw
        steps = cw.WORKFLOWS["craft_and_buy"]["steps"]
        # phase 5: one table answer (`buy_action_none` covers buying off and a
        # collecting target, features/policy/buy.py)
        gate = [st for st in steps if st["type"] == "if"
                and st["branches"][0]["condition"] == {"kind": "not",
                                                       "condition": {"kind": "buy_action_none"}}]
        self.assertEqual(len(gate), 1)
        inner = str(gate[0]["branches"][0]["steps"])
        self.assertIn("buy_all_tpl", inner)
        self.assertIn("upgrades_tpl", inner)
        for action in ("buy_action_pickaxe", "buy_action_exp_gain", "buy_action_buy_all"):
            self.assertIn(f"'kind': '{action}'", inner)
        self.assertNotIn("buy_all_tpl", str([st for st in steps if st is not gate[0]]))
        self.assertIn("craft_all_tpl", str(steps))


class BuyRowsTest(unittest.TestCase):
    """Contracts page frames from 2026-12-03 (Buy 1 mode unless noted)."""
    C = "menu/this_prestige/contracts/"

    def setUp(self):
        isolate_temp(self, "buy-rows-")

    def run_step(self, files, entries, strict=True, hidden=False):
        frames = [cv2.imread(str(DATA / "contracts" / f)) for f in files]
        taps, logs = [], []
        step = {"templates": ", ".join(self.C + e for e in entries), "wait_s": 0, "max_scrolls": 0,
                "strict_order": strict, "locked_template": self.C + "need_previous_tpl",
                "hidden_maxed": hidden}
        with patch.object(workflows, "get_screen", side_effect=lambda *a, **k: (frames.pop(0), 900, 1600)), \
                patch.object(workflows, "tap", side_effect=lambda x, y, **k: taps.append((x, y)) or True), \
                patch.object(workflows, "scroll", side_effect=AssertionError("no scroll expected")), \
                patch.object(workflows, "_interruptible_sleep", lambda *_: None), \
                patch.object(workflows, "_log_step", lambda msg, wf: logs.append(msg)):
            self.assertTrue(workflows._step_buy_rows(step, {}))
        return taps, logs

    def test_buys_until_unaffordable_and_strict_stops_lower_rows(self):
        # Base Game Speed lit, then dark red after the purchase; Super Star
        # (listed after it here) stays lit but must not be bought.
        taps, logs = self.run_step(["contracts_w2_lit.png", "contracts_game_speed_unaffordable.png"],
                                   ["base_game_speed_tpl", "super_star_spawn_tpl"])
        self.assertEqual(len(taps), 1)
        x, y = taps[0]
        self.assertTrue(740 <= x <= 810 and 930 <= y <= 1000, taps)
        self.assertIn("unaffordable", logs[-1])

    def test_hidden_maxed_row_is_passed_over(self):
        # Exp Gain is not on this World 2 frame while Base Game Speed is: with
        # hidden maxed rows that means Exp Gain is maxed, so buy the next one.
        taps, logs = self.run_step(["contracts_w2_lit.png", "contracts_game_speed_unaffordable.png"],
                                   ["exp_gain_tpl", "base_game_speed_tpl"], hidden=True)
        self.assertEqual(len(taps), 1, logs)
        self.assertTrue(any("not shown (maxed, hidden)" in m for m in logs), logs)

    def test_the_last_entry_hidden_does_not_burn_the_scroll_budget(self):
        """Live 2026-12-26: once the ladder unlocked and Base Game Speed hit
        its cap it vanished from the list, and because it is the LAST entry
        the hidden-maxed rule had no later label to anchor on
        (`entries[i + 1:]` is empty). Every pass then spent all 15 scrolls on
        it and bought nothing. The end-of-list test cannot save it here: it
        compares a pixel band over the animated mine the list is drawn on, so
        alternating frames never settle - which is what this test reproduces.
        """
        # Two top-of-list frames, neither showing Base Game Speed, alternating
        # so the band never repeats and the end-of-list branch never fires.
        pair = [cv2.imread(str(DATA / "contracts" / f))
                for f in ("contracts_after_prestige_locked.png", "contracts_first_row_bought.png")]
        gray = [cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) for f in pair]
        for g in gray:                       # the premise the test rests on
            self.assertFalse(workflows.find_template(g, "workflows/" + self.C + "base_game_speed_tpl.png",
                                           roi=(0, 500, 900, 1390), threshold=0.85)["found"])
        frames = [pair[i % 2] for i in range(40)]
        scrolls, logs = [], []
        step = {"templates": self.C + "base_game_speed_tpl", "wait_s": 0, "max_scrolls": 15,
                "strict_order": True, "locked_template": self.C + "need_previous_tpl",
                "hidden_maxed": True}
        with patch.object(workflows, "get_screen", side_effect=lambda *a, **k: (frames.pop(0), 900, 1600)), \
                patch.object(workflows, "tap", side_effect=AssertionError("no tap expected")), \
                patch.object(workflows, "scroll", side_effect=lambda *a, **k: scrolls.append(1) or True), \
                patch.object(workflows, "_interruptible_sleep", lambda *_: None), \
                patch.object(workflows, "_log_step", lambda msg, wf: logs.append(msg)):
            self.assertTrue(workflows._step_buy_rows(step, {}))
        self.assertLessEqual(len(scrolls), 4, logs)          # was 15
        self.assertTrue(any("last in the list" in m for m in logs), logs)
        self.assertNotIn("stopped", logs[-1])                # handled, not a strict stop

    def test_a_failed_drag_is_not_evidence_that_the_last_row_is_maxed(self):
        """CodeRabbit on PR #179: `scroll()` returns False when send_input
        raises, and LAST_ENTRY_SCROLLS counts drags, so three broken swipes
        could declare an unbought last row "maxed, hidden" and report a clean
        pass. The pixel band cannot catch it either - the band check sits
        after the hidden-maxed test, and over the animated mine the band
        differs anyway. A drag that never reached the device moved nothing,
        so it must not count toward any budget.
        """
        frames = [cv2.imread(str(DATA / "contracts" / "contracts_after_prestige_locked.png"))] * 10
        logs = []
        step = {"templates": self.C + "base_game_speed_tpl", "wait_s": 0, "max_scrolls": 15,
                "strict_order": True, "locked_template": self.C + "need_previous_tpl",
                "hidden_maxed": True}
        with patch.object(workflows, "get_screen", side_effect=lambda *a, **k: (frames.pop(0), 900, 1600)), \
                patch.object(workflows, "tap", side_effect=AssertionError("no tap expected")), \
                patch.object(workflows, "scroll", return_value=False), \
                patch.object(workflows, "_interruptible_sleep", lambda *_: None), \
                patch.object(workflows, "_log_step", lambda msg, wf: logs.append(msg)):
            self.assertTrue(workflows._step_buy_rows(step, {}))
        self.assertIn("scroll up failed", logs[-1], logs)
        self.assertFalse(any("maxed, hidden" in m for m in logs), logs)
        self.assertTrue(workflows._last_click_template_missed)   # the pass did not complete

    def test_stop_below_locked_ends_the_pass_at_the_first_locked_badge(self):
        """Owner 2026-12-26: "prevent the contracts buy process from scrolling
        down to the bottom needlessly. The first locked message should be
        sufficient." Rows unlock top to bottom, so a visible locked badge means
        every row below it is locked; hunting a row that is below the viewport
        can only end badly, and the drags are wasted. Measured the same day:
        passes that bought nothing still spent 14-15 scrolls.
        """
        # After a prestige the lower rows are locked. Base Game Speed is the
        # last row, far below the fold, so it is never on screen here.
        frames = [cv2.imread(str(DATA / "contracts" / "contracts_after_prestige_locked.png"))] * 10
        step = {"templates": self.C + "base_game_speed_tpl", "wait_s": 0, "max_scrolls": 15,
                "locked_template": self.C + "need_previous_tpl", "hidden_maxed": True,
                "stop_below_locked": True}
        scrolls, logs = [], []
        with patch.object(workflows, "get_screen", side_effect=lambda *a, **k: (frames.pop(0), 900, 1600)), \
                patch.object(workflows, "tap", side_effect=AssertionError("no tap expected")), \
                patch.object(workflows, "scroll", side_effect=lambda *a, **k: scrolls.append(1) or True), \
                patch.object(workflows, "_interruptible_sleep", lambda *_: None), \
                patch.object(workflows, "_log_step", lambda msg, wf: logs.append(msg)):
            self.assertTrue(workflows._step_buy_rows(step, {}))
        # 2026-12-26: for the LAST entry the locked stop waits for the
        # hidden-maxed patience first, because a final row the game hides at its
        # cap is indistinguishable from one below a locked badge. It takes one
        # drag to see the list is not moving and resolves as maxed-and-hidden,
        # with NO stop reason - so the pass finishes clean and the step after it
        # runs. Still far short of the 14-15 drags the owner complained about,
        # and every earlier row stops at 0 drags (the test below).
        self.assertEqual(len(scrolls), 1, logs)                  # was up to 15 drags
        self.assertNotIn("stopped:", logs[-1], logs)
        self.assertNotIn("below a locked row", logs[-1], logs)

    def test_an_earlier_row_still_stops_at_the_badge_without_scrolling(self):
        """The patience above is only for the final entry. A row with entries
        after it keeps the owner's 0-drag stop, which is the common case."""
        frames = [cv2.imread(str(DATA / "contracts" / "contracts_after_prestige_locked.png"))] * 10
        step = {"templates": self.C + "base_game_speed_tpl, " + self.C + "ore_sell_price_tpl",
                "wait_s": 0, "max_scrolls": 15,
                "locked_template": self.C + "need_previous_tpl", "hidden_maxed": True,
                "stop_below_locked": True}
        scrolls, logs = [], []
        with patch.object(workflows, "get_screen", side_effect=lambda *a, **k: (frames.pop(0), 900, 1600)), \
                patch.object(workflows, "tap", side_effect=AssertionError("no tap expected")), \
                patch.object(workflows, "scroll", side_effect=lambda *a, **k: scrolls.append(1) or True), \
                patch.object(workflows, "_interruptible_sleep", lambda *_: None), \
                patch.object(workflows, "_log_step", lambda msg, wf: logs.append(msg)):
            self.assertTrue(workflows._step_buy_rows(step, {}))
        self.assertEqual(scrolls, [], logs)
        self.assertIn("below a locked row", logs[-1], logs)


    def test_a_visible_row_sitting_too_low_is_scrolled_up_not_stopped(self):
        """Live 2026-12-26 11:13:24, the first pass after shipping the flag:
        "'super_crit_chance_tpl' is below a locked row" at 0 scrolls, two levels
        into a fresh ladder, on the row the tap above had just unlocked. A row
        that IS on screen but below `low` takes neither handling branch and
        fell into the locked short circuit; it only needs the half-length
        scroll to make room for its below-row check. The guard is
        `not m["found"]`.
        """
        img = cv2.imread(str(DATA / "contracts" / "contracts_after_prestige_locked.png"))
        frames = [img] * 12
        step = {"templates": self.C + "super_crit_chance_tpl@unlock", "wait_s": 0, "max_scrolls": 2,
                "locked_template": self.C + "need_previous_tpl", "hidden_maxed": True,
                "stop_below_locked": True}
        scrolls, logs = [], []
        # Force the found-but-too-low case: the row matches, low in the frame.
        with patch.object(workflows, "get_screen", side_effect=lambda *a, **k: (frames.pop(0), 900, 1600)), \
                patch.object(workflows, "find_template",
                             # The locked badge must be VISIBLE, or the short circuit
                             # cannot fire and the test passes with the bug restored
                             # (CodeRabbit on PR #180). super_crit matches low in the
                             # frame, which is the case under test.
                             side_effect=lambda g, t, **k: {"found": True, "cy": 1380, "cx": 400}
                             if "super_crit" in t else
                             ({"found": True, "cy": 900, "cx": 400} if "need_previous" in t
                              else {"found": False, "cy": 0, "cx": 0})), \
                patch.object(workflows, "tap", side_effect=AssertionError("no tap expected")), \
                patch.object(workflows, "scroll", side_effect=lambda *a, **k: scrolls.append(1) or True), \
                patch.object(workflows, "_interruptible_sleep", lambda *_: None), \
                patch.object(workflows, "_log_step", lambda msg, wf: logs.append(msg)):
            self.assertTrue(workflows._step_buy_rows(step, {}))
        self.assertFalse(any("below a locked row" in m for m in logs), logs)
        self.assertTrue(scrolls, logs)        # it scrolled to bring the row up

    def test_without_the_flag_the_pass_still_scrolls_to_look(self):
        """The flag is opt-in, so every other workflow keeps the old search."""
        frames = [cv2.imread(str(DATA / "contracts" / "contracts_after_prestige_locked.png"))] * 40
        step = {"templates": self.C + "base_game_speed_tpl", "wait_s": 0, "max_scrolls": 4,
                "locked_template": self.C + "need_previous_tpl", "hidden_maxed": True}
        scrolls, logs = [], []
        with patch.object(workflows, "get_screen", side_effect=lambda *a, **k: (frames.pop(0), 900, 1600)), \
                patch.object(workflows, "tap", side_effect=AssertionError("no tap expected")), \
                patch.object(workflows, "scroll", side_effect=lambda *a, **k: scrolls.append(1) or True), \
                patch.object(workflows, "_interruptible_sleep", lambda *_: None), \
                patch.object(workflows, "_log_step", lambda msg, wf: logs.append(msg)):
            self.assertTrue(workflows._step_buy_rows(step, {}))
        self.assertFalse(any("below a locked row" in m for m in logs), logs)

    def test_maxed_row_is_skipped(self):
        taps, logs = self.run_step(["contracts_exp_gain_maxed.png"], ["exp_gain_tpl"])
        self.assertEqual(taps, [])
        self.assertTrue(any("maxed" in m for m in logs), logs)

    def test_unlock_buys_one_level_and_moves_on(self):
        # After prestige every row below the first is locked; one level of
        # the first opens the second, which is then unlocked the same way.
        taps, logs = self.run_step(
            ["contracts_after_prestige_locked.png", "contracts_first_row_bought.png",
             "contracts_first_row_bought.png"],
            ["pickaxe_damage_per_contract_tpl@unlock", "triple_craft_chance_tpl@unlock"])
        self.assertEqual([y // 50 for _, y in taps], [785 // 50, 935 // 50])

    def test_locked_priority_row_stops_the_step(self):
        taps, logs = self.run_step(["contracts_after_prestige_locked.png"], ["super_crit_chance_tpl"])
        self.assertEqual(taps, [])
        self.assertIn("locked", logs[-1])
        self.assertTrue(workflows._last_click_template_missed)  # gates the lower-priority pass

    def test_row_scrolled_under_the_header_is_not_taken_for_hidden(self):
        """2026-12-09: Super Star Spawn (0/7) was seen low, one 350 px drag carried
        it under the header, and with Base Game Speed visible it was logged as
        "maxed, hidden"; Base Game Speed then stayed locked behind it every run."""
        base = cv2.imread(str(DATA / "contracts" / "contracts_super_star_gate.png"))   # star row cy ~531

        def shifted(dy):
            out = np.zeros_like(base)
            if dy > 0:
                out[dy:] = base[:-dy]
            else:
                out[:dy] = base[-dy:]
            out[:410] = base[:410]                       # the fixed header stays put
            return out
        frames = [shifted(600), shifted(-120), base, base]
        taps, logs, scrolls = [], [], []
        step = {"templates": f"{self.C}super_star_spawn_tpl@unlock, {self.C}base_game_speed_tpl",
                "wait_s": 0, "max_scrolls": 6, "strict_order": True, "hidden_maxed": True,
                "locked_template": self.C + "need_previous_tpl"}
        with patch.object(workflows, "get_screen", side_effect=lambda *a, **k: (frames.pop(0), 900, 1600)), \
                patch.object(workflows, "tap", side_effect=lambda x, y, **k: taps.append((x, y)) or True), \
                patch.object(workflows, "scroll", side_effect=lambda d, **k: scrolls.append((d, k["distance"])) or True), \
                patch.object(workflows, "_interruptible_sleep", lambda *_: None), \
                patch.object(workflows, "_log_step", lambda msg, wf: logs.append(msg)):
            self.assertTrue(workflows._step_buy_rows(step, {}))
        self.assertFalse(any("not shown (maxed, hidden)" in m for m in logs), logs)
        self.assertEqual(scrolls, [("up", 175), ("down", 175)])
        self.assertEqual(len(taps), 1, logs)
        x, y = taps[0]
        self.assertTrue(720 <= x <= 830 and 500 <= y <= 570, taps)    # Super Star's buy button

    def test_row_that_vanishes_after_its_last_purchase_is_maxed(self):
        """2026-12-09 20:09: Exp Gain bought to its max disappears at once (hidden
        maxed rows); the step dragged back down 15 times looking for it."""
        base = cv2.imread(str(DATA / "contracts" / "contracts_super_star_gate.png"))
        gone = base.copy()
        gone[500:600, 60:860] = gone[700:800, 60:860]        # Super Star's row replaced
        frames = [base, gone, gone]
        taps, logs, scrolls = [], [], []
        step = {"templates": f"{self.C}super_star_spawn_tpl, {self.C}base_game_speed_tpl",
                "wait_s": 0, "max_scrolls": 6, "strict_order": True, "hidden_maxed": True,
                "locked_template": self.C + "need_previous_tpl"}
        with patch.object(workflows, "get_screen", side_effect=lambda *a, **k: (frames.pop(0), 900, 1600)), \
                patch.object(workflows, "tap", side_effect=lambda x, y, **k: taps.append((x, y)) or True), \
                patch.object(workflows, "scroll", side_effect=lambda d, **k: scrolls.append(d) or True), \
                patch.object(workflows, "_interruptible_sleep", lambda *_: None), \
                patch.object(workflows, "_log_step", lambda msg, wf: logs.append(msg)):
            self.assertTrue(workflows._step_buy_rows(step, {}))
        self.assertEqual(len(taps), 1, logs)
        self.assertNotIn("down", scrolls, logs)
        self.assertTrue(any("not shown (maxed, hidden)" in m for m in logs), logs)

    def test_rainbow_floor_multi_label_and_level(self):
        """2026-12-11 (CONTRACT_PLAN deep): the Rainbow Floor Multi label, cut from
        contracts_game_speed_unaffordable.png, is found on the other frames that show the row,
        and nothing else is taken for it."""
        tpl = "workflows/" + self.C + "rainbow_floor_multi_tpl.png"
        for name, cy in (("contracts_w2_lit.png", 1116), ("contracts_super_star_gate.png", 831),
                         ("contracts_game_speed_unaffordable.png", 1116)):
            img = cv2.imread(str(DATA / "contracts" / name))
            m = workflows.find_template(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), tpl, roi=(0, 500, 900, 1390),
                                        threshold=0.85)
            self.assertTrue(m["found"], name)
            self.assertLessEqual(abs(m["cy"] - cy), 3, (name, m["cy"]))
            if name == "contracts_game_speed_unaffordable.png":
                self.assertEqual(workflows._row_level(img, m["cy"]), 0)     # 0/11
        for name in ("contracts_after_prestige_locked.png", "contracts_exp_gain_maxed.png",
                     "contracts_ore_sell_price_5_12.png"):
            gray = cv2.imread(str(DATA / "contracts" / name), cv2.IMREAD_GRAYSCALE)
            self.assertFalse(workflows.find_template(gray, tpl, roi=(0, 500, 900, 1390), threshold=0.85)["found"],
                             name)

    def test_finished_pass_reports_ok(self):
        workflows._last_click_template_missed = False
        self.run_step(["contracts_exp_gain_maxed.png"], ["exp_gain_tpl"])
        self.assertFalse(workflows._last_click_template_missed)


class QueueRunTest(unittest.TestCase):
    def test_queues_while_busy_without_duplicates(self):
        with patch.object(state, "workflows_running", "craft_and_buy", create=True), \
                patch.object(workflows, "_triggers", {}) as triggers, \
                patch.object(workflows, "_log", lambda *a, **k: None):
            self.assertTrue(workflows.queue_run("bomb_spend_cherry"))
            self.assertTrue(workflows.queue_run("bomb_spend_cherry"))         # coalesced
            self.assertFalse(workflows.queue_run("no_such_workflow"))
            self.assertEqual(list(triggers), ["bomb_spend_cherry"])

    def test_busy_feature_run_is_retried(self):
        with patch.object(workflows, "_triggers", {}) as pending, \
                patch.object(workflows, "_log", lambda *a, **k: None):
            workflows.queue_run("bomb_spend_cherry")
            self.assertEqual(workflows._drain_manual_queue(), ["bomb_spend_cherry"])
            workflows._trigger_result("bomb_spend_cherry", "busy")       # lock held by Founders
            self.assertEqual(workflows._drain_manual_queue(), [])         # not before the retry time
            pending["bomb_spend_cherry"]["retry_at"] = 0.5
            self.assertEqual(workflows._drain_manual_queue(), ["bomb_spend_cherry"])
            workflows._trigger_result("bomb_spend_cherry", "ok")
            self.assertEqual(pending, {})
            workflows.queue_run("bomb_spend_cherry")
            workflows._drain_manual_queue()
            workflows._trigger_result("bomb_spend_cherry", "busy")
            pending["bomb_spend_cherry"]["since"] -= workflows.TRIGGER_EXPIRES_S + 1
            pending["bomb_spend_cherry"]["retry_at"] = 0.5
            self.assertEqual(workflows._drain_manual_queue(), [])          # too old: expired
            self.assertEqual(pending, {})
            workflows._trigger_result("craft_and_buy", "busy")           # no queue entry: untouched
            self.assertEqual(pending, {})

    def test_claim_token_binds_to_the_run_and_does_not_leak(self):
        # Review follow-up 2 (B1-cycle): a duplicate-dropped queue must hand
        # the token to the existing entry; scheduler runs never inherit it.
        from features import floors
        with patch.object(state, "floor_hold_until", time.time() + 60, create=True), \
                patch.object(state, "delve_claim_run", None, create=True), \
                patch.object(state, "floor_claim_activity", "delve", create=True), \
                patch.object(workflows, "_triggers", {}) as pending, \
                patch.object(workflows, "_log", lambda *a, **k: None), \
                patch.object(floors, "delve_on", return_value=True):
            self.assertTrue(workflows.queue_run("contracts_delve", claim_token="a"))
            self.assertEqual(pending["contracts_delve"]["claim_token"], "a")
            self.assertTrue(workflows.claim_token_pending("contracts_delve", "a"))
            # A second claim while the first is queued is dropped as duplicate
            # but takes ownership of the same carrier.
            self.assertTrue(workflows.queue_run("contracts_delve", claim_token="b"))
            self.assertEqual(list(pending), ["contracts_delve"])
            self.assertEqual(pending["contracts_delve"]["claim_token"], "b")
            self.assertFalse(workflows.claim_token_pending("contracts_delve", "a"))
            self.assertFalse(workflows._cond_delve_active({}, "delve", None)[0])  # scheduler
            state.delve_claim_run = "b"
            self.assertTrue(workflows._cond_delve_active({}, "delve", None)[0])
            self.assertTrue(workflows._cond_delve_active({}, "delve", None)[0])   # inner re-check
        state.delve_claim_run = None

    def test_claim_token_for_a_running_workflow_queues_the_next_run(self):
        from features import floors
        with patch.object(state, "floor_hold_until", time.time() + 60, create=True), \
                patch.object(state, "delve_claim_run", None, create=True), \
                patch.object(state, "floor_claim_activity", "delve", create=True), \
                patch.object(workflows, "_triggers", {}) as pending, \
                patch.object(workflows, "_queue_executing", ["contracts_delve"]), \
                patch.object(workflows, "_log", lambda *a, **k: None), \
                patch.object(floors, "delve_on", return_value=True):
            workflows.queue_run("contracts_delve", claim_token="a")
            pending["contracts_delve"]["state"] = "running"
            self.assertTrue(workflows.queue_run("contracts_delve", claim_token="b"))
            self.assertEqual(pending["contracts_delve"]["again"]["claim_token"], "b")
            self.assertTrue(workflows.claim_token_pending("contracts_delve", "b"))

    def test_busy_retry_keeps_the_newer_claim_token(self):
        # Review follow-up 2 (B1-cycle): coalescing a run that arrived while
        # the busy run executed must not drop its claim token.
        with patch.object(workflows, "_triggers", {}) as pending, \
                patch.object(workflows, "_queue_executing", ["contracts_delve"]), \
                patch.object(workflows, "_log", lambda *a, **k: None), \
                patch.object(workflows, "_sync_waiting", lambda *a, **k: None), \
                patch.object(workflows, "_note_trigger", lambda *a, **k: None):
            workflows.queue_run("contracts_delve", claim_token="a")
            pending["contracts_delve"]["state"] = "running"
            workflows.queue_run("contracts_delve", claim_token="b")
            workflows._trigger_result("contracts_delve", "busy")
            self.assertEqual(pending["contracts_delve"]["state"], "queued")
            self.assertEqual(pending["contracts_delve"]["claim_token"], "b")
            self.assertIsNone(pending["contracts_delve"]["again"])

    def test_run_queue_sets_the_claim_token_for_that_run_only(self):
        # Review follow-up 2 (B1-cycle): normal claim -> queue -> run cycle.
        # The run sees the token, the token is cleared once it lands, and the
        # scheduler does not inherit it afterwards.
        from contextlib import nullcontext
        seen = []
        with patch.object(state, "workflows", {"contracts_delve": {}}), \
                patch.object(state, "workflows_lock", nullcontext(), create=True), \
                patch.object(state, "delve_claim_run", None, create=True), \
                patch.object(state, "delve_claim_token", None, create=True), \
                patch.object(state, "delve_claim_landed", 0.0, create=True), \
                patch.object(workflows, "_triggers", {}) as pending, \
                patch.object(workflows, "_log", lambda *a, **k: None), \
                patch.object(workflows, "_sync_waiting", lambda *a, **k: None), \
                patch.object(workflows, "_note_trigger", lambda *a, **k: None), \
                patch.object(workflows, "_ensure_runtime_entry"), \
                patch.object(workflows, "_record_hits", return_value={}), \
                patch.object(workflows, "_save_hits"), \
                patch.object(workflows, "_apply_defer"), \
                patch.object(workflows, "_automation_paused", return_value=False):
            workflows.queue_run("contracts_delve", claim_token="tok")
            def _run(slug, wf, manual=True, triggered=False, origin=None):
                seen.append(getattr(state, "delve_claim_run", None))
                return "ok"
            with patch.object(workflows, "_run_workflow", side_effect=_run):
                self.assertFalse(workflows._run_queue())
            self.assertEqual(seen, ["tok"])
            self.assertIsNone(state.delve_claim_token)
            self.assertGreater(state.delve_claim_landed, 0.0)
            self.assertEqual(pending, {})


class FoundersColourTest(unittest.TestCase):
    ROI = (110, 201, 753, 1021)

    def detect(self, name):
        return founders._find_crate_by_color(cv2.imread(str(DATA / "founders" / name)), self.ROI)

    def test_crate_found_on_two_floors(self):
        for name, (x, y) in (("founders_crate_beach.png", (426, 794)), ("founders_crate_cave.png", (329, 674))):
            m = self.detect(name)
            self.assertTrue(m["found"], name)
            self.assertLess(abs(m["cx"] - x) + abs(m["cy"] - y), 10, (name, m))

    def test_no_crate_no_detection(self):
        for name in ("after_claim_rewards.png", "no_crate_bomb_panel.png"):
            self.assertEqual(self.detect(name)["score"], 0.0, name)


class DigitReaderTest(unittest.TestCase):
    def test_hud_numbers_and_level_boxes(self):
        from core.digit_reader import read_fraction, read_int, read_text
        up = cv2.imread(str(DATA / "metrics/upgrades_pickaxe_55_171_gems_309.png"))
        self.assertEqual(read_fraction(up, (690, 312, 815, 342)), (55, 171))
        self.assertEqual(read_int(up, (560, 40, 668, 72)), 309)
        ct = cv2.imread(str(DATA / "metrics/contracts_exp_gain_6_6.png"))
        self.assertEqual(read_text(ct, (590, 716, 708, 746)), "6/6")

    def test_bomb_counts(self):
        from core.digit_reader import read_int
        img = cv2.imread(str(DATA / "metrics/bomb_panel_counts.png"))
        expected = {"gem": 166, "battery": 35, "d20": 45, "basic": 575, "chain": 866, "exp": 0, "infinity": 138}
        for name, value in expected.items():
            cx, cy = workflows._BOMB_SLOTS[name]
            self.assertEqual(read_int(img, (cx - 38, cy + 22, cx + 42, cy + 46), "cnt"), value, name)

    def test_capped_yellow_3457_reads_on_every_capped_bomb(self):
        """2026-12-13: a capped Transmuter 3457 (yellow, orange-shaded top-left
        edges) read as None, so the inverted hold never engaged; the white
        Plenty count beside it must still read normally."""
        from features import floor_slot
        img = cv2.imread(str(DATA / "targets/bomb_panel_yellow_cap_3457.png"))
        expected = {"plenty": 3420, "transmuter": 3457, "exp": 3457, "mega": 3457, "infinity": 73,
                    "veinmorph": 2297}
        for name, value in expected.items():
            self.assertEqual(floor_slot._bomb_count(img, name), value, name)

    def test_founders_count_under_its_coin(self):
        """The coin covers the digits' top row: read_int gave None on every
        frame (2026-12-31), so a Founders rule could never fire."""
        panel = np.zeros((1600, 900, 3), np.uint8)
        for name, value in (("yellow_90922", 90922), ("white_65489", 65489), ("green_64568", 64568),
                            ("white_28330", 28330), ("white_0", 0),
                            ("green_46255", None)):     # 3 or 5: refused, not guessed
            panel[1153:1177, 463:543] = cv2.imread(str(DATA / f"bombs/founders_count_{name}.png"))
            self.assertEqual(workflows._slot_count(panel, "founders"), value, name)

    def test_cut_top_reader_agrees_with_the_normal_one(self):
        from core.digit_reader import read_int_cut_top
        for f in ("metrics/bomb_panel_counts.png", "metrics/bomb_panel_maxed_yellow_1327.png",
                  "targets/bomb_panel_yellow_cap_3457.png"):
            img = cv2.imread(str(DATA / f))
            for name, (cx, cy) in workflows._BOMB_SLOTS.items():
                value = None if name == "founders" else workflows._slot_count(img, name)
                if value is not None:
                    self.assertEqual(read_int_cut_top(img, (cx - 38, cy + 27, cx + 42, cy + 46)), value, (f, name))

    def test_maxed_yellow_counts(self):
        """Basic and Chain at the cap (yellow, shaded) read as None before 2026-12-04."""
        from core.digit_reader import read_int
        img = cv2.imread(str(DATA / "metrics/bomb_panel_maxed_yellow_1327.png"))
        expected = {"gem": 207, "cherry": 205, "battery": 75, "d20": 11, "basic": 1327, "chain": 1327,
                    "exp": 1182, "infinity": 26}
        for name, value in expected.items():
            cx, cy = workflows._BOMB_SLOTS[name]
            self.assertEqual(read_int(img, (cx - 38, cy + 22, cx + 42, cy + 46), "cnt"), value, name)


class FloorsTest(unittest.TestCase):
    def test_sign_floors_on_the_panel(self):
        from features import floor_panel
        img = cv2.imread(str(DATA / "floors/floor_panel_world1_signs_3_9_22.png"))
        self.assertEqual(floor_panel.sign_floors(img), [3, 9, 22])
        self.assertEqual(floor_panel.floor_button(22), (691, 701))
        self.assertIsNone(floor_panel.panel_deepest(img))  # World 1 tab; the current floor is on World 2
        deepest = cv2.imread(str(DATA / "floors/floor_panel_world2_current_44.png"))
        self.assertTrue(floor_panel.panel_deepest(deepest))  # floor 44 green, last floor of the last open world


    def test_deepest_floor_from_the_hud_arrows(self):
        from features import floors
        from features import floor_panel
        deep = cv2.imread(str(DATA / "floors/mine_deepest_floor.png"), cv2.IMREAD_GRAYSCALE)
        upper = cv2.imread(str(DATA / "floors/mine_floor_not_deepest.png"), cv2.IMREAD_GRAYSCALE)
        self.assertTrue(floors.on_mine(deep) and floors.on_mine(upper))
        self.assertTrue(floor_panel.deepest_floor(deep))
        self.assertFalse(floor_panel.deepest_floor(upper))


class AutofireAndXpTest(unittest.TestCase):
    def test_counts_next_to_bomb_art(self):
        from core.digit_reader import read_int
        img = cv2.imread(str(DATA / "metrics/mine_bomb_panel_exp_selected_xp_6.72t.png"))
        slots = {"plenty": (320, 1231), "mega": (501, 1231), "transmuter": (681, 1231), "exp": (412, 1231),
                 "basic": (140, 1231), "gem": (139, 1131)}
        expected = {"plenty": 1005, "mega": 1005, "transmuter": 1005, "exp": 868, "basic": 180, "gem": 30}
        for name, value in expected.items():
            cx, cy = slots[name]
            self.assertEqual(read_int(img, (cx - 38, cy + 22, cx + 42, cy + 46), "cnt"), value, name)

    def test_xp_text(self):
        from core.digit_reader import read_xp, read_xp_text
        img = cv2.imread(str(DATA / "metrics/mine_bomb_panel_exp_selected_xp_6.72t.png"))
        self.assertEqual(read_xp_text(img), "6.72t/7.07t")
        self.assertEqual(read_xp(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)), (6.72e12, 7.07e12))
        for name, text in (("xp_330m", "330m/374m"), ("xp_378k", "378k/440k"), ("xp_71.3b", "71.3b/74.1b")):
            self.assertEqual(read_xp_text(cv2.imread(str(DATA / f"metrics/{name}.png"))), text, name)
        # engineering notation (owner setting since 2026-12-06; letters stopped at 970t)
        img = cv2.imread(str(DATA / "metrics/xp_4.94e15.png"))
        self.assertEqual(read_xp_text(img), "4.94e15/5.01e15")
        xp, need = read_xp(img)
        self.assertAlmostEqual(xp / 4.94e15, 1.0)
        self.assertAlmostEqual(need / 5.01e15, 1.0)
        # four significant digits (game option, 2026-12-28): the text outgrows its box
        img = cv2.imread(str(DATA / "targets/research_industrial_veins_four_digits.png"))
        self.assertEqual(read_xp_text(img), "2.455e21/2.519e21")
        self.assertAlmostEqual(read_xp(img)[1] / 2.519e21, 1.0)
        self.assertIsNone(read_xp(img, (118, 40, 360, 80)))   # clipped: not 251.9

    def test_is_clipped(self):
        from core.digit_reader import is_clipped
        for text in ("2.519e2", "52.50e1", "52.50e", "52.50", "52."):
            self.assertTrue(is_clipped(text), text)
        for text in ("2.519e21", "52.50e12", "101e3", "6.72t", "408857", "0", "", None):
            self.assertFalse(is_clipped(text), text)

    def test_hud_gold(self):
        # 2026-12-09: the gold balance uses the XP font with a lower "e" (xp/e_gold.png)
        from core.digit_reader import read_gold
        for path, value in (("prestige_prep/sell_page.png", 3.74e9), ("prestige_prep/drone_upgrades.png", 4.40e9),
                            ("metrics/upgrades_w2_rows_gold_1.33e9.png", 1.33e9),
                            ("metrics/event_page_gold_170e6.png", 170e6)):
            gold = read_gold(cv2.imread(str(DATA / path)))
            self.assertIsNotNone(gold, path)
            self.assertAlmostEqual(gold / value, 1.0, msg=path)
        # the XP line is not mistaken for gold
        self.assertIsNone(read_gold(cv2.imread(str(DATA / "metrics/xp_4.94e15.png")), roi=(118, 40, 360, 80)))

    def test_read_metrics_gold_from_sell(self):
        import tempfile
        from unittest import mock
        from features import metrics, workflows
        frames = [cv2.imread(str(DATA / "prestige_prep/drone_upgrades.png")),
                  cv2.imread(str(DATA / "metrics/upgrades_w2_rows_gold_1.33e9.png"))]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(metrics, "_dir", lambda: Path(tmp)):
            metrics.reset_for_tests()
            try:
                with mock.patch.object(workflows, "get_screen", side_effect=[(f, 900, 1600) for f in frames]):
                    workflows._step_read_metrics({"kind": "gold", "label": "before_sell"}, {})
                    workflows._step_read_metrics({"kind": "gold", "label": "after_sell"}, {})
                self.assertAlmostEqual(metrics.latest("gold_before_sell"), 4.40e9)
                self.assertAlmostEqual(metrics.latest("gold_from_sell"), 1.33e9 - 4.40e9)
                # a stale "before" value is not used
                metrics.record("gold_before_sell", 1.0, ts=time.time() - 600)
                self.assertIsNone(metrics.latest("gold_before_sell", max_age_s=120))
            finally:
                metrics.reset_for_tests()

    def test_parse_amount(self):
        from core.digit_reader import parse_amount
        for text, value in (("6.72t", 6.72e12), ("378k", 3.78e5), ("12", 12.0), ("4.94e15", 4.94e15),
                            ("70.4e6", 7.04e7), ("1e3", 1e3)):
            self.assertAlmostEqual(parse_amount(text) / value, 1.0, msg=text)
        for text in ("", "e5", "4.9e", "4.9ex", "1.2q", "4.9e1.5"):
            self.assertIsNone(parse_amount(text), text)

    def test_panel_max_floor(self):
        from features import floor_panel
        self.assertEqual(floor_panel.panel_max_floor(cv2.imread(str(DATA / "floors/floor_panel_world1_floors_1_17.png"))), 17)
        self.assertEqual(floor_panel.panel_max_floor(cv2.imread(str(DATA / "floors/floor_panel_world2_current_44.png"))), 44)
        self.assertEqual(floor_panel.panel_max_floor(cv2.imread(str(DATA / "floors/floor_panel_world1_signs_3_9_22.png"))), 42)

    def test_delve_keeps_resource_bombs(self):
        """Contracts: Deep Delve on: Plenty/Transmuter while either has charges, before Exp."""
        from features import floors
        floors.reset_after_prestige()
        on = {"contracts_delve": {"enabled": True}}
        try:
            floors.S._last_early.update(plenty=1100, transmuter=200)
            with mock.patch.object(floors.state, "workflows", on, create=True), \
                    mock.patch.object(floors.s, "stocks.excess", 1050), mock.patch.object(floors.s, "stocks.band", 100):
                self.assertTrue(floors.delve_on())
                floors.S._last_early["plenty"] = 960
                self.assertTrue(floors.delve_on())                                   # down to excess - range
                floors.S._last_early["plenty"] = 940
                self.assertFalse(floors.delve_on())
                floors.S._last_early["plenty"] = 1000
                self.assertFalse(floors.delve_on())                                  # back only from the excess
                floors.S._last_early["plenty"] = 1100
                self.assertTrue(floors.delve_on())
        finally:
            floors.reset_after_prestige()
            floors.S._last_early.clear(); floors.S._delve_live = False

    def test_slot_templates(self):
        from features import floors
        from features import floor_slot
        for fixture, want in (("autofire_on_plenty", "plenty"), ("autofire_on_exp_spark", "exp"),
                              ("autofire_on_mega", "mega"), ("autofire_on_infinity", "infinity"),
                              ("autofire_on_founders", "founders")):
            gray = cv2.imread(str(DATA / f"floors/{fixture}.png"), cv2.IMREAD_GRAYSCALE)
            self.assertEqual(floor_slot.slot_bomb(gray), want, fixture)   # Exp scores 0.78 on Mega: best wins
            self.assertTrue(floors._found(gray, floors.AF_STOP, floors.AF_ROI, 0.85)["found"])

    def test_autofire_state_is_read_from_the_screen(self):
        """Auto-fire switched to another bomb by hand: the remembered bomb is dropped and re-applied."""
        from features import floors
        from features import floor_slot
        img = cv2.imread(str(DATA / "floors/autofire_on_founders.png"))
        floors.reset_after_prestige()
        floors.S._applied = "mega"
        floors.S._world1_done = True   # no floor panel read
        # The charge memories are kept across prestiges on purpose (mega/plenty
        # stocks do not reset), so a counts read left by another test decides
        # this one's bomb; clear them here.
        floors.S._last_early.clear()
        floors.S._last_exp_count = None
        floors.S._last_vein = None
        logs = []
        try:
            # The row names Mega; the slot shows Founders.
            with combo_rows(auto="mega", pulse="off"), \
                    mock.patch.object(floors, "current_floor", return_value=64), \
                    mock.patch("features.detect_floor.known_floor", return_value=64), \
                    mock.patch("features.drone_pause.fix_toggles"), \
                    mock.patch("features.drone_pause.set_mode"), \
                    mock.patch("features.drone_suits.settle", return_value=dict(SETTLED)), \
                    mock.patch.object(floor_slot, "_bomb_count",
                                      side_effect=lambda _img, name: {"mega": 1000, "infinity": 100}.get(name)), \
                    mock.patch.object(floors.state, "floor_applied", None, create=True), \
                    mock.patch.object(floors.state, "target_floor", None, create=True):
                taps = []
                floors.manage_autofire(lambda: img, lambda x, y: taps.append((x, y)), lambda s: None,
                                       logs.append)
            self.assertTrue(any("shows founders, expected mega" in m for m in logs), logs)
            self.assertIn(floor_slot.AF_BOMBS["mega"], taps)
        finally:
            floors.reset_after_prestige()

    def test_closed_bomb_panel_is_opened_to_read(self):
        """2026-12-08 12:42: a closed panel after a restart left auto-fire unmanaged for a run."""
        from features import floors
        from features import floor_slot
        from features import floor_drones
        img = np.zeros((1600, 900, 3), np.uint8)
        floors.reset_after_prestige()
        floors.S._world1_done = True
        st = {"open": False}

        def found(gray, tpl, roi, thr):
            if tpl == floors.EXP_BOMB:
                return {"found": st["open"], "cx": 0, "cy": 0}
            if tpl == floors.BOMB_CLOSED:
                return {"found": not st["open"], "cx": 816, "cy": 1302}
            return {"found": False, "cx": 0, "cy": 0}

        def tap(x, y):
            taps.append((x, y))
            if (x, y) == (816, 1302):
                st["open"] = True
        taps, logs = [], []
        try:
            with mock.patch.object(floors, "on_mine", return_value=True), \
                    mock.patch.object(floors, "_found", side_effect=found), \
                    mock.patch.object(floors, "current_floor", return_value=40), \
                    mock.patch("features.detect_floor.known_floor", return_value=40), \
                    mock.patch("features.drone_pause.fix_toggles"), \
                    mock.patch.object(floor_drones, "_manage_drone_mode"), \
                    mock.patch.object(floor_slot, "vein_count", return_value=None), \
                    mock.patch.object(floor_slot, "slot_bomb", return_value="off"), \
                    mock.patch.object(floor_slot, "_bomb_count", return_value=900), \
                    mock.patch("features.metrics.record"), \
                    mock.patch.object(floors.state, "floor_applied", None, create=True), \
                    mock.patch.object(floors.state, "target_floor", None, create=True):
                floors.manage_autofire(lambda: img, tap, lambda s: None, logs.append)
            self.assertIn((816, 1302), taps)
            self.assertTrue(any("opened to read the counts" in m for m in logs), logs)
            self.assertEqual(floors.S._last_exp_count, 900)
        finally:
            floors.reset_after_prestige()

    def test_guessed_deep_floor_changes_nothing(self):
        """A guessed floor of 60+ (deepest reached; the banner unread) keeps the applied bomb and Chain."""
        from features import floors
        from features import floor_slot
        img = cv2.imread(str(DATA / "floors/autofire_on_founders.png"))
        floors.reset_after_prestige()
        floors.S._world1_done = True
        try:
            for exact, want_chain, want_right in ((None, None, None), (64, "running", "running")):
                floors.S._applied = "exp"     # e.g. Exp firing before an unseen jump
                # The row fires Mega from floor 50: only a read floor can say so.
                with combo_rows(**FLOOR_STEP_ROW), \
                        mock.patch.object(floors, "current_floor", return_value=64), \
                        mock.patch("features.detect_floor.known_floor", return_value=exact), \
                        mock.patch("features.drone_pause.fix_toggles") as toggles, \
                        mock.patch("features.drone_pause.set_mode"), \
                        mock.patch("features.drone_suits.settle", return_value={"status": "switched", "want": None, "hold_s": 0.0, "fails": 0, "why": ""}), \
                        mock.patch.object(floor_slot, "_bomb_count",
                                          side_effect=lambda _img, name: {"mega": 1000, "infinity": 100}.get(name)), \
                        mock.patch.object(floors.state, "floor_applied", None, create=True), \
                        mock.patch.object(floors.state, "target_floor", None, create=True):
                    taps = []
                    floors.manage_autofire(lambda: img, lambda x, y: taps.append((x, y)), lambda s: None,
                                           lambda m: None)
                self.assertEqual(toggles.call_args.kwargs["want"],
                                 {"chain": want_chain, "right": want_right, "cherry": "paused"}, exact)
                if exact is None:
                    self.assertEqual(taps, [])            # the slot (Founders) stays, no re-apply
                    self.assertEqual(floors.S._applied, "founders")
                else:
                    self.assertIn(floor_slot.AF_BOMBS["mega"], taps)
        finally:
            floors.reset_after_prestige()

    def test_the_floor_check_switches_the_controls_from_its_decision(self):
        """S5b (docs/SIMPLIFY_PLAN.md): the toggles and the pause mode are the
        Decision's, switched before the bomb; a Decision without a bomb still
        gives them; without a usable Decision the strategy's run-floor rule
        keeps the Chain and nothing else is touched."""
        from features import floor_slot, floors
        img = cv2.imread(str(DATA / "floors/autofire_on_founders.png"))
        floors.reset_after_prestige()
        floors.S._world1_done = True
        try:
            doctored = ("paused", "off", "doctored", {"cherry": None}, "paused")
            for case, rows, controls in (("decision", True, "real"), ("doctored", True, doctored),
                                         ("no bomb row", False, "real"), ("no usable decision", True, None)):
                floors.S._applied = "exp"
                order = []
                with contextlib.ExitStack() as stack:
                    if rows:
                        stack.enter_context(combo_rows(**FLOOR_STEP_ROW))
                    if controls != "real":
                        stack.enter_context(mock.patch.object(floors, "_decision_controls", return_value=controls))
                    for p in (mock.patch.object(floors, "current_floor", return_value=64),
                              mock.patch("features.detect_floor.known_floor", return_value=64),
                              mock.patch("features.drone_pause.set_mode"),
                              mock.patch("features.drone_suits.settle", return_value={"status": "switched", "want": None, "hold_s": 0.0, "fails": 0, "why": ""}),
                              mock.patch.object(floor_slot, "_bomb_count",
                                                side_effect=lambda _img, name: {"mega": 1000, "infinity": 100}.get(name)),
                              mock.patch.object(floors.state, "floor_applied", None, create=True),
                              mock.patch.object(floors.state, "target_floor", None, create=True)):
                        stack.enter_context(p)
                    toggles = stack.enter_context(mock.patch(
                        "features.drone_pause.fix_toggles", side_effect=lambda *a, **k: order.append("toggles")))
                    floors.manage_autofire(lambda: img, lambda x, y: order.append((x, y)), lambda s: None,
                                           lambda m: None)
                    trace = dict(floors.S.last_trace)
                    holds = floors.state.mine_holds_allowed
                want = {"decision": {"chain": "running", "right": "running", "cherry": "paused"},
                        "doctored": {"chain": "paused", "right": "paused", "cherry": None},
                        "no bomb row": {"chain": "running", "right": "running", "cherry": "paused"},
                        "no usable decision": {"chain": None, "right": None, "cherry": "paused"}}[case]
                self.assertEqual(toggles.call_args.kwargs["want"], want, case)
                self.assertEqual(order[0], "toggles", case)
                self.assertEqual("table_error" in trace, case == "no usable decision", case)
                self.assertEqual(trace["chain"], want["chain"], case)
                if case == "no usable decision":
                    self.assertIsNone(holds)
                if case in ("decision", "doctored"):
                    self.assertIn(floor_slot.AF_BOMBS["mega"], order[1:], case)     # the bomb after the toggles
                if case == "no bomb row":
                    self.assertEqual(order, ["toggles"], case)                       # no row, no bomb tap
        finally:
            floors.reset_after_prestige()

    def test_chain_stays_running_while_upgrade_buying_is_off(self):
        """Owner decision f: Chain runs by default, whatever
        CRAFT_BUY_UPGRADES says. The table runs Chain on an exact shallow
        floor either way and leaves a guessed floor as the game has it
        (guard 2)."""
        from features import floors
        from features import floor_slot
        img = cv2.imread(str(DATA / "floors/autofire_on_founders.png"))
        floors.reset_after_prestige()
        floors.S._world1_done = True
        try:
            for buy, exact, want_chain, want_right in ((True, 20, "running", "paused"),
                                                       (False, 20, "running", "paused"),
                                                       (False, None, None, None),
                                                       (True, None, None, None)):
                with mock.patch.object(floors.s, "CRAFT_BUY_UPGRADES", buy, create=True), \
                        mock.patch.object(floors, "current_floor", return_value=20), \
                        mock.patch("features.detect_floor.known_floor", return_value=exact), \
                        mock.patch("features.drone_pause.fix_toggles") as toggles, \
                        mock.patch("features.drone_pause.set_mode"), \
                        mock.patch("features.drone_suits.settle", return_value={"status": "switched", "want": None, "hold_s": 0.0, "fails": 0, "why": ""}), \
                        mock.patch.object(floor_slot, "_bomb_count", return_value=None), \
                        mock.patch.object(floors.state, "floor_applied", None, create=True), \
                        mock.patch.object(floors.state, "target_floor", None, create=True):
                    floors.manage_autofire(lambda: img, lambda x, y: None, lambda s: None, lambda m: None)
                self.assertEqual(toggles.call_args.kwargs["want"],
                                 {"chain": want_chain, "right": want_right, "cherry": "paused"},
                                 (buy, exact))
        finally:
            floors.reset_after_prestige()

    def test_the_rows_drones_are_settled_once_per_check(self):
        """The drones of the combo row the check decided on go to the suit
        actuator once, and the trace carries them and the actuator's status."""
        from features import floors
        from features import floor_slot
        img = cv2.imread(str(DATA / "floors/autofire_on_founders.png"))
        floors.reset_after_prestige()
        floors.S._world1_done = True
        try:
            with combo_rows(drones=["void", "starburst"]), \
                    mock.patch.object(floors, "current_floor", return_value=20), \
                    mock.patch("features.detect_floor.known_floor", return_value=20), \
                    mock.patch.object(floors, "prestige_runs", return_value=False), \
                    mock.patch("features.drone_pause.fix_toggles"), \
                    mock.patch("features.drone_pause.set_mode"), \
                    mock.patch("features.drone_suits.settle",
                               return_value={"status": "switched", "want": ("void", "starburst"),
                                             "hold_s": 0.0, "fails": 0, "why": ""}) as settle, \
                    mock.patch.object(floor_slot, "_bomb_count", return_value=None), \
                    mock.patch.object(floors.state, "automation_paused", False, create=True), \
                    mock.patch.object(floors.state, "floor_applied", None, create=True), \
                    mock.patch.object(floors.state, "target_floor", None, create=True):
                floors.manage_autofire(lambda: img, lambda x, y: None, lambda s: None,
                                       lambda m: None)
            self.assertEqual(floors.S.last_trace["suit_table"], ("void", "starburst"))
            settle.assert_called_once()
            self.assertEqual(settle.call_args.args[4], ("void", "starburst"))
            self.assertEqual(settle.call_args.kwargs["blocked"], "")
            self.assertEqual(floors.S.last_trace["suit_status"], "switched")
        finally:
            floors.reset_after_prestige()

    def test_a_swap_that_left_the_menu_open_stops_the_floor_check(self):
        """A failed suit visit that did not get back to the mine stops the
        floor check. The suits settle after the bomb decision, so the
        auto-fire taps come first and the swap is last."""
        from features import floors
        from features import floor_slot
        img = cv2.imread(str(DATA / "floors/autofire_on_founders.png"))
        floors.reset_after_prestige()
        floors.S._world1_done = True
        taps, taps_at_settle = [], []
        try:
            with combo_rows(auto="mega", pulse="off", drones=["void", "starburst"]), \
                    mock.patch.object(floors, "current_floor", return_value=20), \
                    mock.patch("features.detect_floor.known_floor", return_value=20), \
                    mock.patch.object(floors, "prestige_runs", return_value=False), \
                    mock.patch("features.drone_pause.fix_toggles"), \
                    mock.patch("features.drone_pause.set_mode"), \
                    mock.patch("features.drone_suits.settle",
                               side_effect=lambda *a, **k: (taps_at_settle.append(len(taps)) or
                                                            {"status": "failed", "want": ("void", "starburst"),
                                                             "hold_s": 0.0, "fails": 1,
                                                             "why": "void did not equip; not back on the mine (menu)"})), \
                    mock.patch.object(floor_slot, "_bomb_count",
                                      side_effect=lambda _img, name: {"mega": 1000, "infinity": 100}.get(name)), \
                    mock.patch.object(floors.state, "automation_paused", False, create=True), \
                    mock.patch.object(floors.state, "floor_applied", None, create=True), \
                    mock.patch.object(floors.state, "target_floor", None, create=True):
                result = floors.manage_autofire(lambda: img, lambda x, y: taps.append((x, y)),
                                                lambda s: None, lambda m: None)
            self.assertEqual(result, "suit swap left the mine")
            self.assertIn(floor_slot.AF_BOMBS["mega"], taps)
            self.assertEqual(taps_at_settle, [len(taps)])   # the swap came after every auto-fire tap
        finally:
            floors.reset_after_prestige()

    def test_the_suits_are_those_of_the_decision_this_check_made(self):
        """The suits settle after the check's bomb decision and are that
        decision's; a check that ended before deciding settles nothing."""
        from types import SimpleNamespace
        from features import floors
        decision = SimpleNamespace(suit=("elixir", "void"), suit_because="test row")

        def fake_check(decided):
            def run(*a, **k):
                floors.S._suit_pending = {"force": None, "decided": decided}
                floors.S.last_decision = (decision, {})
                floors.S._decision_published = floors.S._decision_check
                return "switched to exp"
            return run

        try:
            for decided, calls in ((True, 1), (False, 0)):
                with mock.patch.object(floors, "_manage_autofire", side_effect=fake_check(decided)), \
                        mock.patch.object(floors, "prestige_runs", return_value=False), \
                        mock.patch.object(floors.state, "automation_paused", False, create=True), \
                        mock.patch("features.drone_suits.settle", return_value=dict(SETTLED)) as settle:
                    self.assertEqual(floors.manage_autofire(lambda: None, lambda *a: None,
                                                            lambda *_a: None, lambda *_a: None),
                                     "switched to exp")
                self.assertEqual(settle.call_count, calls, decided)
                if calls:
                    self.assertEqual(settle.call_args.args[4], ("elixir", "void"))
        finally:
            floors.reset_after_prestige()

    def test_a_prestige_blocks_the_suit_swap(self):
        """A forced bomb (the prestige's) decides no suits, so the Drones menu
        is never opened for it, also in a strategy that never prestiges. A
        prestiging run hands the actuator the block for a row's drones."""
        from features import floors
        from features import floor_slot
        img = cv2.imread(str(DATA / "floors/autofire_on_founders.png"))
        floors.reset_after_prestige()
        floors.S._world1_done = True
        try:
            for force, prestiging in (("transmuter", False), (None, True)):
                with combo_rows(drones=["void", "starburst"]), \
                        mock.patch.object(floors, "current_floor", return_value=20), \
                        mock.patch("features.detect_floor.known_floor", return_value=20), \
                        mock.patch.object(floors, "prestige_runs", return_value=prestiging), \
                        mock.patch("features.drone_pause.fix_toggles"), \
                        mock.patch("features.drone_pause.set_mode"), \
                        mock.patch("features.drone_suits.settle",
                                   return_value={"status": "blocked (prestige)", "want": ("void", "starburst"),
                                                 "hold_s": 0.0, "fails": 0, "why": ""}) as settle, \
                        mock.patch.object(floor_slot, "_bomb_count", return_value=None), \
                        mock.patch.object(floors.state, "automation_paused", False, create=True), \
                        mock.patch.object(floors.state, "floor_applied", None, create=True), \
                        mock.patch.object(floors.state, "target_floor", None, create=True):
                    floors.manage_autofire(lambda: img, lambda x, y: None, lambda s: None, lambda m: None,
                                           force=force)
                if force:
                    settle.assert_not_called()
                    self.assertIsNone(floors.S.last_trace["suit_table"])
                else:
                    self.assertEqual(settle.call_args.kwargs["blocked"], "prestige")
        finally:
            floors.reset_after_prestige()

    def test_guessed_floor_keeps_the_slot_not_the_memory(self):
        """Guessed floor, the slot shows Founders, memory says Exp: no taps, and
        _applied follows the slot (Exp is not re-applied from memory)."""
        from features import floors
        from features import floor_slot
        img = cv2.imread(str(DATA / "floors/autofire_on_founders.png"))
        floors.reset_after_prestige()
        floors.S._world1_done = True
        floors.S._applied = "exp"
        floors.S._last_exp_count = 1200
        floors.S._last_destruct.update(mega=1000, infinity=10)
        logs = []
        try:
            with combo_rows(**FLOOR_STEP_ROW), \
                    mock.patch.object(floors, "current_floor", return_value=64), \
                    mock.patch("features.detect_floor.known_floor", return_value=None), \
                    mock.patch("features.drone_pause.fix_toggles"), \
                    mock.patch("features.drone_pause.set_mode"), \
                    mock.patch("features.drone_suits.settle", return_value={"status": "switched", "want": None, "hold_s": 0.0, "fails": 0, "why": ""}), \
                    mock.patch.object(floor_slot, "_bomb_count", return_value=None), \
                    mock.patch.object(floors.state, "floor_applied", None, create=True), \
                    mock.patch.object(floors.state, "target_floor", None, create=True):
                taps = []
                result = floors.manage_autofire(lambda: img, lambda x, y: taps.append((x, y)), lambda s: None,
                                                logs.append)
            self.assertEqual(taps, [])
            self.assertEqual(result, "unchanged")
            self.assertEqual(floors.S._applied, "founders")
            self.assertTrue(any("shows founders, expected exp -> following the screen" in m for m in logs), logs)
        finally:
            floors.reset_after_prestige()
            floors.S._last_destruct.clear()
            floors.S._last_exp_count = None

    def test_restart_seeds_applied_from_the_slot(self):
        """After a restart (no memory) the row's Mega is on the slot: nothing is
        tapped, though Infinity has more charges, and the memory takes the
        slot from the screen."""
        from features import floors
        from features import floor_slot
        img = cv2.imread(str(DATA / "floors/autofire_on_mega.png"))
        floors.reset_after_prestige()
        floors.S._world1_done = True
        counts = {"mega": 1332, "infinity": 1435}
        try:
            with combo_rows(auto="mega", pulse="off"), \
                    mock.patch.object(floors, "current_floor", return_value=64), \
                    mock.patch("features.detect_floor.known_floor", return_value=64), \
                    mock.patch("features.drone_pause.fix_toggles"), \
                    mock.patch("features.drone_pause.set_mode"), \
                    mock.patch("features.drone_suits.settle", return_value={"status": "switched", "want": None, "hold_s": 0.0, "fails": 0, "why": ""}), \
                    mock.patch.object(floor_slot, "_bomb_count", side_effect=lambda _i, n: counts.get(n)), \
                    mock.patch.object(floors.state, "floor_applied", None, create=True), \
                    mock.patch.object(floors.state, "target_floor", None, create=True):
                taps = []
                result = floors.manage_autofire(lambda: img, lambda x, y: taps.append((x, y)), lambda s: None,
                                                lambda m: None)
            self.assertEqual((taps, result), ([], "unchanged"))
            self.assertEqual(floors.S._applied, "mega")
        finally:
            floors.reset_after_prestige()
            floors.S._last_destruct.clear()

    def test_star_floor_preference(self):
        """Owner 2026-12-04: star chasing picks the Virtual zone (19-24) first, else the deepest."""
        from features import floors
        self.assertEqual(floors.pick_sign([6, 8, 22, 30, 40], ("virtual",)), 22)
        self.assertEqual(floors.pick_sign([6, 20, 24, 40], ("virtual",)), 24)
        self.assertEqual(floors.pick_sign([6, 8, 28, 30, 40], ("virtual",)), 40)
        self.assertEqual(floors.pick_sign([6, 22, 40], ()), 40)

    def test_floor_1_greyed_up_arrow_is_the_mine(self):
        """2026-12-06 floor 1 challenge: the greyed up arrow (no floor above)
        must still read as the mine HUD, or a rainbow floor waits frozen."""
        import os
        from features import floors, ui_nav
        data = os.path.join(os.path.dirname(__file__), "data", "floors")
        img = cv2.imread(os.path.join(data, "mine_floor1_rainbow_paused.png"))
        self.assertTrue(floors.on_mine(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)))
        self.assertEqual(ui_nav.locate(img)[0], "mine")
        panel = cv2.imread(os.path.join(data, "floor_panel_world1_signs_3_9_22.png"))
        self.assertFalse(floors.on_mine(cv2.cvtColor(panel, cv2.COLOR_BGR2GRAY)))

    def test_star_floors_in_world_2(self):
        """Owner 2026-12-06: World 2 sign floors count (+42). The move itself
        is the floor actuator's (the old star step's mover is deleted)."""
        import os
        from features import floor_panel
        data = os.path.join(os.path.dirname(__file__), "data", "floors")
        w1 = cv2.imread(os.path.join(data, "floor_panel_world1_signs_3_9_22.png"))
        w2 = cv2.imread(os.path.join(data, "floor_panel_world2_current_44.png"))
        # paste floor 3's sign (left column, row 1) onto World 2 row 1 left: floor 45
        y3 = int(round(floor_panel.FLOOR_ROW0_Y + floor_panel.FLOOR_PITCH))
        x1, x2 = floor_panel.SIGN_X[0]
        w2[y3 - 25:y3 + 25, x1:x2] = w1[y3 - 25:y3 + 25, x1:x2]
        self.assertEqual(floor_panel.sign_floors(w2), [3])
        real = cv2.imread(os.path.join(data, "floor_panel_world2_signs_47_54_60.png"))  # live 2026-12-06 08:56
        self.assertEqual(floor_panel.sign_floors(real), [5, 12, 18])   # + 42 = 47, 54, 60

    def test_star_step_applies_the_activity_claim(self):
        """Phase 4b: the claim (not the step mode or STAR_PRIORITY) owns
        the floor; the actuator applies it."""
        from features import arbiter, beliefs, workflows
        from features.actuators import floor as actuator
        from features.policy.activities import Claim
        claim = Claim("target_farm", 40, why="farming")
        seen = []
        with mock.patch.object(beliefs, "snapshot", return_value={}), \
                mock.patch.object(arbiter, "decide", return_value=mock.Mock(claim=claim)), \
                mock.patch.object(arbiter, "shadow_star"), \
                mock.patch.object(actuator, "reconcile",
                                  side_effect=lambda c, *a, **k: seen.append(c) or "moved to floor 40"), \
                mock.patch.object(workflows, "_game_io", return_value=(None, None, None)):
            workflows._step_star_floor({"type": "star_floor", "mode": "always",
                                        "prefer_floors": "19-24"}, {})
        self.assertEqual(seen, [claim])

    def test_a_paused_star_step_remembers_no_claim(self):
        """Audit B3: the step remembered every claim it reconciled, so a paused
        tick (like a resume without a read floor or a refused queue) stored a
        phantom 45 s contract hold, which then outranked the star and target
        claims. The actuator writes the claim memory now, and only on apply."""
        from features import arbiter, beliefs, workflows
        from features.actuators import floor as actuator
        from features.policy import activities
        from features.policy.activities import Claim
        claim = Claim("delve", 55, expires=time.time() + 45, why="Deep Delve")
        memory = {}
        with mock.patch.object(beliefs, "snapshot", return_value={}), \
                mock.patch.object(arbiter, "decide", return_value=mock.Mock(claim=claim)), \
                mock.patch.object(arbiter, "shadow_star"), \
                mock.patch.object(activities, "memory", return_value=memory), \
                mock.patch.object(actuator, "reconcile", return_value="paused after current"), \
                mock.patch.object(state, "automation_paused", True, create=True), \
                mock.patch.object(workflows, "_log_step"), \
                mock.patch.object(workflows, "_game_io", return_value=(None, None, None)):
            self.assertTrue(workflows._step_star_floor({"type": "star_floor"}, {}))
        self.assertNotIn("delve", memory)

    def test_star_step_leaves_the_floor_when_beliefs_are_unavailable(self):
        # Review follow-up 1 (CR F7): a failed snapshot must not leave `pre`
        # unbound, and the step leaves the floor untouched.
        from features import beliefs, workflows
        from features.actuators import floor as actuator
        logs = []
        with mock.patch.object(beliefs, "snapshot", side_effect=RuntimeError("no beliefs")), \
                mock.patch.object(actuator, "reconcile") as reconcile, \
                mock.patch.object(workflows, "_log_step", side_effect=lambda m, wf: logs.append(m)), \
                mock.patch.object(workflows, "_game_io", return_value=(None, None, None)):
            self.assertTrue(workflows._step_star_floor({"type": "star_floor", "mode": "always"}, {}))
        reconcile.assert_not_called()
        self.assertTrue(any("beliefs unavailable" in m for m in logs))


class StarBuffParkTest(unittest.TestCase):
    """The star buff park's watcher and the park's run-state edges.

    The park itself is the star_park claim (tests/test_policy_activities.py);
    the old star step that these tests drove is deleted (audit 2026-12-13,
    D5). `floor_view.buff_parked()` is the view of the claim the floor actuator applied.
    """

    def setUp(self):
        from features import floors
        from features import floor_buffs
        floors.reset_after_prestige()
        self.buff = True
        # `star_buff` asks `_found` for the buff icon: self.buff drives it.
        self.patches = [mock.patch.object(floor_buffs, "_found", side_effect=self.found)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        from features import floors
        floors.reset_after_prestige()

    def found(self, gray, tpl, roi, thr):
        from features import floors
        from features import floor_buffs
        if tpl == floor_buffs.STAR_BUFF:
            return {"found": self.buff}
        return {"found": tpl == floors.PANEL_TITLE}





    def test_floor_auto_wake_retries_with_fresh_frames(self):
        from features import floor_auto
        floor_auto._urgent_until = 0.0
        floor_auto._wake_ts = 0.0
        floor_auto._wake_evt.clear()
        floor_auto.wake()
        self.assertTrue(floor_auto._wake_evt.is_set())
        self.assertGreater(floor_auto._urgent_until, time.time())
        with mock.patch.object(floor_auto, "is_game_running", return_value=True), \
                mock.patch.object(floor_auto, "_blocked", return_value=""), \
                mock.patch.object(floor_auto.frames, "wait_after", return_value=None) as wait:
            self.assertEqual(floor_auto.check_once(), "unknown (no frame)")
            wait.assert_called_once_with(floor_auto._wake_ts, timeout=floor_auto.WAKE_RETRY_S,
                                         max_age=5.0)                 # ignores a frame from before the wake
        floor_auto._urgent_until = 0.0
        floor_auto._wake_ts = 0.0
        floor_auto._wake_evt.clear()

    def test_star_buff_template_on_real_frames(self):
        """2026-12-08 frames: the telescope "2x" buff row (0:21 left) and a frame without it."""
        from features import floor_buffs
        self.patches[0].stop()                                    # real _found
        try:
            for name, want in (("star_gen_buff_active.png", True), ("no_star_gen_buff.png", False)):
                gray = cv2.cvtColor(cv2.imread(str(DATA / "hud" / name)), cv2.COLOR_BGR2GRAY)
                self.assertEqual(floor_buffs.star_buff(gray), want, name)
        finally:
            self.patches[0].start()

    def test_prestige_run_final_stretch_waits_for_the_climb_floor(self):
        from features import floors
        floors.S._world1_done, floors.S._max_floor = True, 44
        with mock.patch.object(state, "workflows", {"auto_prestige": {"enabled": True}}, create=True), \
                mock.patch.object(floors, "climb_floor", return_value=48):
            self.assertFalse(floors.final_stretch())
        self.assertTrue(floors.final_stretch())                        # auto_prestige off: World 1 rule




    def test_floor_priority_is_no_longer_read_by_the_step(self):
        """Phase 4b: FLOOR_PRIORITY reaches the claim through the strategy
        (features/policy/strategy.py), not through the step's old mode."""
        from features import arbiter, beliefs, workflows
        from features.actuators import floor as actuator
        from features.policy.activities import Claim
        seen = []
        with mock.patch.object(beliefs, "snapshot", return_value={}), \
                mock.patch.object(arbiter, "decide", return_value=mock.Mock(claim=Claim("star_park", 22))), \
                mock.patch.object(arbiter, "shadow_star"), \
                mock.patch.object(actuator, "reconcile",
                                  side_effect=lambda c, *a, **k: seen.append(c.activity) or "ok"), \
                mock.patch.object(workflows, "_game_io", return_value=(None, None, None)):
            workflows._step_star_floor({"type": "star_floor", "mode": "setting"}, {})
        self.assertEqual(seen, ["star_park"])






    def test_prestige_releases_the_star_floor(self):
        from features import floors
        state.floor_applied = floor_view.record("star_follow")
        state.floor_star_floor = 60
        self.assertTrue(floors.final_stretch())
        floors.reset_after_prestige()
        self.assertFalse(floor_view.star_active())
        self.assertFalse(floors.final_stretch())


    def test_the_watcher_leaves_at_once_when_the_buff_ends(self):
        """Owner 2026-12-10: the buff end was noticed 1-2 min late (30 s floor
        manager, two misses). The star_buff_end watcher (stars watcher frames)
        counts misses while parked for the buff, releases the park and queues
        the floor manager, which then leaves at once."""
        from features import floor_buffs
        img = np.zeros((1600, 900, 3), np.uint8)
        self.assertIsNone(floor_buffs.star_buff_end_detect(make_frame(img)))      # not parked: no look
        state.floor_applied = floor_view.record("star_park")
        self.buff = True
        self.assertIsNone(floor_buffs.star_buff_end_detect(make_frame(img, ts=100.0)))   # the buff is on
        self.buff = False
        # banner-length gaps are no hit: it takes 4 misses spanning 1.5 s on stream frames
        for k in range(3):
            self.assertIsNone(floor_buffs.star_buff_end_detect(
                make_frame(img, ts=101.0 + 0.4 * k)))
        self.assertIn("star buff gone", floor_buffs.star_buff_end_detect(
            make_frame(img, ts=102.5)))
        self.assertFalse(floor_view.star_active())
        self.assertFalse(floor_buffs.buff_parked())
        self.assertIsNone(floor_buffs.star_buff_end_detect(make_frame(img)))       # left: the watcher is idle again
        from features import watch_list
        w = watch_list.get("star_buff_end")
        self.assertEqual((w.every_s, w.needs_mine), (0.0, True))
        from config import config_workflows as cw
        trigger = next(t for t in cw.WORKFLOWS["floor_manager"]["triggers"]
                       if t.get("watcher") == "star_buff_end")
        self.assertEqual((trigger["priority"], trigger["expires_s"], trigger["cooldown_s"]),
                         ("urgent", 60.0, 30.0))

    def test_the_watcher_wakes_the_floor_auto_guard_once(self):
        from features import floor_auto
        from features import floor_buffs
        img = np.zeros((1600, 900, 3), np.uint8)
        with mock.patch.object(floor_auto, "wake") as wake:
            state.floor_applied = floor_view.record("star_park")
            self.buff = True
            self.assertIsNone(floor_buffs.star_buff_end_detect(make_frame(img, ts=100.0)))
            self.buff = False
            for k in range(3):
                self.assertIsNone(floor_buffs.star_buff_end_detect(
                    make_frame(img, ts=101.0 + 0.4 * k)))
            wake.assert_not_called()
            self.assertIn("star buff gone", floor_buffs.star_buff_end_detect(
                make_frame(img, ts=102.5)))
            wake.assert_called_once()
            # Released by release_buff_park: the park flag is clear, so the
            # queued floor manager finds nothing left to do.
            self.assertFalse(floor_buffs.buff_parked())

    def test_the_released_park_ends_the_star_buff_at_once(self):
        """Owner 2026-12-20 ("drone unpause is happening too slowly"): the
        floor check the buff end queues must not still see the buff through
        the BUFF_SEEN_S grace, or it keeps the park for another 30 s check."""
        from features import floor_auto
        from features import floor_buffs
        img = np.zeros((1600, 900, 3), np.uint8)
        with mock.patch.object(floor_auto, "wake"):
            state.floor_applied = floor_view.record("star_park")
            self.buff = True
            self.assertIsNone(floor_buffs.star_buff_end_detect(make_frame(img, ts=100.0)))
            self.buff = False
            state.star_buff_seen_ts = time.time()          # seen a moment ago
            self.assertTrue(floor_buffs.star_buff_active())
            for k in range(3):
                floor_buffs.star_buff_end_detect(make_frame(img, ts=101.0 + 0.4 * k))
            self.assertIn("star buff gone", floor_buffs.star_buff_end_detect(
                make_frame(img, ts=102.5)))
            self.assertFalse(floor_buffs.star_buff_active())

    def test_a_late_floor_panel_is_closed(self):
        """2026-12-20: Floor Select opened after the 1.2 s wait and stayed open;
        a late panel is closed and the open still counts as failed."""
        from features import floors
        taps = []
        looks = iter([(object(), False), (object(), True)])
        with mock.patch.object(floors, "_wait_template", side_effect=lambda *a, **k: next(looks)):
            self.assertIsNone(floors._open_panel(lambda: None, lambda x, y, *a, **k: taps.append((x, y)),
                                                 lambda t: None))
        self.assertEqual(taps, [floors.PANEL_BUTTON, floors.PANEL_CLOSE])
        looks = iter([(object(), False), (object(), False)])
        taps.clear()
        with mock.patch.object(floors, "_wait_template", side_effect=lambda *a, **k: next(looks)):
            self.assertIsNone(floors._open_panel(lambda: None, lambda x, y, *a, **k: taps.append((x, y)),
                                                 lambda t: None))
        self.assertEqual(taps, [floors.PANEL_BUTTON])      # never opened: nothing to close

class WorldPanelTest(unittest.TestCase):
    def test_world2_locked_until_floor42(self):
        from features import floor_panel
        locked = cv2.imread(str(DATA / "floors/floor_panel_world2_locked.png"))
        open_w2 = cv2.imread(str(DATA / "floors/floor_panel_world2_current_44.png"))
        w1 = cv2.imread(str(DATA / "floors/floor_panel_world1_floors_1_17.png"))
        self.assertFalse(floor_panel.world_has_floors(locked))
        self.assertTrue(floor_panel.world_has_floors(open_w2))
        self.assertTrue(floor_panel.world_has_floors(w1))
        self.assertEqual(floor_panel.sign_floors(w1), [3, 9])  # only floors reached this run are listed

    def test_floor_auto_follows_the_claim_not_the_old_star_flag(self):
        """Phase 4b: a stale star flag no longer blocks or unblocks the guard;
        the actuator's claim hold does."""
        from features import floor_auto
        state.floor_applied = floor_view.record("star_park")
        state.floor_claim_hold = False
        try:
            self.assertEqual(floor_auto._blocked(), "")
            state.floor_claim_activity = "star_park"
            state.floor_claim_hold = True
            self.assertEqual(floor_auto._blocked(), "holding the floor for star_park")
        finally:
            state.floor_applied = None
            state.floor_claim_hold = False
            state.floor_claim_activity = ""


class LootbugMenuTest(unittest.TestCase):
    def test_artifact_panel_is_not_a_lootbug(self):
        from features import lootbug
        img = cv2.imread(str(DATA / "lootbug/lootbug_false_artifact_panel.png"), cv2.IMREAD_GRAYSCALE)
        self.assertTrue(lootbug._menu_open(img))
        m, _buy = lootbug._detect(img)
        self.assertFalse(m["found"])

    def test_banked_lootbugs(self):
        from features import lootbug
        img = cv2.imread(str(DATA / "lootbug/bank_counter_7.png"), cv2.IMREAD_GRAYSCALE)
        m, _buy = lootbug._detect(img)
        self.assertTrue(m["found"] and m.get("bank"))
        self.assertLess(abs(m["cx"] - 105) + abs(m["cy"] - 583), 8)
        state.target_saves_gems = True
        try:
            self.assertTrue(lootbug._detect(img)[0].get("bank", False))    # owner 12-11: a gem target does not block it
        finally:
            state.target_saves_gems = False
        for name in ("bank_counter_on_upgrades_page.png", "no_bank_counter.png"):  # menu open / none banked
            m, _buy = lootbug._detect(cv2.imread(str(DATA / "lootbug" / name), cv2.IMREAD_GRAYSCALE))
            self.assertFalse(m.get("bank", False) and m["found"], name)


class HindsightTest(unittest.TestCase):
    def test_best_point_and_share(self):
        from features import run_tracker
        start = 1000.0
        ups = [[start + 60 * m, lv] for m, lv in ((5, 100), (10, 110), (20, 126), (30, 128))]
        level, minutes, share = run_tracker.hindsight(ups, start, start + 40 * 60)
        self.assertEqual((level, round(minutes)), (126, 20))
        self.assertTrue(0.5 < share < 0.8, share)


class CatcherTest(unittest.TestCase):
    def frames(self, prefix):
        return [cv2.imread(str(DATA / f"catcher/{prefix}_{i}.png")) for i in range(3)]

    def test_falling_star_is_targeted_ahead(self):
        from features import catcher
        targets = catcher.moving_targets(self.frames("star"), catcher.STAR, dt=0.5, exclude=catcher.STAR_EXCLUDE)
        self.assertEqual(len(targets), 1)
        x, y = targets[0]
        self.assertTrue(600 <= x <= 645 and 255 <= y <= 300, targets)  # star at (649,256), moving down-left

    def test_snowflake_is_targeted(self):
        from features import catcher
        self.assertEqual(len(catcher.moving_targets(self.frames("flake"), catcher.FLAKE, dt=0.38)), 1)

    def disc_frames(self, ys, colour=(40, 190, 250)):
        frames = []
        for y in ys:
            img = np.full((1600, 900, 3), (235, 225, 215), np.uint8)   # snow
            cv2.circle(img, (450, y), 20, colour, -1)
            frames.append(img)
        return frames

    def test_gold_flake_must_fall(self):
        from features import catcher
        falling = catcher.moving_targets(self.disc_frames([500, 545, 590]), catcher.GOLD_FLAKE, dt=0.5)
        rising = catcher.moving_targets(self.disc_frames([590, 545, 500]), catcher.GOLD_FLAKE, dt=0.5)
        self.assertEqual(len(falling), 1)
        self.assertEqual(rising, [])                # "+125 Coins" text floats up

    def test_unknown_falling_colour_is_logged_not_tapped(self):
        from features import catcher
        frames = self.disc_frames([500, 545, 590], colour=(200, 40, 220))   # magenta, one hue
        win = event_collect._Window()
        for i, f in enumerate(frames):
            win.add(f, i * 0.5)
        tally = {}
        with mock.patch.object(event_collect, "tap", return_value=True) as tap, \
                mock.patch.object(event_collect, "bot_log") as log, \
                mock.patch.object(catcher, "_save_set", return_value="x"):
            self.assertEqual(event_collect._tap_flakes(win, tally), 0)
        tap.assert_not_called()
        self.assertIn("no known snowflake colour", log.call_args[0][0])

    def test_flake_window_analyses_each_frame_once(self):
        """Live 2026-12-04 17:38: re-analysing all three frames for every hold
        cost 0.23 s per hold and cancelled the overlapped capture."""
        from features import catcher
        frames = self.disc_frames([400, 445, 490, 535])
        real = catcher._blob_list
        calls = []
        win = event_collect._Window()
        with mock.patch.object(catcher, "_blob_list",
                               side_effect=lambda img, spec, **k: calls.append(1) or real(img, spec, **k)), \
                mock.patch.object(event_collect, "tap", return_value=True), \
                mock.patch.object(event_collect, "bot_log"):
            for i, f in enumerate(frames):
                win.add(f, i * 0.5)
                event_collect._tap_flakes(win, {})
        self.assertEqual(len(calls), 4 * 3)      # four frames x (blue, gold, colourful); no purple on snow

    def event_window(self, prefix, gaps):
        win, t = event_collect._Window(), time.time() - gaps[0] - gaps[1]   # frame 2 is fresh
        for i in range(3):
            win.add(cv2.imread(str(DATA / f"event/{prefix}_{i}.png")), t)
            t += gaps[min(i, 1)]
        return win

    def tap_window(self, win):
        taps, tally = [], {}
        # Frame 2 is the fresh one; pin the clock to it so a slow host (or a
        # slow image read before this call) cannot make _tap_flakes age it and
        # project the flake further down than the aim (a 2026-12-12 flake under
        # load: 88 px lower, outside the test's box).
        clock = mock.Mock(time=lambda: win.stamps[2])
        with mock.patch.object(event_collect, "time", clock), \
                mock.patch.object(event_collect, "tap", side_effect=lambda x, y, **k: taps.append((x, y)) or True), \
                mock.patch.object(event_collect, "bot_log") as log, \
                mock.patch.object(event_collect.catcher, "_save_set", return_value="x"), \
                mock.patch.object(event_collect, "_candidate_saved", 0.0):
            event_collect._tap_flakes(win, tally)
        return taps, tally, [c[0][0] for c in log.call_args_list]

    def test_corrupted_basic_flake_is_tapped(self):
        # 2026-12-05 07:40: the corrupted stage's basic flake (dark purple
        # outline, lavender body, white cross) falling and swaying over the
        # pink ground, x 397 -> 386 -> 427, y 818 -> 949 -> 1019.
        win = self.event_window("flake_purple", (2.0, 1.0))
        self.assertTrue(event_collect.corrupted(win.ground(2)))
        taps, tally, lines = self.tap_window(win)
        self.assertEqual(tally, {"purple": 1})
        x, y = taps[0]
        self.assertTrue(400 <= x <= 455 and 1015 <= y <= 1060, taps)
        self.assertEqual(lines, [f"[EVENT] tapped 1 purple snowflake(s) at [{taps[0]}]"])

    def test_corrupted_flake_at_the_field_edge_is_tapped(self):
        # 2026-12-05 08:59: a purple flake over the field's left border.
        taps, tally, _lines = self.tap_window(self.event_window("flake_purple_edge", (2.0, 1.0)))
        self.assertEqual(tally, {"purple": 1})
        self.assertTrue(140 <= taps[0][0] <= 190 and 1060 <= taps[0][1] <= 1110, taps)

    def test_flake_beside_the_field_is_tapped(self):
        # 2026-12-05 09:13 (owner): a purple flake at (840, 693), right of the
        # field, over the darker page background. Frames 0 and 1 are frame 1
        # with the flake moved 130 and 65 px up (its real frame 0 was split
        # by the field outline).
        real = cv2.imread(str(DATA / "event/flake_offfield_1.png"))
        patch = real[655:735, 800:880].copy()
        background = real[905:985, 800:880].copy()
        win, now = event_collect._Window(), time.time()
        for i, up in enumerate([130, 65, 0]):
            img = real.copy()
            img[655:735, 800:880] = background
            img[655 - up:735 - up, 800:880] = patch
            win.add(img, now - 2.0 + i)
        taps, tally, lines = self.tap_window(win)
        self.assertEqual(tally, {"purple": 1})
        x, y = taps[0]
        self.assertTrue(825 <= x <= 855 and 690 <= y <= 730, taps)

    def test_no_taps_or_logs_on_player_popups(self):
        # 09:13 and 09:18: damage numbers, enemy HP bars, "+12 Coins" and the
        # player's own colours were logged as unknown blobs and tapped as a
        # "rainbow" at (331, 782), on the player.
        for prefix in ("flake_offfield", "flake_player_popups"):
            win = self.event_window(prefix, (2.0, 1.0))
            taps, tally, lines = self.tap_window(win)
            self.assertNotIn("rainbow", tally, prefix)
            self.assertEqual(lines, [], prefix)
        img = cv2.imread(str(DATA / "event/flake_player_popups_2.png"))
        self.assertTrue(event_collect.near_player((331, 782), event_collect.players(img)))

    def test_burst_taps_are_re_aimed_by_fall_speed(self):
        """A burst of flakes: each tap takes ~0.2 s, so later aims move down
        by their own fall speed; one predicted below the page is skipped."""
        import types
        clock = [100.0]
        fake = types.SimpleNamespace(time=lambda: clock[0])
        win = event_collect._Window()
        for i in range(3):
            win.add(np.zeros((1600, 900, 3), np.uint8), 99.0 + 0.5 * i)
        aims = [("gold", 300, 500, 100.0), ("purple", 400, 600, 50.0), ("purple", 500, 700, 0.0),
                ("purple", 600, 1340, 120.0)]
        taps = []

        def tap(x, y, **k):
            taps.append((x, y, k.get("hold_ms")))
            clock[0] += 0.2
            return True
        with mock.patch.object(event_collect, "time", fake), \
                mock.patch.object(event_collect, "find_flakes", return_value=aims), \
                mock.patch.object(event_collect, "tap", side_effect=tap), \
                mock.patch.object(event_collect, "bot_log"):
            self.assertEqual(event_collect._tap_flakes(win, {}), 3)
        # No hold_ms: the default press (TAP_HOLD_MS) applies.
        self.assertEqual(taps, [(300, 500, None), (400, 610, None), (500, 700, None)])

    def test_no_aim_on_the_hud_boxes(self):
        self.assertTrue(event_collect._no_tap(700, 1220))     # Seasonal bar arrow
        self.assertTrue(event_collect._no_tap(300, 210))      # Player box
        self.assertTrue(event_collect._no_tap(450, 1400))     # tab bar
        self.assertFalse(event_collect._no_tap(840, 693))     # beside the field
        self.assertFalse(event_collect._no_tap(60, 1300))     # below the field, left

    def test_corrupted_field_without_flakes_is_quiet(self):
        # 2026-12-05 08:48: ghosts, the miner and the pink ground's own
        # saturated texture (logged as hue-148 "Rainbow candidates" before).
        taps, tally, lines = self.tap_window(self.event_window("flake_none_corrupted", (1.0, 1.0)))
        self.assertEqual((taps, tally, lines), ([], {}, []))

    def test_rainbow_flake_on_snow_is_tapped(self):
        # 2026-12-04 21:36: a rainbow-striped flake (red/yellow/green bands)
        # falling down-right; it was only logged as a candidate then.
        win = self.event_window("flake_rainbow", (2.0, 1.0))
        self.assertFalse(event_collect.corrupted(win.ground(2)))
        self.assertEqual(event_collect.flake_kind(win.frames[2], (216, 513), win.ground(2)[0])[0], "rainbow")
        taps, tally, lines = self.tap_window(win)
        self.assertEqual(tally, {"rainbow": 1})
        self.assertTrue(lines[0].startswith(f"[EVENT] tapped 1 rainbow snowflake(s) at [{taps[0]}]"), lines)
        x, y = taps[0]
        self.assertTrue(200 <= x <= 235 and 510 <= y <= 545, taps)

    def test_swaying_gold_flake_is_tapped(self):
        # 2026-12-04 20:22: x 199 -> 191 -> 179; the constant-velocity fit
        # alone missed it.
        from features import catcher
        win = self.event_window("flake_gold", (1.0, 1.0))
        self.assertEqual(catcher.moving_targets(win.frames, catcher.GOLD_FLAKE, times=win.stamps), [])
        _taps, tally, _lines = self.tap_window(win)
        self.assertEqual(tally, {"gold": 1})

    def test_rainbow_is_tapped_before_gold_on_pink(self):
        pink = cv2.cvtColor(np.uint8([[[140, 107, 222]]]), cv2.COLOR_HSV2BGR)[0, 0].tolist()
        win = event_collect._Window()
        for i, y in enumerate([500, 560, 620]):
            img = np.full((1600, 900, 3), pink, np.uint8)
            cv2.circle(img, (600, y), 22, (40, 190, 250), -1)               # gold
            for k, colour in enumerate([(0, 0, 255), (0, 255, 255), (0, 200, 0), (255, 80, 0)]):
                cv2.rectangle(img, (280, y - 24 + 12 * k), (328, y - 13 + 12 * k), colour, -1)
            cv2.rectangle(img, (298, y - 4), (310, y + 4), (255, 255, 255), -1)   # white centre
            win.add(img, time.time() - 1.0 + i * 0.5)
        self.assertTrue(event_collect.corrupted(win.ground(2)))
        taps, tally, lines = self.tap_window(win)
        self.assertEqual(tally, {"rainbow": 1, "gold": 1})
        self.assertLess(abs(taps[0][0] - 304), 10)                          # rainbow first
        self.assertTrue(lines[0].startswith("[EVENT] tapped 1 rainbow"), lines)
        self.assertTrue(lines[1].startswith("[EVENT] tapped 1 gold"), lines)

    def test_cropped_blob_list_matches_the_full_frame(self):
        from features import catcher
        img = self.frames("flake")[1]
        x1, y1, x2, y2 = catcher.FLAKE["field"]
        full = dict(catcher.FLAKE, field=(0, 0, img.shape[1], img.shape[0]))
        inside = [b for b in catcher._blob_list(img, full) if x1 <= b[0] < x2 and y1 <= b[1] < y2]
        self.assertEqual(len(catcher._blob_list(img, catcher.FLAKE)), len(inside))

    def test_glowing_lava_is_not_a_target(self):
        from features import catcher
        self.assertEqual(catcher.moving_targets(self.frames("still"), catcher.STAR, dt=0.5,
                                                exclude=catcher.STAR_EXCLUDE), [])

    def test_star_on_a_space_floor_is_targeted_once(self):
        # Floor 30, 2026-12-03: the glyph splits the star's body and a sparkle
        # trails it, so nearest-neighbour pairing missed it; one tap expected.
        from features import catcher
        targets = catcher.moving_targets(self.frames("space_star"), catcher.STAR, dt=0.45,
                                         exclude=catcher.STAR_EXCLUDE)
        self.assertEqual(len(targets), 1, targets)
        x, y = targets[0]
        # Star near (357,705) in frame 2, moving up; its sprite spans about
        # x 305-395, y 655-750 there (about 21 px higher after the lead).
        # Since 2026-12-05 (hue from 16) the orange ring it crosses in frame 2
        # (hue 20, like the star's rim) joins its blob and pulls the aim
        # about 25 px down-left, still on the sprite.
        self.assertTrue(310 <= x <= 390 and 640 <= y <= 725, targets)

    def test_rock_swap_is_not_a_target(self):
        # A mined rock replaced by another changes the gold clusters between
        # frames; frame 0 and 2 show the same rock, so nothing moved.
        from features import catcher
        self.assertEqual(catcher.moving_targets(self.frames("rock_swap"), catcher.STAR, dt=0.45,
                                                exclude=catcher.STAR_EXCLUDE), [])

    def test_super_star_candidates_are_logged_and_saved(self):
        from features import catcher
        frames = []
        for i in range(3):
            img = np.zeros((1600, 900, 3), np.uint8)
            cv2.circle(img, (400 + 30 * i, 500 + 30 * i), 30, (255, 120, 60), -1)  # blue, hue ~110
            frames.append(img)
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(catcher.s, "TEMP_DIR", Path(tmp)), \
                patch.object(catcher, "bot_log") as log, \
                patch.object(catcher, "DEBUG_KEEP", 3), \
                patch.object(catcher, "_super_saved", 0.0):
            catcher._remember(frames, [0.0, 0.45, 0.9])
            hit = catcher.super_star_detect(make_frame(frames[2]))
            self.assertIn("super star", hit)
            self.assertIn("super-star candidate", log.call_args.args[0])
            self.assertEqual(len(list(Path(tmp, "catch_debug").glob("super_*.png"))), 3)
            # gold-only matcher ignores it
            self.assertEqual(catcher.moving_targets(frames, catcher.STAR, dt=0.45), [])

    def test_rainbow_burst_is_seen_but_not_a_plain_floor(self):
        # Floor sweep 2026-12-03: a one-frame diagonal shower of rainbow stars
        # on floor 16; the same floor without it is not rainbow.
        from features import catcher
        from core import frames as frame_store
        burst = cv2.imread(str(DATA / "catcher/rainbow_burst.png"))
        plain = cv2.imread(str(DATA / "catcher/magma_floor_16.png"))
        self.assertTrue(catcher.rainbow_burst(burst)[0])
        self.assertFalse(catcher.rainbow_burst(plain)[0])
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(catcher.s, "TEMP_DIR", Path(tmp)), \
                patch.object(catcher, "bot_log") as log, \
                patch.object(catcher, "_burst_saved", 0.0), \
                patch.object(catcher, "_rainbow_since", None), \
                patch.object(catcher, "_rainbow_reported", False), \
                patch.object(frame_store, "_recent", collections.deque(maxlen=3)):
            for i, img in enumerate([plain, burst, plain]):
                frame_store.publish(make_frame(img, ts=100.0 + 0.45 * i))
            self.assertEqual(catcher.rainbow_detect(make_frame(plain, ts=100.9)),
                             "rainbow burst")
            self.assertIn("rainbow burst", log.call_args.args[0])
            self.assertEqual(len(list(Path(tmp, "catch_debug").glob("rainbow_*.png"))), 3)
            for i in range(3):
                frame_store.publish(make_frame(plain, ts=101.0 + 0.45 * i))
            self.assertIsNone(catcher.rainbow_detect(make_frame(plain, ts=101.9)))
            # rainbow in every frame for RAINBOW_FLOOR_S: reported once as a floor
            with patch.object(catcher, "RAINBOW_FLOOR_S", 0.0):
                for i in range(3):
                    frame_store.publish(make_frame(burst, ts=102.0 + 0.45 * i))
                self.assertEqual(catcher.rainbow_detect(make_frame(burst, ts=102.9)),
                                 "rainbow start")
                catcher.rainbow_detect(make_frame(burst, ts=102.9))
            floor_lines = [c.args[0] for c in log.call_args_list if "rainbow floor?" in c.args[0]]
            self.assertEqual(len(floor_lines), 1)

    def test_uneven_frame_gaps_use_the_capture_times(self):
        from features import catcher
        frames = self.frames("space_star")
        even = catcher.moving_targets(frames, catcher.STAR, dt=0.45, exclude=catcher.STAR_EXCLUDE)
        timed = catcher.moving_targets(frames, catcher.STAR, exclude=catcher.STAR_EXCLUDE,
                                       times=[0.0, 0.45, 0.90])
        self.assertEqual(even, timed)


class RainbowFramesTest(unittest.TestCase):
    """The rainbow watcher judges the three newest published frames: all
    rainbow starts/keeps the lasting time, anything else ends it. The rule
    does not depend on the stars watcher or the loop's cadence."""

    def setUp(self):
        from core import frames as frame_store
        from features import catcher
        self.frames, self.catcher = frame_store, catcher
        patches = [
            patch.object(frame_store, "_recent", collections.deque(maxlen=3)),
            patch.object(catcher, "_rainbow_since", None),
            patch.object(catcher, "_rainbow_reported", False),
            patch.object(catcher, "_burst_saved", 0.0),
            patch.object(catcher, "bot_log"),
            patch.object(catcher, "_save_set", return_value="saved"),
            patch.object(catcher, "rainbow_burst",
                         side_effect=lambda img: (img == "rainbow", 50000, 7, 1.9)),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def publish(self, imgs, start, step=0.43, on_mine=True):
        for i, img in enumerate(imgs):
            self.frames.publish(make_frame(img, ts=start + i * step, on_mine=on_mine))
        return make_frame(imgs[-1], ts=start + (len(imgs) - 1) * step, on_mine=on_mine)

    def check(self, img, now):
        frame = self.frames.recent(1)[-1] if self.frames.recent(1) else make_frame(img, ts=now)
        with patch.object(self.catcher.time, "time", return_value=now):
            hit = self.catcher.rainbow_detect(frame)
            lasting = self.catcher.rainbow_lasting()
        return hit, lasting

    def test_rainbow_lasting_grows_across_buff_pause_stars_off_and_fast_frames(self):
        self.publish(["rainbow"] * 3, start=100.0)
        self.assertEqual(self.check("rainbow", 101.0), ("rainbow start", 1.0))
        start = 101.0
        for state_name, value in (("starburst_buff_on", True),
                                  ("automation_paused", True),
                                  ("star_catcher_enabled", False)):
            with patch.object(state, state_name, value):
                self.publish(["rainbow"] * 3, start=start)
                hit, lasting = self.check("rainbow", start + 1.0)
                self.assertEqual(hit, "rainbow burst")
                self.assertAlmostEqual(lasting, start + 1.0 - 100.0)
                start += 3.0
        # Fast hold frames: the three are close together and keep the same time.
        self.publish(["rainbow"] * 3, start=start, step=0.05)
        hit, lasting = self.check("rainbow", start + 0.2)
        self.assertEqual(hit, "rainbow burst")
        self.assertAlmostEqual(lasting, start + 0.2 - 100.0)

    def test_a_set_without_rainbow_ends_it_on_the_next_check(self):
        self.publish(["rainbow"] * 3, start=100.0)
        self.assertEqual(self.check("rainbow", 101.0)[0], "rainbow start")
        self.publish(["plain"] * 3, start=102.0)
        self.assertEqual(self.check("plain", 103.0), (None, 0.0))
        self.assertIsNone(self.catcher._rainbow_since)

    def test_a_partly_rainbow_set_ends_the_time_but_still_hits(self):
        for mixed in (["rainbow", "rainbow", "plain"], ["plain", "rainbow", "rainbow"],
                      ["rainbow", "plain", "rainbow"], ["rainbow", "plain", "plain"],
                      ["plain", "rainbow", "plain"]):
            with self.subTest(mixed=mixed):
                self.publish(["rainbow"] * 3, start=100.0)
                self.assertEqual(self.check("rainbow", 101.0), ("rainbow start", 1.0))
                self.publish(mixed, start=102.0)
                self.assertEqual(self.check(mixed[-1], 103.0), ("rainbow burst", 0.0))
                self.assertIsNone(self.catcher._rainbow_since)

    def test_few_off_mine_or_slow_frames_leave_the_rainbow_state_unchanged(self):
        self.publish(["rainbow"] * 3, start=100.0)
        self.assertEqual(self.check("rainbow", 101.0)[0], "rainbow start")
        # Fewer than three frames.
        with patch.object(self.frames, "_recent", collections.deque(
                [make_frame("rainbow", ts=102.0)], maxlen=3)):
            self.assertEqual(self.check("rainbow", 103.0), (None, 3.0))
        # One off-mine frame.
        self.publish(["rainbow", "rainbow", "rainbow"], start=104.0, on_mine=False)
        self.assertEqual(self.check("rainbow", 105.0), (None, 5.0))
        # More than three seconds between the first and last frame.
        self.publish(["rainbow"] * 3, start=110.0, step=2.0)
        self.assertEqual(self.check("rainbow", 115.0), (None, 15.0))
        self.assertIsNotNone(self.catcher._rainbow_since)

if __name__ == "__main__":
    unittest.main()


class TapWhileLitTest(unittest.TestCase):
    """Owner 2026-12-12: the Upgrade Pickaxe Buy (instead of Buy All) taps only
    while the button is lit, and only until it goes dark."""

    def run_step(self, looks):
        import numpy as np
        from features import workflows
        lit = np.zeros((1600, 900, 3), np.uint8); lit[375:425, 702:802] = (55, 45, 170)
        dark = np.zeros((1600, 900, 3), np.uint8); dark[375:425, 702:802] = (25, 20, 82)
        frames = iter([lit if x else dark for x in looks])
        taps = []
        with mock.patch.object(workflows, "_wf_screen", side_effect=lambda force=False, color=False: next(frames, dark) if color else next(frames, dark)[..., 0]), \
                mock.patch.object(workflows, "_step_tap", side_effect=lambda i, x, y, **k: taps.append((x, y)) or True), \
                mock.patch.object(workflows, "_interruptible_sleep"), \
                mock.patch.object(workflows, "_cancelled", return_value=False):
            ok = workflows._step_tap_while_lit({"type": "tap_while_lit", "x": 752, "y": 400, "count": 5}, {})
        return ok, len(taps)

    def test_stops_when_dark(self):
        self.assertEqual(self.run_step([True, True, False]), (True, 2))
        self.assertEqual(self.run_step([False]), (True, 0))
        self.assertEqual(self.run_step([True] * 9), (True, 5))

    def test_reads_a_color_frame(self):
        """The workflow frame is gray by default; the step must ask for BGR."""
        import numpy as np
        from features import workflows
        lit = np.zeros((1600, 900, 3), np.uint8); lit[375:425, 702:802] = (55, 45, 170)
        asked = []

        def fake_get_screen(slot, max_age=5.0, force=False, color=False):
            asked.append(color)
            return (lit if color else lit[..., 0]), 900, 1600
        with mock.patch.object(workflows, "get_screen", side_effect=fake_get_screen), \
                mock.patch.object(workflows, "_step_tap", return_value=True), \
                mock.patch.object(workflows, "_interruptible_sleep"), \
                mock.patch.object(workflows, "_cancelled", return_value=False):
            ok = workflows._step_tap_while_lit({"type": "tap_while_lit", "x": 752, "y": 400, "count": 2}, {})
        self.assertTrue(ok)
        self.assertEqual(asked, [True, True])

    def test_gray_frame_stops_without_error(self):
        import numpy as np
        from features import workflows
        gray = np.zeros((1600, 900), np.uint8)
        with mock.patch.object(workflows, "_wf_screen", return_value=gray), \
                mock.patch.object(workflows, "_step_tap", return_value=True) as tap:
            ok = workflows._step_tap_while_lit({"type": "tap_while_lit", "x": 752, "y": 400}, {})
        self.assertTrue(ok)
        tap.assert_not_called()

    def test_real_frame_dark_pickaxe(self):
        import cv2
        from features import targets
        img = cv2.imread(str(Path(__file__).parent / "data/metrics/upgrades_pickaxe_55_171_gems_309.png"))
        self.assertFalse(targets.buy_lit(img, 752, 400))

    def test_craft_and_buy_uses_it(self):
        from config import config_workflows as cw
        text = repr(cw.WORKFLOWS["craft_and_buy"])
        self.assertNotIn("'x': 752, 'y': 400, 'jitter': 4, 'count': 20, 'count_interval_s': 0.15", text)
        self.assertEqual(text.count("'type': 'tap_while_lit'"), 2)


class AutofireStepTest(unittest.TestCase):
    """The workflow's auto-fire step runs one floor check and makes no suit
    decision of its own: `floors.manage_autofire` settles the suits of the
    decision it made."""

    def run_step(self, paused=False):
        from features import floors
        with mock.patch.object(workflows, "_game_io",
                               return_value=(lambda: None, lambda x, y: None, lambda s: None)), \
                mock.patch.object(workflows, "_log_step"), \
                mock.patch("features.beliefs.snapshot", return_value=None), \
                mock.patch.object(floors, "manage_autofire", return_value="unchanged") as manage, \
                mock.patch.object(floors, "prestige_runs", return_value=False), \
                mock.patch.object(state, "automation_paused", paused, create=True), \
                mock.patch("features.drone_suits.settle") as settle, \
                mock.patch.object(workflows, "queue_run") as queued:
            self.assertTrue(workflows._step_exp_autofire({}, {"name": "t", "steps": []}))
        return manage, settle, queued

    def test_before_prestige_forces_the_strategys_prestige_bomb(self):
        """Owner 2026-12-14: the prestige step names `before_prestige`; the
        step forces the strategy's bomb (pets: Plenty), none when it is off."""
        from types import SimpleNamespace
        from features import floors
        from features.policy import strategy
        for before, want in ((("plenty",), "plenty"), (("transmuter",), "transmuter"), ((), None)):
            with self.subTest(before=before):
                record = SimpleNamespace(buy=SimpleNamespace(before_prestige=before))
                with mock.patch.object(workflows, "_game_io",
                                       return_value=(lambda: None, lambda x, y: None, lambda s: None)), \
                        mock.patch.object(workflows, "_log_step"), \
                        mock.patch("features.beliefs.snapshot", return_value=None), \
                        mock.patch.object(strategy, "current", return_value=record), \
                        mock.patch.object(floors, "manage_autofire", return_value="unchanged") as manage, \
                        mock.patch.object(floors, "prestige_runs", return_value=True):
                    workflows._step_exp_autofire({"bomb": "before_prestige"}, {"name": "t", "steps": []})
                self.assertEqual(manage.call_args.kwargs["force"], want)

    def test_the_step_settles_no_suits_itself(self):
        """A second settle in the step had no floor, so a guessed floor no
        longer kept the suits, and two wants could restart the hold clock."""
        for paused in (False, True):
            with self.subTest(paused=paused):
                manage, settle, queued = self.run_step(paused=paused)
                manage.assert_called_once()
                self.assertIsNone(manage.call_args.kwargs["force"])
                settle.assert_not_called()
                queued.assert_not_called()

    def test_the_old_step_parameters_are_ignored(self):
        """A saved workflow may still carry the parameters of the bomb table
        that is gone; the step runs the same check with them."""
        from features import floors
        step = {"type": "exp_autofire", "exp_floor_tiers": "0:44,excess:38",
                "resource_bombs": True, "resource_min": "excess"}
        with mock.patch.object(workflows, "_game_io",
                               return_value=(lambda: None, lambda x, y: None, lambda s: None)), \
                mock.patch.object(workflows, "_log_step"), \
                mock.patch("features.beliefs.snapshot", return_value=None), \
                mock.patch.object(floors, "manage_autofire", return_value="unchanged") as manage:
            self.assertTrue(workflows._step_exp_autofire(step, {"name": "t", "steps": []}))
        manage.assert_called_once()
        self.assertEqual(manage.call_args.kwargs, {"force": None})
