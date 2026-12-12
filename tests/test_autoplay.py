"""Core-loop helpers added 2026-12-02: run tracking and prestige timing,
event ore slots on a live frame, and affordable-button detection."""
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

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests/data"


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

    def test_levelup_dates_from_its_first_reading(self):
        """2026-12-08 12:09: the median filter saw 125 one scan late."""
        self.feed([124, 124, 124, 125, 125], start=1000.0, step=60.0)
        self.assertEqual(run_tracker._run["best_level"], 125)
        self.assertEqual(run_tracker._run["last_levelup_ts"], 1180.0)   # the first 125, not 1240

    def test_manual_prestige_resets_the_floor_state(self):
        """2026-12-07 20:47: a manual prestige (level drop) left the previous
        run's deepest floor in floors, so the climb counted as done."""
        from features import floors
        floors._max_floor, floors._world1_done = 72, True
        with patch.object(run_tracker, "bot_log", lambda *a, **k: None):
            self.feed([50, 51, 52, 3, 53, 54])          # a misread: no reset
            self.assertEqual(floors._max_floor, 72)
            self.feed([120, 121, 122, 30, 45, 60], start=5000.0)
        self.assertIsNone(floors._max_floor)
        self.assertFalse(floors._world1_done)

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
            self.assertTrue(floors.pets_mode() is False)       # outside the patch: default mode

    def test_happybot_exp_gate_follows_floor_tiers(self):
        """Owner 2026-12-11: in happybot mode the Exp Bomb fires from HAPPYBOT_EXP_FLOOR (from
        HAPPYBOT_EXP_EXCESS_FLOOR in excess) instead of waiting for Exp Gain."""
        from features import econ, floors
        saved = floors._last_exp_count, floors._applied
        try:
            with patch.object(floors.s, "FLOOR_PRIORITY", "happybot", create=True), \
                    patch.object(floors.s, "HAPPYBOT_EXP_FLOOR", 30, create=True), \
                    patch.object(floors.s, "HAPPYBOT_EXP_EXCESS_FLOOR", 22, create=True), \
                    patch.object(floors, "excess", return_value=(1500, 100)), \
                    patch.object(econ, "exp_gain_ready", return_value=False):
                self.assertTrue(floors.pets_mode())
                self.assertEqual(floors.active_priority(), "progression")
                floors._applied = "veinmorph"
                floors._last_exp_count = 800
                self.assertFalse(floors.exp_gate_open(29))
                self.assertTrue(floors.exp_gate_open(30))
                self.assertTrue(floors.exp_gate_open(50))       # no floor cap: World 2 too
                floors._last_exp_count = 2500
                self.assertTrue(floors.exp_gate_open(22))
                self.assertFalse(floors.exp_gate_open(21))
                with patch.object(econ, "deepest_floor", return_value=0):
                    self.assertFalse(floors.exp_gate_open(None))    # no floor at all: keep (not applied)
                    floors._applied = "exp"
                    self.assertTrue(floors.exp_gate_open(None))     # no floor at all: keep (applied)
                    floors._applied = "veinmorph"
                with patch.object(econ, "deepest_floor", return_value=35):
                    floors._last_exp_count = 800
                    self.assertTrue(floors.exp_gate_open(None))     # guessed floor: the run's deepest decides
                    self.assertFalse(floors.exp_gate_open(29))      # a known shallow floor: not parked
                    with patch.object(floors, "buff_parked", return_value=True):
                        self.assertTrue(floors.exp_gate_open(29))   # star-buff park: the deepest decides
                floors._applied, floors._last_exp_count = "exp", 2500
                want = floors.econ_override("exp", False, None, True, lambda m: None, floor=25)
                self.assertEqual(want, "exp")
                floors._last_exp_count, floors._applied = 800, "transmuter"
                want = floors.econ_override("exp", False, None, True, lambda m: None, floor=25)
                self.assertNotEqual(want, "exp")                # below floor 30 with a normal stock
            with patch.object(floors.s, "FLOOR_PRIORITY", "pets", create=True), \
                    patch.object(econ, "exp_gain_ready", return_value=False):
                floors._last_exp_count = 2500
                self.assertFalse(floors.exp_gate_open(40))      # pets: the Exp Gain gate
        finally:
            floors._last_exp_count, floors._applied = saved

    def test_happybot_veinmorpher_on_every_vein_floor_below_excess(self):
        """Owner 2026-12-11: in happybot mode the Veinmorpher holds the slot whenever
        the Exp Bomb does not, on any floor from VEINMORPH_MIN_FLOOR (not only in excess)."""
        from features import floors
        with patch.object(floors, "excess", return_value=(1500, 100)), \
                patch.object(floors, "star_max_floor", return_value=60), \
                patch.object(floors.s, "VEINMORPH_MIN_FLOOR", 19, create=True), \
                patch.object(floors, "star_prefer", return_value=((54, 60), "deepest")):
            with patch.object(floors.s, "FLOOR_PRIORITY", "happybot", create=True):
                self.assertEqual(floors.vein_prefer(), (1, 10 ** 6))
                self.assertTrue(floors.veinmorph_wanted(25, applied="transmuter", count=500))
                self.assertFalse(floors.veinmorph_wanted(15, applied="transmuter", count=500))   # min floor
                self.assertFalse(floors.veinmorph_wanted(61, applied="transmuter", count=2000))  # STAR_MAX_FLOOR
            with patch.object(floors.s, "FLOOR_PRIORITY", "pets", create=True):
                self.assertFalse(floors.veinmorph_wanted(25, applied="transmuter", count=500))   # star preference only

    def test_prestige_level_watcher_hits_at_the_mode_level(self):
        """Owner 2026-12-11: the passive level read on stream frames queues
        auto_prestige once the mode's prestige level is reached (after min run).
        Since phase 0 a hit also needs the prestige interlock (auto_prestige
        on): the watcher must never start a prestige by itself."""
        from features import detect_level, floors
        snap = {"best_level": 137, "run_s": 700.0}
        with patch.object(detect_level, "parse_level", return_value=(137, "")), \
                patch.object(run_tracker, "note_level") as noted, \
                patch.object(run_tracker, "snapshot", side_effect=lambda: dict(snap)), \
                patch.object(floors.s, "HAPPYBOT_PRESTIGE_LEVEL", 137, create=True), \
                patch.object(floors.state, "workflows", {"auto_prestige": {"enabled": True}}, create=True):
            with patch.object(floors.s, "FLOOR_PRIORITY", "happybot", create=True):
                self.assertIn("137", detect_level.prestige_level_detect(np.zeros((1600, 900), np.uint8)))
                noted.assert_called()
                snap["run_s"] = 300.0
                self.assertIsNone(detect_level.prestige_level_detect(np.zeros((1600, 900), np.uint8)))
                snap.update(run_s=700.0, best_level=136)
                self.assertIsNone(detect_level.prestige_level_detect(np.zeros((1600, 900), np.uint8)))
            snap["best_level"] = 200
            with patch.object(floors.s, "FLOOR_PRIORITY", "progression", create=True):
                self.assertIsNone(detect_level.prestige_level_detect(np.zeros((1600, 900), np.uint8)))

    def test_prestige_level_watcher_silent_while_auto_prestige_is_off(self):
        """Phase 0 (inv. 5.7): off means no hit, even in happybot above the
        mode's prestige level after the minimum run."""
        from features import detect_level, floors
        with patch.object(detect_level, "parse_level", return_value=(200, "")), \
                patch.object(run_tracker, "note_level"), \
                patch.object(run_tracker, "snapshot", return_value={"best_level": 200, "run_s": 900.0}), \
                patch.object(floors.s, "HAPPYBOT_PRESTIGE_LEVEL", 137, create=True), \
                patch.object(floors.s, "FLOOR_PRIORITY", "happybot", create=True), \
                patch.object(floors.state, "workflows", {"auto_prestige": {"enabled": False}}, create=True):
            self.assertIsNone(detect_level.prestige_level_detect(np.zeros((1600, 900), np.uint8)))

    def test_exp_slot_read_on_a_yellow_floor(self):
        """2026-12-11: the old Exp slot template scored 0.68 on a yellow floor (its left edge
        holds the background it was cut on); the icon-interior variant reads it."""
        from features import floors
        img = cv2.imread(str(Path(__file__).parent / "data" / "bombs" / "autofire_slot_exp_yellow_floor.png"))
        self.assertEqual(floors.slot_bomb(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)), "exp")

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
            state.workflows_waiting_urgent = frozenset({"grainbow_fire"})   # queued during the first hold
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
        self.assertTrue(any("urgent workflow(s) waiting ['grainbow_fire']" in line for line in lines))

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
                    mock.patch.object(workflows.s, "BOMB_EXCESS", 1050, create=True):
                ok, _ = workflows._eval_condition({"kind": "bomb_count_gt", "bomb": "basic"}, {}, True, "false")
                self.assertTrue(ok)                                     # 1327 > 1050
                ok, _ = workflows._eval_condition({"kind": "bomb_count_gt", "bomb": "basic", "value": 2000},
                                                  {}, True, "false")
                self.assertFalse(ok)
            # value "excess" (Chain, owner 2026-12-06): BOMB_EXCESS even with the clearing switch off
            with mock.patch.object(workflows.s, "BOMB_EXCESS_CLEAR", False, create=True):
                for excess, want in ((1050, True), (1500, False)):
                    with mock.patch.object(workflows.s, "BOMB_EXCESS", excess, create=True):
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
        # owner 2026-12-12: all[upgrades_buy_on, not target_collecting]
        gate = [st for st in steps if st["type"] == "if"
                and {"kind": "upgrades_buy_on"} in st["branches"][0]["condition"].get("conditions", [])]
        self.assertEqual(len(gate), 1)
        inner = str(gate[0]["branches"][0]["steps"])
        self.assertIn("buy_all_tpl", inner)
        self.assertIn("upgrades_tpl", inner)
        self.assertNotIn("buy_all_tpl", str([st for st in steps if st is not gate[0]]))
        self.assertIn("craft_all_tpl", str(steps))

    def test_condition_follows_the_setting(self):
        for value in (True, False):
            with patch.object(workflows.s, "CRAFT_BUY_UPGRADES", value, create=True):
                self.assertEqual(workflows._cond_upgrades_buy({}, "upgrades_buy_on", None)[0], value)
                self.assertEqual(workflows._cond_upgrades_buy({}, "upgrades_buy_off", None)[0], not value)

class BuyRowsTest(unittest.TestCase):
    """Contracts page frames from 2026-12-03 (Buy 1 mode unless noted)."""
    C = "menu/this_prestige/contracts/"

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
        with patch.object(state, "workflows_master_enabled", True, create=True), \
                patch.object(state, "workflows_running", "craft_and_buy", create=True), \
                patch.object(workflows, "_manual_queue", []) as queue, \
                patch.object(workflows, "_triggers", {}) as triggers, \
                patch.object(workflows, "_log", lambda *a, **k: None):
            self.assertTrue(workflows.queue_run("bomb_spend_cherry"))
            self.assertTrue(workflows.queue_run("bomb_spend_cherry"))         # coalesced
            self.assertFalse(workflows.queue_run("no_such_workflow"))
            self.assertEqual(list(triggers), ["bomb_spend_cherry"])
            self.assertEqual(queue, [])                                        # dashboard clicks only

    def test_busy_feature_run_is_retried(self):
        with patch.object(state, "workflows_master_enabled", True, create=True), \
                patch.object(workflows, "_manual_queue", []) as queue, \
                patch.object(workflows, "_triggers", {}) as pending, \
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
            workflows._trigger_result("craft_and_buy", "busy")           # dashboard click: untouched
            self.assertEqual((queue, pending), ([], {}))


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
        from features import floors
        img = cv2.imread(str(DATA / "floors/floor_panel_world1_signs_3_9_22.png"))
        self.assertEqual(floors.sign_floors(img), [3, 9, 22])
        self.assertEqual(floors.floor_button(22), (691, 701))
        self.assertIsNone(floors.panel_deepest(img))  # World 1 tab; the current floor is on World 2
        deepest = cv2.imread(str(DATA / "floors/floor_panel_world2_current_44.png"))
        self.assertTrue(floors.panel_deepest(deepest))  # floor 44 green, last floor of the last open world


    def test_deepest_floor_from_the_hud_arrows(self):
        from features import floors
        deep = cv2.imread(str(DATA / "floors/mine_deepest_floor.png"), cv2.IMREAD_GRAYSCALE)
        upper = cv2.imread(str(DATA / "floors/mine_floor_not_deepest.png"), cv2.IMREAD_GRAYSCALE)
        self.assertTrue(floors.on_mine(deep) and floors.on_mine(upper))
        self.assertTrue(floors.deepest_floor(deep))
        self.assertFalse(floors.deepest_floor(upper))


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
        from features import floors
        self.assertEqual(floors.panel_max_floor(cv2.imread(str(DATA / "floors/floor_panel_world1_floors_1_17.png"))), 17)
        self.assertEqual(floors.panel_max_floor(cv2.imread(str(DATA / "floors/floor_panel_world2_current_44.png"))), 44)
        self.assertEqual(floors.panel_max_floor(cv2.imread(str(DATA / "floors/floor_panel_world1_signs_3_9_22.png"))), 42)

    def test_wanted_bomb_by_floor_and_stock(self):
        from features import floors
        floors.reset_after_prestige()
        floors._last_exp_count = None
        try:
            self.assertIsNone(floors.wanted_bomb())                                   # nothing known
            self.assertEqual(floors.wanted_bomb(floor=30, exp_count=100), "early")    # < 300: from 38
            self.assertEqual(floors.wanted_bomb(floor=38, exp_count=100), "exp")
            self.assertEqual(floors.wanted_bomb(floor=29, exp_count=350), "exp")      # >= 300: from 19
            self.assertEqual(floors.wanted_bomb(floor=9, exp_count=950), "early")     # below the excess count
            self.assertEqual(floors.wanted_bomb(floor=9, exp_count=1060), "exp")      # >= BOMB_EXCESS: anywhere
            floors._applied = "exp"
            self.assertEqual(floors.wanted_bomb(floor=9, exp_count=960), "exp")       # until excess - range
            self.assertEqual(floors.wanted_bomb(floor=9, exp_count=940), "early")
            self.assertEqual(floors.wanted_bomb(floor=19, exp_count=940), "exp")      # the 300 tier (floor 19)
            floors._applied = None
            self.assertEqual(floors.parse_tiers("0:38, excess:1"), [(0, 38), ("excess", 1)])
            self.assertEqual(floors.wanted_bomb(floor=40, exp_count=30), "early")     # below EXP_START_MIN
            floors._applied = "exp"
            self.assertEqual(floors.wanted_bomb(floor=40, exp_count=5), "exp")        # once on: down to 0
            self.assertEqual(floors.wanted_bomb(floor=40, exp_count=0), "early")
            floors._applied = None
            floors._last_early.update(plenty=1100, transmuter=900)                  # deep run: resources first
            with mock.patch.object(floors.s, "BOMB_EXCESS", 1050), mock.patch.object(floors.s, "BOMB_EXCESS_RANGE", 100):
                self.assertEqual(floors.wanted_bomb(floor=59, exp_count=1300, resource_min="excess"), "exp")
                self.assertEqual(floors.wanted_bomb(floor=59, exp_count=1300, resource_min="excess",
                                                    prefer_resources=True), "early")
                floors._last_early.update(plenty=800, transmuter=700)
                self.assertEqual(floors.wanted_bomb(floor=59, exp_count=1300, resource_min="excess",
                                                    prefer_resources=True), "exp")    # no excess: Exp
            floors._last_early.clear()
            floors._world1_done = True
            with mock.patch.object(floors.state, "workflows", {"auto_prestige": {"enabled": False}}, create=True):
                self.assertTrue(floors.deep_run())
            with mock.patch.object(floors.state, "workflows", {"auto_prestige": {"enabled": True}}, create=True):
                self.assertFalse(floors.deep_run())
            floors._world1_done = False
            floors._max_floor = 60
            with mock.patch("features.detect_floor.known_floor", return_value=12):
                self.assertEqual(floors.current_floor(), 12)                          # the miner's floor
            with mock.patch("features.detect_floor.known_floor", return_value=None):
                self.assertEqual(floors.current_floor(), 60)
            self.assertEqual(floors.wanted_bomb(floor=38, exp_count=0), "early")      # nothing to fire
            self.assertEqual(floors.wanted_bomb(floor=29, exp_count=200, parked=True), "off")
            floors._applied = "exp"
            self.assertEqual(floors.wanted_bomb(floor=29, exp_count=150, parked=True), "exp")  # hysteresis
            self.assertEqual(floors.wanted_bomb(floor=29, exp_count=90, parked=True), "off")
            self.assertEqual(floors.parse_tiers("900:1, 0:40"), [(0, 40), (900, 1)])
            floors._applied = None
            self.assertEqual(floors.wanted_bomb(floor=30, exp_count=100, resource_bombs=False), "off")
            self.assertEqual(floors.wanted_bomb(floor=38, exp_count=100, resource_bombs=False), "exp")
            floors._applied = "plenty"
            self.assertEqual(floors.wanted_bomb(resource_bombs=False), "off")             # unknown floor
            # resource_min (owner 2026-12-04): from 700 charges, off 100 below, never while saving
            floors._applied = None
            floors._last_early.clear()
            self.assertEqual(floors.wanted_bomb(floor=30, exp_count=0, resource_min=700), "off")   # unread
            floors._last_early.update(plenty=690, transmuter=650)
            self.assertEqual(floors.wanted_bomb(floor=30, exp_count=0, resource_min=700), "off")
            floors._last_early["plenty"] = 720
            self.assertEqual(floors.wanted_bomb(floor=30, exp_count=0, resource_min=700), "early")
            self.assertEqual(floors.wanted_bomb(floor=30, exp_count=0, resource_min=700,
                                                saving="target X armed"), "off")
            self.assertEqual(floors.wanted_bomb(floor=30, exp_count=0, resource_min=700,
                                                saving="saving for Gild"), "early")  # queued: bank is full
            self.assertEqual(floors.wanted_bomb(floor=30, exp_count=0, saving="saving for Gild"), "off")
            floors._applied = "plenty"
            floors._last_early["plenty"] = 640                                       # hysteresis
            self.assertEqual(floors.wanted_bomb(floor=30, exp_count=0, resource_min=700), "early")
            floors._last_early["plenty"] = 590
            self.assertEqual(floors.wanted_bomb(floor=30, exp_count=0, resource_min=700), "off")
            floors._applied = None                                              # "excess" = settings
            with mock.patch.object(floors.s, "BOMB_EXCESS", 1050), mock.patch.object(floors.s, "BOMB_EXCESS_RANGE", 100):
                floors._last_early["plenty"] = 1040
                self.assertEqual(floors.wanted_bomb(floor=30, exp_count=0, resource_min="excess"), "off")
                floors._last_early["plenty"] = 1055
                self.assertEqual(floors.wanted_bomb(floor=30, exp_count=0, resource_min="excess"), "early")
                floors._applied = "plenty"
                floors._last_early["plenty"] = 951
                self.assertEqual(floors.wanted_bomb(floor=30, exp_count=0, resource_min="excess"), "early")
                floors._last_early["plenty"] = 949
                self.assertEqual(floors.wanted_bomb(floor=30, exp_count=0, resource_min="excess"), "off")
            floors._last_early.clear()
        finally:
            floors.reset_after_prestige()

    def test_delve_keeps_resource_bombs(self):
        """Contracts: Deep Delve on: Plenty/Transmuter while either has charges, before Exp."""
        from features import floors
        floors.reset_after_prestige()
        on = {"contracts_delve": {"enabled": True}}
        try:
            floors._last_early.update(plenty=1100, transmuter=200)
            self.assertEqual(floors.wanted_bomb(floor=59, exp_count=1300, resource_min="excess"), "exp")
            with mock.patch.object(floors.state, "workflows", on, create=True), \
                    mock.patch.object(floors.s, "BOMB_EXCESS", 1050), mock.patch.object(floors.s, "BOMB_EXCESS_RANGE", 100):
                self.assertTrue(floors.delve_on())
                floors._last_early["plenty"] = 960
                self.assertTrue(floors.delve_on())                                   # down to excess - range
                floors._last_early["plenty"] = 940
                self.assertFalse(floors.delve_on())
                floors._last_early["plenty"] = 1000
                self.assertFalse(floors.delve_on())                                  # back only from the excess
                floors._last_early["plenty"] = 1100
                self.assertTrue(floors.delve_on())
                self.assertEqual(floors.wanted_bomb(floor=59, exp_count=1300, resource_min="excess",
                                                    prefer_resources=floors.delve_on()), "early")
                self.assertEqual(floors.wanted_bomb(floor=59, exp_count=1300, resource_min="excess",
                                                    saving="saving for Beach", prefer_resources=True), "early")
                self.assertEqual(floors.wanted_bomb(floor=59, exp_count=0, resource_min="excess",
                                                    saving="target Gild armed"), "off")
                self.assertEqual(floors.wanted_bomb(floor=59, exp_count=0, parked=True,
                                                    resource_min="excess"), "off")
                floors._last_early.update(plenty=0, transmuter=0)
                self.assertEqual(floors.wanted_bomb(floor=59, exp_count=1300, resource_min="excess",
                                                    prefer_resources=True), "exp")     # both empty
        finally:
            floors.reset_after_prestige()
            floors._last_early.clear(); floors._delve_live = False

    def test_slot_templates(self):
        from features import floors
        for fixture, want in (("autofire_on_plenty", "plenty"), ("autofire_on_exp_spark", "exp"),
                              ("autofire_on_mega", "mega"), ("autofire_on_infinity", "infinity"),
                              ("autofire_on_founders", "founders")):
            gray = cv2.imread(str(DATA / f"floors/{fixture}.png"), cv2.IMREAD_GRAYSCALE)
            self.assertEqual(floors.slot_bomb(gray), want, fixture)   # Exp scores 0.78 on Mega: best wins
            self.assertTrue(floors._found(gray, floors.AF_STOP, floors.AF_ROI, 0.85)["found"])

    def test_autofire_state_is_read_from_the_screen(self):
        """Auto-fire switched to another bomb by hand: the remembered bomb is dropped and re-applied."""
        from features import floors
        img = cv2.imread(str(DATA / "floors/autofire_on_founders.png"))
        floors.reset_after_prestige()
        floors._applied = "mega"
        floors._world1_done = True   # no floor panel read
        logs = []
        try:
            with mock.patch.object(floors, "current_floor", return_value=64), \
                    mock.patch("features.detect_floor.known_floor", return_value=64), \
                    mock.patch.object(floors, "wanted_bomb", return_value="destruct"), \
                    mock.patch.object(floors, "pick_destruct", return_value="mega"), \
                    mock.patch("features.drone_pause.fix_toggles"), \
                    mock.patch("features.drone_pause.set_mode"), \
                    mock.patch.object(floors, "_bomb_count", return_value=None), \
                    mock.patch.object(floors.state, "star_floor_active", False, create=True), \
                    mock.patch.object(floors.state, "target_floor", None, create=True):
                taps = []
                floors.manage_autofire(lambda: img, lambda x, y: taps.append((x, y)), lambda s: None,
                                       logs.append)
            self.assertTrue(any("shows founders, expected mega" in m for m in logs), logs)
            self.assertIn(floors.AF_BOMBS["mega"], taps)
        finally:
            floors.reset_after_prestige()

    def test_closed_bomb_panel_is_opened_to_read(self):
        """2026-12-08 12:42: a closed panel after a restart left auto-fire unmanaged for a run."""
        from features import floors
        img = np.zeros((1600, 900, 3), np.uint8)
        floors.reset_after_prestige()
        floors._world1_done = True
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
                    mock.patch.object(floors, "_manage_drone_mode"), \
                    mock.patch.object(floors, "vein_count", return_value=None), \
                    mock.patch.object(floors, "slot_bomb", return_value="off"), \
                    mock.patch.object(floors, "_bomb_count", return_value=900), \
                    mock.patch("features.metrics.record"), \
                    mock.patch.object(floors.state, "star_floor_active", False, create=True), \
                    mock.patch.object(floors.state, "target_floor", None, create=True):
                floors.manage_autofire(lambda: img, tap, lambda s: None, logs.append)
            self.assertIn((816, 1302), taps)
            self.assertTrue(any("opened to read the counts" in m for m in logs), logs)
            self.assertEqual(floors._last_exp_count, 900)
        finally:
            floors.reset_after_prestige()

    def test_guessed_deep_floor_changes_nothing(self):
        """A guessed floor of 60+ (deepest reached; the banner unread) keeps the applied bomb and Chain."""
        from features import floors
        img = cv2.imread(str(DATA / "floors/autofire_on_founders.png"))
        floors.reset_after_prestige()
        floors._world1_done = True
        try:
            for exact, want_chain, want_right in ((None, None, None), (64, "running", "running")):
                floors._applied = "exp"     # e.g. Exp firing before an unseen jump
                with mock.patch.object(floors, "current_floor", return_value=64), \
                        mock.patch("features.detect_floor.known_floor", return_value=exact), \
                        mock.patch.object(floors, "pick_destruct", return_value="mega"), \
                        mock.patch("features.drone_pause.fix_toggles") as toggles, \
                        mock.patch("features.drone_pause.set_mode"), \
                        mock.patch("features.drone_suits.settle", return_value={"status": "switched", "want": None, "hold_s": 0.0, "fails": 0, "why": ""}), \
                        mock.patch.object(floors, "_bomb_count", return_value=None), \
                        mock.patch.object(floors.state, "star_floor_active", False, create=True), \
                        mock.patch.object(floors.state, "target_floor", None, create=True):
                    taps = []
                    floors.manage_autofire(lambda: img, lambda x, y: taps.append((x, y)), lambda s: None,
                                           lambda m: None)
                self.assertEqual(toggles.call_args.kwargs["want"],
                                 {"chain": want_chain, "right": want_right, "cherry": "paused"}, exact)
                if exact is None:
                    self.assertEqual(taps, [])            # the slot (Founders) stays, no re-apply
                    self.assertEqual(floors._applied, "founders")
                else:
                    self.assertIn(floors.AF_BOMBS["mega"], taps)
        finally:
            floors.reset_after_prestige()

    def test_chain_stays_running_while_upgrade_buying_is_off(self):
        """Owner decision f: Chain runs by default, and the old
        CRAFT_BUY_UPGRADES coupling only survives in the legacy helper. The
        table runs Chain on an exact shallow floor either way and leaves a
        guessed floor as the game has it (guard 2)."""
        from features import floors
        img = cv2.imread(str(DATA / "floors/autofire_on_founders.png"))
        floors.reset_after_prestige()
        floors._world1_done = True
        try:
            for buy, exact, want_chain, want_right in ((True, 20, "running", "paused"),
                                                       (False, 20, "running", "paused"),
                                                       (False, None, None, None),
                                                       (True, None, None, None)):
                with mock.patch.object(floors.s, "CRAFT_BUY_UPGRADES", buy, create=True), \
                        mock.patch.object(floors, "current_floor", return_value=20), \
                        mock.patch("features.detect_floor.known_floor", return_value=exact), \
                        mock.patch.object(floors, "grainbow_hunting", return_value=False), \
                        mock.patch("features.drone_pause.fix_toggles") as toggles, \
                        mock.patch("features.drone_pause.set_mode"), \
                        mock.patch("features.drone_suits.settle", return_value={"status": "switched", "want": None, "hold_s": 0.0, "fails": 0, "why": ""}), \
                        mock.patch.object(floors, "_bomb_count", return_value=None), \
                        mock.patch.object(floors.state, "star_floor_active", False, create=True), \
                        mock.patch.object(floors.state, "target_floor", None, create=True):
                    self.assertEqual(floors.chain_kept_running(), not buy)
                    floors.manage_autofire(lambda: img, lambda x, y: None, lambda s: None, lambda m: None)
                self.assertEqual(toggles.call_args.kwargs["want"],
                                 {"chain": want_chain, "right": want_right, "cherry": "paused"},
                                 (buy, exact))
        finally:
            floors.reset_after_prestige()

    def test_the_suit_protocol_is_shadow_only_until_suit_protocol_actuate(self):
        """Phase 4d: SUIT_PROTOCOL_ACTUATE (Tuning) is off by default, so settle
        runs in shadow (status journaled, no menu) while the interim acts; on,
        the pair goes out. The decision and the comparison fields are journaled
        either way."""
        from features import floors
        img = cv2.imread(str(DATA / "floors/autofire_on_founders.png"))
        floors.reset_after_prestige()
        floors._world1_done = True
        try:
            for actuate in (False, True):
                with mock.patch.object(floors, "current_floor", return_value=20), \
                        mock.patch("features.detect_floor.known_floor", return_value=20), \
                        mock.patch.object(floors, "grainbow_hunting", return_value=False), \
                        mock.patch("features.drone_pause.fix_toggles"), \
                        mock.patch("features.drone_pause.set_mode"), \
                        mock.patch.object(floors, "pick_destruct", return_value="founders"), \
                        mock.patch.object(floors.s, "SUIT_PROTOCOL_ACTUATE", actuate, create=True), \
                        mock.patch("features.policy.drones.suit",
                                   return_value=(("void", "starburst"), False, "veinmorph_in_use")), \
                        mock.patch("features.drone_suits.settle",
                                   return_value={"status": "switched", "want": ("void", "starburst"),
                                                 "hold_s": 0.0, "fails": 0, "why": ""}) as settle, \
                        mock.patch.object(floors, "_bomb_count", return_value=None), \
                        mock.patch.object(floors.state, "star_floor_active", False, create=True), \
                        mock.patch.object(floors.state, "target_floor", None, create=True):
                    floors.manage_autofire(lambda: img, lambda x, y: None, lambda s: None,
                                           lambda m: None)
                self.assertEqual(floors.last_trace["suit_table"], ("void", "starburst"), actuate)
                self.assertEqual(floors.last_trace["suit_actuate"], actuate)
                # The live interim's pair for the bomb in the slot is journaled
                # beside the protocol's (Founders is not a pair -> None).
                self.assertIsNone(floors.last_trace["suit_interim"])
                self.assertFalse(floors.last_trace["suit_switch"])   # SUIT_SWITCH default
                settle.assert_called_once()                 # shadow or acting: journaled either way
                self.assertEqual(settle.call_args.args[4], ("void", "starburst"))
                self.assertEqual(floors.last_trace["suit_status"], "switched")
        finally:
            floors.reset_after_prestige()

    def test_a_swap_that_left_the_menu_open_stops_the_floor_check(self):
        """CodeRabbit F4 on PR #13: a failed visit that did not get back to the
        mine must stop the floor check before any panel read or auto-fire tap."""
        from features import floors
        img = cv2.imread(str(DATA / "floors/autofire_on_founders.png"))
        floors.reset_after_prestige()
        floors._world1_done = True
        taps = []
        try:
            with mock.patch.object(floors, "current_floor", return_value=20), \
                    mock.patch("features.detect_floor.known_floor", return_value=20), \
                    mock.patch.object(floors, "grainbow_hunting", return_value=False), \
                    mock.patch("features.drone_pause.fix_toggles"), \
                    mock.patch("features.drone_pause.set_mode"), \
                    mock.patch.object(floors.s, "SUIT_PROTOCOL_ACTUATE", True, create=True), \
                    mock.patch("features.policy.drones.suit",
                               return_value=(("void", "starburst"), False, "veinmorph_in_use")), \
                    mock.patch("features.drone_suits.settle",
                               return_value={"status": "failed", "want": ("void", "starburst"),
                                             "hold_s": 0.0, "fails": 1,
                                             "why": "void did not equip; not back on the mine (menu)"}), \
                    mock.patch.object(floors, "_bomb_count", return_value=None), \
                    mock.patch.object(floors.state, "star_floor_active", False, create=True), \
                    mock.patch.object(floors.state, "target_floor", None, create=True):
                result = floors.manage_autofire(lambda: img, lambda x, y: taps.append((x, y)),
                                                lambda s: None, lambda m: None)
            self.assertEqual(result, "suit swap left the mine")
            self.assertEqual(taps, [])                 # no auto-fire taps on a menu
        finally:
            floors.reset_after_prestige()

    def test_a_forced_step_blocks_the_suit_swap(self):
        """CodeRabbit F6 on PR #13: a forced bomb (the prestige's Transmuter)
        blocks settlement even in a strategy that never prestiges."""
        from features import floors
        img = cv2.imread(str(DATA / "floors/autofire_on_founders.png"))
        floors.reset_after_prestige()
        floors._world1_done = True
        try:
            with mock.patch.object(floors, "current_floor", return_value=20), \
                    mock.patch("features.detect_floor.known_floor", return_value=20), \
                    mock.patch.object(floors, "grainbow_hunting", return_value=False), \
                    mock.patch.object(floors, "prestige_runs", return_value=False), \
                    mock.patch("features.drone_pause.fix_toggles"), \
                    mock.patch("features.drone_pause.set_mode"), \
                    mock.patch.object(floors.s, "SUIT_PROTOCOL_ACTUATE", True, create=True), \
                    mock.patch("features.policy.drones.suit",
                               return_value=(("void", "starburst"), False, "veinmorph_in_use")), \
                    mock.patch("features.drone_suits.settle",
                               return_value={"status": "blocked (prestige)", "want": ("void", "starburst"),
                                             "hold_s": 0.0, "fails": 0, "why": ""}) as settle, \
                    mock.patch.object(floors, "_bomb_count", return_value=None), \
                    mock.patch.object(floors.state, "star_floor_active", False, create=True), \
                    mock.patch.object(floors.state, "target_floor", None, create=True):
                floors.manage_autofire(lambda: img, lambda x, y: None, lambda s: None, lambda m: None,
                                       force="transmuter")
            self.assertEqual(settle.call_args.kwargs["blocked"], "prestige")
        finally:
            floors.reset_after_prestige()

    def test_guessed_floor_keeps_the_slot_not_the_memory(self):
        """2026-12-05 (arbiter finding): guessed floor, the slot shows Founders,
        memory says Exp: no taps, _applied follows the slot (legacy re-applied
        Exp from memory before)."""
        from features import floors
        img = cv2.imread(str(DATA / "floors/autofire_on_founders.png"))
        floors.reset_after_prestige()
        floors._world1_done = True
        floors._applied = "exp"
        floors._last_exp_count = 1200
        floors._last_destruct.update(mega=1000, infinity=10)
        logs = []
        try:
            with mock.patch.object(floors, "current_floor", return_value=64), \
                    mock.patch("features.detect_floor.known_floor", return_value=None), \
                    mock.patch("features.drone_pause.fix_toggles"), \
                    mock.patch("features.drone_pause.set_mode"), \
                    mock.patch("features.drone_suits.settle", return_value={"status": "switched", "want": None, "hold_s": 0.0, "fails": 0, "why": ""}), \
                    mock.patch.object(floors, "_bomb_count", return_value=None), \
                    mock.patch.object(floors.state, "star_floor_active", False, create=True), \
                    mock.patch.object(floors.state, "target_floor", None, create=True):
                taps = []
                result = floors.manage_autofire(lambda: img, lambda x, y: taps.append((x, y)), lambda s: None,
                                                logs.append)
            self.assertEqual(taps, [])
            self.assertEqual(result, "unchanged")
            self.assertEqual(floors._applied, "founders")
            self.assertTrue(any("shows founders, expected exp -> following the screen" in m for m in logs), logs)
        finally:
            floors.reset_after_prestige()
            floors._last_destruct.clear()
            floors._last_exp_count = None

    def test_restart_seeds_applied_from_the_slot(self):
        """After a restart (no memory) Mega on the slot: kept, not swapped for
        Infinity (more charges) - the hysteresis starts from the screen."""
        from features import floors
        img = cv2.imread(str(DATA / "floors/autofire_on_mega.png"))
        floors.reset_after_prestige()
        floors._world1_done = True
        counts = {"mega": 1332, "infinity": 1435}
        try:
            with mock.patch.object(floors, "current_floor", return_value=64), \
                    mock.patch("features.detect_floor.known_floor", return_value=64), \
                    mock.patch("features.drone_pause.fix_toggles"), \
                    mock.patch("features.drone_pause.set_mode"), \
                    mock.patch("features.drone_suits.settle", return_value={"status": "switched", "want": None, "hold_s": 0.0, "fails": 0, "why": ""}), \
                    mock.patch.object(floors, "_bomb_count", side_effect=lambda _i, n: counts.get(n)), \
                    mock.patch.object(floors.state, "star_floor_active", False, create=True), \
                    mock.patch.object(floors.state, "target_floor", None, create=True):
                taps = []
                result = floors.manage_autofire(lambda: img, lambda x, y: taps.append((x, y)), lambda s: None,
                                                lambda m: None)
            self.assertEqual((taps, result), ([], "unchanged"))
            self.assertEqual(floors._applied, "mega")
        finally:
            floors.reset_after_prestige()
            floors._last_destruct.clear()

    def test_star_floor_preference(self):
        """Owner 2026-12-04: star chasing picks the Virtual zone (19-24) first, else the deepest."""
        from features import floors
        self.assertEqual(floors.parse_range("19-24"), (19, 24))
        self.assertIsNone(floors.parse_range(""))
        self.assertEqual(floors.pick_sign([6, 8, 22, 30, 40], (19, 24)), 22)
        self.assertEqual(floors.pick_sign([6, 20, 24, 40], (19, 24)), 24)
        self.assertEqual(floors.pick_sign([6, 8, 28, 30, 40], (19, 24)), 40)
        self.assertEqual(floors.pick_sign([6, 22, 40]), 40)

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
        """Owner 2026-12-06: World 2 sign floors count (+42), Deepsea 43-48 first,
        the floor button is tapped on the World 2 tab."""
        import os
        from features import floors
        data = os.path.join(os.path.dirname(__file__), "data", "floors")
        w1 = cv2.imread(os.path.join(data, "floor_panel_world1_signs_3_9_22.png"))
        w2 = cv2.imread(os.path.join(data, "floor_panel_world2_current_44.png"))
        # paste floor 3's sign (left column, row 1) onto World 2 row 1 left: floor 45
        y3 = int(round(floors.FLOOR_ROW0_Y + floors.FLOOR_PITCH))
        x1, x2 = floors.SIGN_X[0]
        w2[y3 - 25:y3 + 25, x1:x2] = w1[y3 - 25:y3 + 25, x1:x2]
        self.assertEqual(floors.sign_floors(w2), [3])
        real = cv2.imread(os.path.join(data, "floor_panel_world2_signs_47_54_60.png"))  # live 2026-12-06 08:56
        self.assertEqual(floors.sign_floors(real), [5, 12, 18])   # + 42 = 47, 54, 60
        shown, taps = [w1], []

        def tap(x, y):
            taps.append((x, y))
            if (x, y) == floors.WORLD2_TAB:
                shown[0] = w2
            elif (x, y) == floors.WORLD1_TAB:
                shown[0] = w1
        floors.reset_after_prestige()
        with mock.patch.object(floors, "_found", return_value={"found": True}), \
                mock.patch.object(floors.s, "TEMP_DIR", Path(tempfile.mkdtemp()), create=True):
            for prefer, want in (((43, 48), 45), (None, 45), ((19, 24), 22)):
                floors._parked_floor = None
                taps.clear()
                result, target = floors._move_to_deepest_sign(lambda: shown[0], tap, lambda t: None,
                                                              lambda m: None, 1, "test", prefer=prefer)
                self.assertEqual(target, want, prefer)
                world_tab = floors.WORLD2_TAB if want > 42 else floors.WORLD1_TAB
                self.assertEqual(taps[-1], floors.floor_button(want - 42 * (want > 42)))
                last_tab = [t for t in taps if t in (floors.WORLD1_TAB, floors.WORLD2_TAB)][-1]
                self.assertEqual(last_tab, world_tab)
            # STAR_MAX_FLOOR (owner 2026-12-06): star floors past the cap are ignored
            with mock.patch.object(floors.s, "STAR_MAX_FLOOR", 44, create=True):
                floors._parked_floor = None
                _r, target = floors._move_to_deepest_sign(lambda: shown[0], tap, lambda t: None,
                                                          lambda m: None, 1, "test", prefer=None)
                self.assertEqual(target, 22)
        floors.reset_after_prestige()

    def test_star_prefer_zone_setting_overrides_the_step_and_a_vein_zone(self):
        """Owner 2026-12-05: STAR_PREFER_ZONE names the zone outright (Cloud 31-36)."""
        from features import floors, targets
        seen = []

        def manage(*a, **kw):
            seen.append(kw["prefer"])
            return "on a star floor"
        step = {"type": "star_floor", "mode": "always", "prefer_floors": "19-24"}
        with mock.patch.object(floors, "manage_star_floor", manage), \
                mock.patch.object(targets, "vein_prefer", return_value=(25, 30)), \
                mock.patch.object(targets, "vein_short_zone", return_value="Space"), \
                mock.patch.object(workflows, "_game_io", return_value=(None, None, None)), \
                mock.patch("features.catcher.rainbow_lasting", return_value=0.0):
            for zone, want in (("cloud", (31, 36)), ("auto", (25, 30))):
                with mock.patch.object(workflows.s, "STAR_PREFER_ZONE", zone, create=True):
                    workflows._step_star_floor(step, {})
                self.assertEqual(seen[-1], want, zone)
            # Owner 2026-12-12: auto with no target short of veins -> the deepest (was 19-24).
            with mock.patch.object(targets, "vein_prefer", return_value=None), \
                    mock.patch.object(workflows.s, "STAR_PREFER_ZONE", "auto", create=True):
                workflows._step_star_floor(step, {})
            self.assertIsNone(seen[-1])

    def test_destructive_bombs_from_floor_60(self):
        """Owner 2026-12-04: from BOMB_DESTRUCT_FLOOR Mega/Infinity (more charges), Founders when both < min."""
        from features import floors
        floors.reset_after_prestige()
        try:
            with mock.patch.object(floors.s, "BOMB_DESTRUCT_FLOOR", 60), mock.patch.object(floors.s, "BOMB_DESTRUCT_MIN", 50):
                self.assertEqual(floors.wanted_bomb(floor=60, exp_count=1300), "destruct")
                self.assertEqual(floors.wanted_bomb(floor=59, exp_count=1300), "exp")
                self.assertEqual(floors.wanted_bomb(floor=64, exp_count=0, parked=True), "off")
                floors._last_destruct.update(mega=1370, infinity=1380)
                self.assertEqual(floors.pick_destruct(), "infinity")
                floors._applied = "infinity"
                floors._last_destruct.update(mega=1380, infinity=60)
                self.assertEqual(floors.pick_destruct(), "infinity")          # stays until below the min
                floors._last_destruct["infinity"] = 40
                self.assertEqual(floors.pick_destruct(), "mega")
                floors._last_destruct.update(mega=30, infinity=40)
                self.assertEqual(floors.pick_destruct(), "founders")
                floors._applied = "founders"
                floors._last_destruct["mega"] = 100
                self.assertEqual(floors.pick_destruct(), "founders")           # back only from 3x the min
                floors._last_destruct["mega"] = 150
                self.assertEqual(floors.pick_destruct(), "mega")
                self.assertEqual(floors.wanted_bomb(), "destruct")              # floor unknown: keep it
        finally:
            floors.reset_after_prestige()
            floors._last_destruct.clear()

    def test_star_floor_conditions(self):
        state.star_floor_active = True
        try:
            self.assertEqual(workflows._eval_condition({"kind": "star_floor_active"}, {}, True, "false"), (True, False))
            self.assertEqual(workflows._eval_condition({"kind": "star_floor_inactive"}, {}, True, "false"), (False, False))
        finally:
            state.star_floor_active = False


class StarFloorModeTest(unittest.TestCase):
    """after_world1: clear World 1 first, then park on the deepest sign floor."""

    def setUp(self):
        from features import floors
        floors.reset_after_prestige()
        self.taps = []
        self.buff = True
        self.on_sign = False
        self.world2_open = False
        self.patches = [
            mock.patch.object(floors, "on_mine", return_value=True),
            mock.patch.object(floors, "on_star_floor", side_effect=lambda g: self.on_sign),
            mock.patch.object(floors, "_found", side_effect=self.found),
            mock.patch.object(floors, "sign_floors", return_value=[3, 9, 22]),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        from features import floors
        floors.reset_after_prestige()

    def found(self, gray, tpl, roi, thr):
        from features import floors
        if tpl == floors.STAR_BUFF:
            return {"found": self.buff}
        return {"found": tpl == floors.PANEL_TITLE}

    def run_once(self, mode="after_world1"):
        from features import floors
        img = np.zeros((1600, 900, 3), np.uint8)
        return floors.manage_star_floor(lambda: img, lambda x, y: self.taps.append((x, y)),
                                        lambda s: None, lambda m: None, mode=mode)

    def test_climb_parks_only_from_floor_19(self):
        from features import floors
        floors._max_floor = 17
        self.assertIn("no floor >= 19 reached yet", self.run_once())
        self.assertEqual(self.taps, [])                        # no panel visit
        self.on_sign = True                                    # passing star floor 9
        self.assertIn("no floor >= 19 reached yet", self.run_once())
        self.assertFalse(getattr(state, "star_floor_active", False))
        self.on_sign = False
        floors._max_floor = 25
        with mock.patch.object(floors, "sign_floors", return_value=[9]):
            self.assertIn("no star floor >= 19", self.run_once())
        self.taps.clear()
        self.assertIn("no star floor >= 19", self.run_once())   # same depth: no new look
        self.assertEqual(self.taps, [])
        floors._max_floor = 30
        with mock.patch.object(floors, "sign_floors", return_value=[9, 19, 29]):
            self.assertEqual(self.run_once(), "moved to floor 29")
        self.assertTrue(state.star_floor_active)
        self.assertFalse(floors.final_stretch())               # climb resumes after the buff

    def test_prestige_run_star_buff_parks_the_climb(self):
        """Owner 2026-12-08: in prestige runs the star generation buff parks the
        climb on the deepest star floor (>= 19) until it ends; without it the
        climb goes on."""
        from features import floors
        floors._max_floor = 30
        with mock.patch.object(state, "workflows", {"auto_prestige": {"enabled": True}}, create=True), \
                mock.patch.object(floors, "climb_floor", return_value=54), \
                mock.patch.object(floors, "sign_floors", return_value=[9, 19, 29]):
            self.buff = False
            self.assertEqual(self.run_once(), "climbing (prestige run)")
            self.assertEqual(self.taps, [])
            self.buff = True
            self.assertEqual(self.run_once(), "moved to floor 29")
            self.assertTrue(state.star_floor_active)
            self.assertFalse(floors.final_stretch())
            self.on_sign = True
            self.taps.clear()
            self.assertEqual(self.run_once(), "star buff: on a star floor")
            self.assertEqual(self.taps, [])
            self.buff = False
            self.assertIn("staying", self.run_once())              # one miss: a banner
            self.assertTrue(state.star_floor_active)
            self.assertEqual(self.run_once(), "climbing (prestige run)")   # second miss: ended
            self.assertFalse(state.star_floor_active)

    def test_happybot_parks_and_leaves_as_the_buff_ends(self):
        """Owner 2026-12-11: stars (and super stars) buy the star upgrades
        with pickaxe damage, so happybot parks for the buff too, and leaves
        the floor at once when it ends: the watcher's hit releases the park
        and wakes the floor Auto guard (no floor-manager round trip)."""
        from features import floors, floor_auto
        img = np.zeros((1600, 900, 3), np.uint8)
        floors._max_floor = 30
        with mock.patch.object(state, "workflows", {"auto_prestige": {"enabled": True}}, create=True), \
                mock.patch.object(floors, "climb_floor", return_value=54), \
                mock.patch.object(floors, "happybot_mode", return_value=True), \
                mock.patch.object(floors, "sign_floors", return_value=[9, 19, 29]), \
                mock.patch.object(floor_auto, "wake") as wake:
            self.buff = True
            self.assertEqual(self.run_once(), "moved to floor 29")
            self.assertTrue(state.star_floor_active)
            self.on_sign = True
            self.assertIsNone(floors.star_buff_end_detect(img, _now=100.0))
            self.buff = False
            for k in range(3):
                self.assertIsNone(floors.star_buff_end_detect(img, _now=101.0 + 0.4 * k))
            wake.assert_not_called()
            self.assertIn("star buff gone", floors.star_buff_end_detect(img, _now=102.5))
            self.assertFalse(state.star_floor_active)          # released by the watcher itself
            self.assertFalse(floors.buff_parked())
            wake.assert_called_once()
            self.assertEqual(self.run_once(), "climbing (prestige run)")   # the queued run: nothing left
            wake.assert_called_once()

    def test_floor_auto_wake_retries_with_fresh_frames(self):
        from features import floor_auto
        floor_auto._urgent_until = 0.0
        floor_auto._wake_evt.clear()
        floor_auto.wake()
        self.assertTrue(floor_auto._wake_evt.is_set())
        self.assertGreater(floor_auto._urgent_until, time.time())
        with mock.patch.object(floor_auto, "is_game_running", return_value=True), \
                mock.patch.object(floor_auto, "_blocked", return_value=""), \
                mock.patch.object(floor_auto, "get_cached_screen") as cached, \
                mock.patch.object(floor_auto, "get_screen", return_value=(None, 0, 0)):
            self.assertEqual(floor_auto.check_once(), "unknown (no frame)")
            cached.assert_not_called()                            # no frame from before the park
        floor_auto._urgent_until = 0.0
        floor_auto._wake_evt.clear()

    def test_buff_end_watcher_leaves_on_the_triggered_run(self):
        """Owner 2026-12-10: the buff end was noticed 1-2 min late (30 s floor
        manager, two misses). The star_buff_end watcher (Stars worker frames)
        counts misses while parked for the buff and queues the floor manager,
        which then leaves at once."""
        from features import floors
        img = np.zeros((1600, 900, 3), np.uint8)
        floors._max_floor = 30
        self.assertIsNone(floors.star_buff_end_detect(img))      # not parked: no look
        with mock.patch.object(state, "workflows", {"auto_prestige": {"enabled": True}}, create=True), \
                mock.patch.object(floors, "climb_floor", return_value=54), \
                mock.patch.object(floors, "sign_floors", return_value=[9, 19, 29]):
            self.buff = True
            self.assertEqual(self.run_once(), "moved to floor 29")
            self.on_sign = True
            self.assertIsNone(floors.star_buff_end_detect(img, _now=100.0))
            self.buff = False
            # banner-length gaps are no hit: it takes 4 misses spanning 1.5 s on stream frames
            for k in range(3):
                self.assertIsNone(floors.star_buff_end_detect(img, _now=101.0 + 0.4 * k))
            self.assertIn("star buff gone", floors.star_buff_end_detect(img, _now=102.5))
            self.assertEqual(self.run_once(), "climbing (prestige run)")   # triggered run: ended at once
            self.assertFalse(state.star_floor_active)
            self.assertIsNone(floors.star_buff_end_detect(img))   # left: the watcher is idle again
        from features import star_catcher, watchers
        star_catcher._watchers_registered = False
        star_catcher.register_watchers()
        w = watchers.get("star_buff_end")
        self.assertEqual((w.trigger, w.priority, w.every_s, w.fast), ("floor_manager", "urgent", 0.0, True))

    def test_prestige_run_star_buff_beats_the_hold_then_returns(self):
        from features import floors, detect_floor
        floors._max_floor = 54
        with mock.patch.object(state, "workflows", {"auto_prestige": {"enabled": True}}, create=True), \
                mock.patch.object(floors, "climb_floor", return_value=54), \
                mock.patch.object(floors, "_open_panel", return_value=np.zeros((1600, 900, 3), np.uint8)), \
                mock.patch.object(floors, "sign_floors", return_value=[9, 22, 33]), \
                mock.patch.object(detect_floor, "known_floor", return_value=54):
            self.buff = False
            self.assertEqual(self.run_once(), "moved to floor 54")
            self.assertEqual(self.run_once(), "holding floor 54")
            self.buff = True
            self.assertEqual(self.run_once(), "moved to floor 33")
            self.assertTrue(state.star_floor_active)
            self.buff = False
            self.run_once()
            with mock.patch.object(detect_floor, "known_floor", return_value=33):
                self.assertEqual(self.run_once(), "moved to floor 54")   # buff over: back to the hold
            self.assertTrue(floors.final_stretch())
        state.star_floor_active = False

    def test_star_buff_template_on_real_frames(self):
        """2026-12-08 frames: the telescope "2x" buff row (0:21 left) and a frame without it."""
        from features import floors
        self.patches[2].stop()                                    # real _found
        try:
            for name, want in (("star_gen_buff_active.png", True), ("no_star_gen_buff.png", False)):
                gray = cv2.cvtColor(cv2.imread(str(DATA / "hud" / name)), cv2.COLOR_BGR2GRAY)
                self.assertEqual(floors.star_buff(gray), want, name)
        finally:
            self.patches[2].start()

    def test_prestige_run_holds_the_climb_floor(self):
        """Owner 2026-12-08: prestige runs hold the climb floor (48) instead of following stars."""
        from features import floors, detect_floor
        floors._max_floor = 48
        self.buff = False                                         # the star buff would park first
        wf = {"auto_prestige": {"enabled": True}}
        with mock.patch.object(state, "workflows", wf, create=True), \
                mock.patch.object(floors, "climb_floor", return_value=48), \
                mock.patch.object(floors, "_open_panel", return_value=np.zeros((1600, 900, 3), np.uint8)), \
                mock.patch.object(detect_floor, "known_floor", return_value=49):
            self.assertEqual(self.run_once(), "moved to floor 48")
            self.assertTrue(state.star_floor_active)
            self.assertIn(floors.floor_button(6), self.taps)          # World 2 tab, 6th floor = 48
            self.assertTrue(floors.final_stretch())
            with mock.patch.object(detect_floor, "known_floor", return_value=48):
                self.taps.clear()
                self.assertEqual(self.run_once(), "holding floor 48")
                self.assertEqual(self.taps, [])
        state.star_floor_active = False

    def test_prestige_run_final_stretch_waits_for_the_climb_floor(self):
        from features import floors
        floors._world1_done, floors._max_floor = True, 44
        with mock.patch.object(state, "workflows", {"auto_prestige": {"enabled": True}}, create=True), \
                mock.patch.object(floors, "climb_floor", return_value=48):
            self.assertFalse(floors.final_stretch())
        self.assertTrue(floors.final_stretch())                        # auto_prestige off: World 1 rule

    def test_after_world1_parks_for_the_rest_of_the_run(self):
        from features import floors
        img = np.zeros((1600, 900, 3), np.uint8)
        with mock.patch.object(floors, "panel_max_floor", return_value=42), \
                mock.patch("features.run_tracker.snapshot", return_value={"run_s": 1200.0}), \
                mock.patch("features.metrics.record") as rec:
            floors._read_max_floor(lambda: img, lambda x, y: None, lambda s: None)
        self.assertEqual(rec.call_args[0][0], "world1_reached_min")   # floor 42 reached is enough
        self.buff = False
        # owner 2026-12-05: progression climbs to STAR_CHASE_FROM_FLOOR (48), the first World 2 range
        self.assertEqual(self.run_once(), "no star buff")
        self.assertEqual(self.taps, [])
        with mock.patch.object(floors, "panel_max_floor", return_value=48):
            floors._read_max_floor(lambda: img, lambda x, y: None, lambda s: None)
        self.taps.clear()                                          # own catcher: no buff needed
        self.assertEqual(self.run_once(), "moved to floor 22")
        self.assertTrue(state.star_floor_active)
        self.assertTrue(floors.final_stretch())
        self.on_sign = True
        self.assertIn("on a star floor", self.run_once())          # stays, buff or not
        self.on_sign = False                                       # signs moved: telescope gone
        self.run_once()
        self.taps.clear()
        with mock.patch.object(floors, "sign_floors", return_value=[9, 19, 29]):
            self.assertEqual(self.run_once(), "moved to floor 29")  # second miss: re-pick
        self.assertTrue(state.star_floor_active)

    def test_always_follows_stars_from_the_start(self):
        from features import floors
        floors._max_floor = 5
        self.buff = False
        self.assertEqual(self.run_once(mode="always"), "moved to floor 22")
        self.assertTrue(state.star_floor_active)

    def test_leveling_never_parks_and_releases_a_star_floor(self):
        from features import floors
        state.star_floor_active = True
        self.assertEqual(self.run_once(mode="off"), "leveling mode: no star floor")
        self.assertFalse(state.star_floor_active)
        self.assertEqual(self.taps, [])

    def test_floor_priority_setting_maps_to_modes(self):
        from features import floors, workflows
        seen = []
        for value, mode in (("contracts", "buff_only"), ("stars", "always"), ("leveling", "off"),
                            ("progression", "after_world1"), ("pets", "after_world1"),
                            ("happybot", "after_world1"), ("bogus", "buff_only")):
            with mock.patch.object(floors.s, "FLOOR_PRIORITY", value, create=True), \
                    mock.patch.object(floors, "manage_star_floor",
                                      side_effect=lambda *a, **k: seen.append(k["mode"]) or "ok"), \
                    mock.patch.object(workflows, "_game_io", return_value=(None, None, None)):
                workflows._step_star_floor({"type": "star_floor", "mode": "setting"}, {})
            self.assertEqual(seen[-1], mode, value)

    def test_buff_only_parks_after_world1_only_with_the_buff(self):
        from features import floors
        floors._world1_done = True
        floors._max_floor = 60
        self.buff = False
        self.assertEqual(self.run_once(mode="buff_only"), "no star buff")
        self.assertEqual(self.taps, [])                            # floor left to Auto and contracts
        self.buff = True
        self.assertEqual(self.run_once(mode="buff_only"), "moved to floor 22")
        self.assertTrue(state.star_floor_active)
        self.assertFalse(floors._parked_final)                    # not parked for the rest of the run
        self.buff = False
        self.run_once(mode="buff_only")
        self.assertEqual(self.run_once(mode="buff_only"), "buff ended")   # two misses
        self.assertFalse(state.star_floor_active)

    def test_follow_park_ends_when_the_mode_stops_following(self):
        # Live 2026-12-11 18:55: "veinmorph" flipped from stars ("always") to
        # contracts ("buff_only"); the follow park on floor 59 stayed because
        # release_buff_park leaves a final follow alone.
        from features import floors
        floors._world1_done = True
        floors._max_floor = 60
        self.buff = False
        self.on_sign = False
        self.assertEqual(self.run_once(mode="always"), "moved to floor 22")
        self.assertTrue(floors._parked_final)
        self.on_sign = True
        self.assertEqual(self.run_once(mode="buff_only"), "star following ended")
        self.assertFalse(state.star_floor_active)
        self.assertFalse(floors._parked_final)
        self.assertEqual(self.run_once(mode="buff_only"), "no star buff")

    def test_follow_park_with_the_buff_becomes_a_buff_park(self):
        from features import floors
        floors._world1_done = True
        floors._max_floor = 60
        self.buff = True
        self.assertEqual(self.run_once(mode="always"), "moved to floor 22")
        self.on_sign = True
        self.assertEqual(self.run_once(mode="buff_only"), "on a star floor")   # stays for the buff
        self.assertTrue(state.star_floor_active)
        self.assertTrue(floors.buff_parked())
        self.buff = False
        self.run_once(mode="buff_only")
        self.assertEqual(self.run_once(mode="buff_only"), "buff ended")      # then leaves
        self.assertFalse(state.star_floor_active)

    def test_deep_hold_floor_holds_and_star_parks_leave_it(self):
        # Owner 2026-12-11: DEEP_HOLD_FLOOR 65 in a run without prestige.
        from features import floors, detect_floor
        floors._world1_done = True
        floors._max_floor = 70
        self.buff = False
        import config.settings as s
        with mock.patch.object(s, "DEEP_HOLD_FLOOR", 65, create=True), \
                mock.patch.object(floors, "prestige_runs", return_value=False), \
                mock.patch.object(floors, "_open_panel", return_value=np.zeros((4, 4, 3), np.uint8)), \
                mock.patch.object(floors, "_note_panel"), \
                mock.patch.object(detect_floor, "known_floor", return_value=65):
            self.assertEqual(self.run_once(mode="buff_only"), "moved to floor 65")
            self.assertTrue(state.star_floor_active and floors._parked_final)
            self.assertEqual(self.run_once(mode="buff_only"), "holding floor 65")
            self.assertEqual(floors.star_park_bomb("veinmorph", True, None), "veinmorph")   # want kept
            with mock.patch.object(floors, "_last_vein", 2500):
                self.assertEqual(floors.star_park_bomb("transmuter", True, None), "transmuter")  # no Veinmorpher on 65
            self.buff = True                                   # a star buff: park on the star floor
            self.assertEqual(self.run_once(mode="buff_only"), "moved to floor 22")
            self.assertTrue(floors.buff_parked())
            self.buff = False
            self.run_once(mode="buff_only")
            self.assertEqual(self.run_once(mode="buff_only"), "buff ended")
            self.assertEqual(self.run_once(mode="buff_only"), "moved to floor 65")   # back to the hold

    def test_immediate_mode_moves_before_world1(self):
        self.assertEqual(self.run_once(mode="immediate"), "moved to floor 22")

    def test_prestige_releases_the_star_floor(self):
        from features import floors
        state.star_floor_active = True
        floors._parked_final = True
        floors.reset_after_prestige()
        self.assertFalse(state.star_floor_active)
        self.assertFalse(floors.final_stretch())


class WorldPanelTest(unittest.TestCase):
    def test_world2_locked_until_floor42(self):
        from features import floors
        locked = cv2.imread(str(DATA / "floors/floor_panel_world2_locked.png"))
        open_w2 = cv2.imread(str(DATA / "floors/floor_panel_world2_current_44.png"))
        w1 = cv2.imread(str(DATA / "floors/floor_panel_world1_floors_1_17.png"))
        self.assertFalse(floors.world_has_floors(locked))
        self.assertTrue(floors.world_has_floors(open_w2))
        self.assertTrue(floors.world_has_floors(w1))
        self.assertEqual(floors.sign_floors(w1), [3, 9])  # only floors reached this run are listed

    def test_floor_auto_drops_a_stale_star_hold(self):
        from features import floor_auto
        img = cv2.imread(str(DATA / "floors/mine_floor6_no_sign.png"))
        state.star_floor_active = True
        try:
            self.assertFalse(floor_auto._star_flag_stale(img))  # one miss may be a banner
            self.assertTrue(floor_auto._star_flag_stale(img))
        finally:
            state.star_floor_active = False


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
        ms = event_collect.FLAKE_TAP_MS
        self.assertEqual(taps, [(300, 500, ms), (400, 610, ms), (500, 700, ms)])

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
            found = catcher.log_super_candidates(exclude=catcher.STAR_EXCLUDE)
            self.assertEqual(len(found), 1, found)
            self.assertIn("super-star candidate", log.call_args.args[0])
            self.assertEqual(len(list(Path(tmp, "catch_debug").glob("super_*.png"))), 3)
            # gold-only matcher ignores it
            self.assertEqual(catcher.moving_targets(frames, catcher.STAR, dt=0.45), [])

    def test_rainbow_burst_is_seen_but_not_a_plain_floor(self):
        # Floor sweep 2026-12-03: a one-frame diagonal shower of rainbow stars
        # on floor 16; the same floor without it is not rainbow.
        from features import catcher
        burst = cv2.imread(str(DATA / "catcher/rainbow_burst.png"))
        plain = cv2.imread(str(DATA / "catcher/magma_floor_16.png"))
        self.assertTrue(catcher.rainbow_burst(burst)[0])
        self.assertFalse(catcher.rainbow_burst(plain)[0])
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(catcher.s, "TEMP_DIR", Path(tmp)), \
                patch.object(catcher, "bot_log") as log, \
                patch.object(catcher, "_burst_saved", 0.0):
            catcher._remember([plain, burst, plain], [0.0, 0.45, 0.9])
            self.assertTrue(catcher.log_rainbow_burst())
            self.assertIn("rainbow burst", log.call_args.args[0])
            self.assertEqual(len(list(Path(tmp, "catch_debug").glob("rainbow_*.png"))), 3)
            catcher._remember([plain, plain, plain], [0.0, 0.45, 0.9])
            self.assertFalse(catcher.log_rainbow_burst())
            # rainbow in every frame for RAINBOW_FLOOR_S: reported once as a floor
            with patch.object(catcher, "RAINBOW_FLOOR_S", 0.0):
                catcher._remember([burst, burst, burst], [0.0, 0.45, 0.9])
                catcher.log_rainbow_burst()
                catcher.log_rainbow_burst()
            floor_lines = [c.args[0] for c in log.call_args_list if "rainbow floor?" in c.args[0]]
            self.assertEqual(len(floor_lines), 1)

    def test_uneven_frame_gaps_use_the_capture_times(self):
        from features import catcher
        frames = self.frames("space_star")
        even = catcher.moving_targets(frames, catcher.STAR, dt=0.45, exclude=catcher.STAR_EXCLUDE)
        timed = catcher.moving_targets(frames, catcher.STAR, exclude=catcher.STAR_EXCLUDE,
                                       times=[0.0, 0.45, 0.90])
        self.assertEqual(even, timed)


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
        with mock.patch.object(workflows, "_wf_screen", side_effect=lambda force=False: next(frames, dark)), \
                mock.patch.object(workflows, "_step_tap", side_effect=lambda i, x, y, **k: taps.append((x, y)) or True), \
                mock.patch.object(workflows, "_interruptible_sleep"), \
                mock.patch.object(workflows, "_cancelled", return_value=False):
            ok = workflows._step_tap_while_lit({"type": "tap_while_lit", "x": 752, "y": 400, "count": 5}, {})
        return ok, len(taps)

    def test_stops_when_dark(self):
        self.assertEqual(self.run_step([True, True, False]), (True, 2))
        self.assertEqual(self.run_step([False]), (True, 0))
        self.assertEqual(self.run_step([True] * 9), (True, 5))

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


class SuitActuatorExclusivityTest(unittest.TestCase):
    """Phase 4d: the interim pair switcher (SUIT_SWITCH, live) and the protocol's
    settle() never both act. SUIT_PROTOCOL_ACTUATE off: the interim acts and the
    protocol journals its decision beside it; on: settle acts and the interim is
    skipped. The step runs under the workflow's action lock, so only the pause
    guard matters here."""

    def run_step(self, actuate, switch, interim="holding (10/75 s)", paused=False):
        from features import floors
        logs = []
        rec = {"status": "switched", "want": ("chain", "midas"), "hold_s": 0.0, "fails": 0, "why": ""}
        with mock.patch.object(workflows, "_game_io",
                               return_value=(lambda: None, lambda x, y: None, lambda s: None)), \
                mock.patch.object(workflows, "_log_step",
                                  side_effect=lambda m, w=None: logs.append(m)), \
                mock.patch("features.beliefs.snapshot", return_value=None), \
                mock.patch.object(floors, "manage_autofire", return_value="unchanged"), \
                mock.patch.object(floors, "_applied", "plenty"), \
                mock.patch.object(floors, "prestige_runs", return_value=False), \
                mock.patch.object(state, "automation_paused", paused, create=True), \
                mock.patch("features.policy.drones.suit",
                           return_value=(("chain", "midas"), False, "plenty_in_use")), \
                mock.patch("features.drone_suits.protocol_actuate_enabled", return_value=actuate), \
                mock.patch("features.drone_suits.switch_enabled", return_value=switch), \
                mock.patch("features.drone_suits.settle", return_value=rec) as settle, \
                mock.patch("features.drone_suits.manage_pair", return_value=interim) as manage, \
                mock.patch("features.drone_suits.queue_when_due", return_value=66.0) as queue, \
                mock.patch.object(workflows, "queue_run") as queued:
            self.assertTrue(workflows._step_exp_autofire({}, {"name": "t", "steps": []}))
        return settle, manage, queue, queued, logs

    def test_actuate_off_runs_the_interim_and_journals_the_protocol(self):
        settle, manage, queue, _queued, logs = self.run_step(actuate=False, switch=True)
        settle.assert_called_once()                     # shadow: journals, opens no menu
        self.assertEqual(settle.call_args.args[4], ("chain", "midas"))
        manage.assert_called_once()
        self.assertEqual(manage.call_args.args[0], "plenty")
        self.assertEqual(manage.call_args.kwargs["blocked"], "")
        queue.assert_called_once()                      # the interim's floor_manager queue
        self.assertEqual(queue.call_args.args[0].__class__.__name__, "function")
        self.assertTrue(any("protocol shadow chain+midas (plenty_in_use); interim holding" in m
                            for m in logs), logs)

    def test_actuate_on_runs_settle_and_skips_the_interim(self):
        settle, manage, queue, _queued, logs = self.run_step(actuate=True, switch=True)
        settle.assert_called_once()
        self.assertEqual(settle.call_args.args[4], ("chain", "midas"))
        self.assertEqual(settle.call_args.kwargs["blocked"], "")
        manage.assert_not_called()                      # never both
        queue.assert_not_called()
        self.assertTrue(any("protocol switched chain+midas" in m for m in logs), logs)

    def test_the_workflow_step_reads_the_hunting_state(self):
        """CodeRabbit F8 on PR #13: the workflow's facts carry the same hunting
        value as the floor check, so a Grainbow run owns the suits there too."""
        from features import floors
        seen = {}

        def live(**kw):
            seen.update(kw)
            return mock.MagicMock()
        with mock.patch.object(workflows, "_game_io",
                               return_value=(lambda: None, lambda x, y: None, lambda s: None)), \
                mock.patch.object(workflows, "_log_step"), \
                mock.patch("features.beliefs.snapshot", return_value=None), \
                mock.patch.object(floors, "manage_autofire", return_value="unchanged"), \
                mock.patch.object(floors, "_applied", "plenty"), \
                mock.patch.object(floors, "grainbow_hunting", return_value=True), \
                mock.patch.object(floors, "prestige_runs", return_value=False), \
                mock.patch.object(state, "automation_paused", False, create=True), \
                mock.patch("features.policy.facts.live", side_effect=live), \
                mock.patch("features.policy.drones.suit",
                           return_value=(None, False, "rainbow activity")), \
                mock.patch("features.drone_suits.protocol_actuate_enabled", return_value=False), \
                mock.patch("features.drone_suits.switch_enabled", return_value=False), \
                mock.patch("features.drone_suits.settle"):
            self.assertTrue(workflows._step_exp_autofire({}, {"name": "t", "steps": []}))
        self.assertIs(seen["hunting"], True)

    def test_both_off_touches_no_menu(self):
        settle, manage, queue, _queued, logs = self.run_step(actuate=False, switch=False)
        settle.assert_called_once()                     # shadow only
        manage.assert_not_called()
        queue.assert_not_called()
        self.assertTrue(any("interim off" in m for m in logs), logs)

    def test_a_raising_shadow_still_lets_the_interim_run(self):
        """Sonnet on PR #13: the shadow decision shares the step with the live
        interim, so it runs last in its own try. A strategy or fact surprise
        must cost the journal line, never the live switch."""
        from features import floors
        logs = []
        with mock.patch.object(workflows, "_game_io",
                               return_value=(lambda: None, lambda x, y: None, lambda s: None)), \
                mock.patch.object(workflows, "_log_step",
                                  side_effect=lambda m, w=None: logs.append(m)), \
                mock.patch("features.beliefs.snapshot", return_value=None), \
                mock.patch.object(floors, "manage_autofire", return_value="unchanged"), \
                mock.patch.object(floors, "_applied", "plenty"), \
                mock.patch.object(floors, "prestige_runs", return_value=False), \
                mock.patch.object(state, "automation_paused", False, create=True), \
                mock.patch("features.policy.drones.suit", side_effect=KeyError("no protocol row")), \
                mock.patch("features.drone_suits.protocol_actuate_enabled", return_value=False), \
                mock.patch("features.drone_suits.switch_enabled", return_value=True), \
                mock.patch("features.drone_suits.settle") as settle, \
                mock.patch("features.drone_suits.manage_pair", return_value="switched") as manage, \
                mock.patch("features.drone_suits.queue_when_due") as queue:
            self.assertTrue(workflows._step_exp_autofire({}, {"name": "t", "steps": []}))
        manage.assert_called_once()                     # the live interim still switched
        settle.assert_not_called()                      # the shadow never got that far
        queue.assert_not_called()                       # "switched" needs no follow-up
        self.assertTrue(any("shadow error" in m and "interim switched" in m for m in logs), logs)

    def test_pause_blocks_both(self):
        """The owner's pause: the interim is blocked and settle gets the block."""
        settle, manage, _queue, _queued, _logs = self.run_step(actuate=False, switch=True, paused=True)
        self.assertEqual(manage.call_args.kwargs["blocked"], "paused")
        settle.assert_called_once()
        settle, manage, _queue, _queued, _logs = self.run_step(actuate=True, switch=True, paused=True)
        self.assertEqual(settle.call_args.kwargs["blocked"], "paused")
        manage.assert_not_called()
