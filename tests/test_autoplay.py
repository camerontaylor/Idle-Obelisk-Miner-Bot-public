"""Core-loop helpers added 2026-12-02: run tracking and prestige timing,
event ore slots on a live frame, and affordable-button detection."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import cv2

import config.app_state as state
from features import event_collect, founders, run_tracker, workflows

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


class BuyRowsTest(unittest.TestCase):
    """Contracts page frames from 2026-12-03 (Buy 1 mode unless noted)."""
    C = "menu/this_prestige/contracts/"

    def run_step(self, files, entries, strict=True):
        frames = [cv2.imread(str(DATA / "contracts" / f)) for f in files]
        taps, logs = [], []
        step = {"templates": ", ".join(self.C + e for e in entries), "wait_s": 0, "max_scrolls": 0,
                "strict_order": strict, "locked_template": self.C + "need_previous_tpl"}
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

    def test_finished_pass_reports_ok(self):
        workflows._last_click_template_missed = False
        self.run_step(["contracts_exp_gain_maxed.png"], ["exp_gain_tpl"])
        self.assertFalse(workflows._last_click_template_missed)


class QueueRunTest(unittest.TestCase):
    def test_queues_while_busy_without_duplicates(self):
        with patch.object(state, "workflows_master_enabled", True, create=True), \
                patch.object(state, "workflows_running", "craft_and_buy", create=True), \
                patch.object(workflows, "_manual_queue", []) as queue, \
                patch.object(workflows, "_log", lambda *a, **k: None):
            self.assertTrue(workflows.queue_run("bomb_spend_cherry"))
            self.assertTrue(workflows.queue_run("bomb_spend_cherry"))
            self.assertFalse(workflows.queue_run("no_such_workflow"))
            self.assertEqual(queue, ["bomb_spend_cherry"])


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

    def test_glowing_lava_is_not_a_target(self):
        from features import catcher
        self.assertEqual(catcher.moving_targets(self.frames("still"), catcher.STAR, dt=0.5,
                                                exclude=catcher.STAR_EXCLUDE), [])


if __name__ == "__main__":
    unittest.main()
