"""Items: bag reading on live frames, chest/relic flows replayed on captured frames,
reserve/cooldown rules, the use_items workflow step and settings validation."""
import importlib.util
from pathlib import Path
import sys
import tempfile
import threading
import types
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

import core.vision  # noqa: F401  real module, imported before the settings stub
from core.frames import Frame

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests/data/items"


def frame(name):
    img = cv2.imread(str(DATA / name))
    assert img is not None, name
    return img, cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


class ItemsBase(unittest.TestCase):
    def setUp(self):
        self.state = types.SimpleNamespace(ingame_action_lock=threading.Lock(), automation_paused=False)
        self.settings = types.SimpleNamespace(IMG_DIR=ROOT / "images", BASE_DIR=ROOT,
                                              ITEMS_ENABLED=True, ITEMS_RESERVE=2)
        self.taps = []
        self.frames = types.SimpleNamespace(latest=Mock(return_value=None))
        stubs = {
            "config.app_state": self.state, "config.settings": self.settings,
            "core.file_logger": types.SimpleNamespace(bot_log=Mock()),
            "core.game_state": types.SimpleNamespace(is_game_running=Mock(return_value=True)),
            "core.screen_cache": types.SimpleNamespace(get_screen=Mock(), get_cached_screen=Mock()),
            "core.tapper": types.SimpleNamespace(tap=Mock()),
        }
        spec = importlib.util.spec_from_file_location("items_under_test", ROOT / "features/items.py")
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, stubs):
            spec.loader.exec_module(module)
        module.state, module.s = self.state, self.settings
        module.frames = self.frames
        module.time = types.SimpleNamespace(sleep=Mock(), time=lambda: 1000.0,
                                            strftime=lambda *a: "", localtime=lambda *a: None)
        module.tap = lambda x, y, jitter=0: self.taps.append((x, y)) or True
        module._RECORD_FILE = Path(tempfile.mkdtemp()) / "item_record.json"
        self.assertEqual(module.load_templates(), (14, 10))
        self.m = module

    def play(self, *names):
        """Each _fresh() returns the next captured frame (the last one repeats)."""
        frames = [frame(n) for n in names]
        it = iter(frames)
        self.m._fresh = lambda: next(it, frames[-1])


class BagReadingTests(ItemsBase):
    def test_level_capped_reads_frames_latest_and_defaults_to_capped(self):
        self.assertTrue(self.m._level_capped())          # no frame: do not spend Strawberries
        self.frames.latest.assert_called_once_with(max_age=120.0)
        img = np.zeros((1600, 900, 3), np.uint8)
        self.frames.latest.return_value = Frame(img, cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), True, 0, 1)
        with patch.object(self.m, "_find", return_value={"found": False}) as find:
            self.assertFalse(self.m._level_capped())
        self.assertEqual(find.call_args.args[1], self.m._LEVEL_CAPPED)

    def test_live_bag_counts_and_active_timer(self):
        bag = self.m.read_bag(*frame("bag.png"))
        self.assertEqual({k: v["count"] for k, v in bag.items()},
                         {"juicy_plums": 5, "chaos_totem": 3, "primal_meat": 3, "strawberries": 3,
                          "charge_magnet": 1, "skill_bit": 7, "apple": 22, "bread": 22, "drone_juice": 28,
                          "banana_coffee": 21, "pike": 16, "eye_of_newt": 16, "rock_cake": 8})
        self.assertFalse(any(v["active"] for v in bag.values()))   # the green Chaos Totem icon is not a timer
        self.assertNotIn("blue_cow", bag)                           # 0.929 on Drone Juice, but Drone Juice wins
        active = self.m.read_bag(*frame("bag_bread_active.png"))
        self.assertEqual((active["bread"]["count"], active["bread"]["active"]), (20, True))
        self.assertEqual([k for k, v in active.items() if v["active"]], ["bread"])

    def test_three_digit_counts_off_the_grid(self):
        # 2026-12-10 bag (three rows, 3-digit counts; a narrow "1" moves digits off the
        # 12 px grid, and "9" had no template): Chaos Totem 130 was read as 0.
        bag = self.m.read_bag(*frame("bag_three_digit_counts.png"))
        self.assertEqual({k: v["count"] for k, v in bag.items()},
                         {"primal_meat": 298, "strawberries": 4, "charge_magnet": 814, "skill_bit": 7,
                          "apple": 281, "bread": 741, "drone_juice": 321, "pike": 60, "rock_cake": 185,
                          "juicy_plums": 170, "chaos_totem": 130})

    def test_unknown_digit_is_unreadable_not_a_partial_count(self):
        img, gray = frame("bag_three_digit_counts.png")
        saved = dict(self.m._digits)
        try:
            self.m._digits.pop("3")                 # "130" now has an unknown middle digit
            self.assertIsNone(self.m.read_bag(img, gray)["chaos_totem"]["count"])
        finally:
            self.m._digits.clear()
            self.m._digits.update(saved)

    def test_unreadable_count_still_uses_one_without_reserve(self):
        img, gray = frame("bag_three_digit_counts.png")
        self.m._fresh = lambda: (img, gray)
        self.m._use_one = Mock(return_value=True)
        bag = self.m.read_bag(img, gray)
        bag["chaos_totem"]["count"] = None
        self.m.read_bag = Mock(return_value=bag)
        used, _ = self.m._run_uses(["chaos_totem"], 0, "test", img, gray)
        self.assertEqual(used, ["chaos_totem"])
        used, _ = self.m._run_uses(["chaos_totem"], 3, "test", img, gray)
        self.assertEqual(used, [])

    def test_bag_open_is_not_fooled_by_a_dimmed_menu(self):
        for name, expected in (("bag.png", True), ("chests_page.png", False), ("relics_page.png", False)):
            self.assertEqual(self.m._bag_open(frame(name)[1]), expected, name)

    def test_item_keys_match_validation(self):
        from config.validation import ITEM_KEYS
        self.assertEqual(set(ITEM_KEYS), set(self.m.ITEMS))
        self.assertEqual(self.m.item_keys("Bread, drone juice, nonsense"), ["bread", "drone_juice"])

    def test_chest_yield_counts_only_gains(self):
        self.assertEqual(self.m.chest_yield({"apple": 2, "bread": 5}, {"apple": 24, "bread": 5, "pike": 16}),
                         {"apple": 22, "pike": 16})


class OpenBagRetryTests(ItemsBase):
    """2026-12-12 buff_totem "item bag did not open": one more tap, only when a
    fresh frame still shows the closed bag button."""

    def test_second_tap_opens_the_bag(self):
        self.play(*(["mine_bag_closed_jungle.png"] * 11 + ["bag_three_rows_chaos_totem.png"]))
        img, gray = self.m._open_bag()
        self.assertTrue(self.m._bag_open(gray))
        self.assertEqual(len(self.taps), 2)

    def test_no_retry_without_the_bag_button(self):
        self.play(*(["mine_bag_closed_jungle.png"] + ["chests_page.png"] * 11))
        with self.assertRaises(self.m._Abort):
            self.m._open_bag()
        self.assertEqual(len(self.taps), 1)

    def test_three_row_bag_reads_chaos_totem(self):
        bag = self.m.read_bag(*frame("bag_three_rows_chaos_totem.png"))
        self.assertIn("chaos_totem", bag)


class UseQuantityTests(ItemsBase):
    """Owner 2026-12-12: switch the use quantity back to 1x before Use; the
    big Use button's text shows it. bag_use_not_1x_synthetic.png is the live
    bag with its Use label painted over (stands in for "Use 10x")."""

    def test_open_bag_with_another_quantity(self):
        img, gray = frame("bag_use_not_1x_synthetic.png")
        self.assertTrue(self.m._bag_open(gray, img))
        self.assertFalse(self.m._use_reads_one(gray))
        self.assertTrue(self.m._use_reads_one(frame("bag_three_rows_chaos_totem.png")[1]))
        self.assertFalse(self.m._bag_open(*reversed(frame("mine_bag_closed_jungle.png"))))

    def test_real_quantity_faces(self):
        """Coordinator's frames: 1x, 10x, 100x and 1x after a full cycle."""
        for name, one in (("bag_qty_1x.png", True), ("bag_qty_10x.png", False),
                          ("bag_qty_100x.png", False), ("bag_qty_1x_after_cycle.png", True)):
            img, gray = frame(name)
            self.assertEqual(self.m._use_reads_one(gray), one, name)
            self.assertTrue(self.m._bag_open(gray, img), name)

    def test_from_10x_two_taps_reach_1x(self):
        self.play("bag_qty_10x.png", "bag_qty_100x.png", "bag_qty_1x_after_cycle.png")
        self.assertIsNotNone(self.m._use_one_quantity("Chaos Totem"))
        self.assertEqual(self.taps, [self.m._QTY_BUTTON] * 2)

    def test_from_100x_one_tap(self):
        self.play("bag_qty_100x.png", "bag_qty_1x.png")
        self.assertIsNotNone(self.m._use_one_quantity("Chaos Totem"))
        self.assertEqual(self.taps, [self.m._QTY_BUTTON])

    def test_one_tap_back_to_1x(self):
        self.play("bag_use_not_1x_synthetic.png", "bag_three_rows_chaos_totem.png")
        self.assertIsNotNone(self.m._use_one_quantity("Chaos Totem"))
        self.assertEqual(self.taps, [self.m._QTY_BUTTON])

    def test_never_1x_means_no_use(self):
        self.play("bag_use_not_1x_synthetic.png")
        self.assertIsNone(self.m._use_one_quantity("Chaos Totem"))
        self.assertEqual(self.taps, [self.m._QTY_BUTTON] * self.m._QTY_MAX_TAPS)

    def test_no_tap_without_the_quantity_button(self):
        self.play("mine_bag_closed_jungle.png")
        self.assertIsNone(self.m._use_one_quantity("Chaos Totem"))
        self.assertEqual(self.taps, [])


class ChestRelicTests(ItemsBase):
    def test_page_checks_search_their_area_only(self):
        """Each page check finds its template inside its area, and only there."""
        m = self.m
        cases = ((m._CHESTS_READY, m._CHESTS_READY_ROI, "chests_page.png", "relics_page.png"),
                 (m._RELICS_READY, m._RELICS_READY_ROI, "relics_page.png", "chests_page.png"),
                 (m._RELICS_TAP_TO_CLOSE, m._RELICS_TAP_TO_CLOSE_ROI, "relics_result.png", "relics_page.png"))
        for tpl, roi, page, other in cases:
            with self.subTest(tpl=tpl):
                hit = m._find(frame(page)[1], tpl, roi, 0.85)
                self.assertTrue(hit["found"], hit["score"])
                x1, y1, x2, y2 = roi
                self.assertTrue(x1 <= hit["x"] and hit["x"] + hit["w"] <= x2
                                and y1 <= hit["y"] and hit["y"] + hit["h"] <= y2)
                self.assertFalse(m._find(frame(other)[1], tpl, roi, 0.85)["found"])
        self.assertEqual(m._PAGE_READY_ROI, {m._CHESTS_READY: m._CHESTS_READY_ROI,
                                             m._RELICS_READY: m._RELICS_READY_ROI})

    def test_open_chests_arms_then_confirms(self):
        self.m._open_tile = Mock(return_value=frame("chests_page.png"))
        self.play("chests_confirm.png", "chests_result.png")
        self.assertTrue(self.m.open_chests())
        self.assertEqual(self.taps, [(450, 1150), (450, 1150)])

    def test_no_chests_means_no_tap(self):
        self.m._open_tile = Mock(return_value=frame("chests_result.png"))   # "Open All 0 Chests", dark
        self.assertFalse(self.m.open_chests())
        self.assertEqual(self.taps, [])

    def test_open_relics_taps_only_the_right_side_and_closes_the_list(self):
        self.m._open_tile = Mock(return_value=frame("relics_page.png"))
        self.play("relics_result.png", "relics_page.png")
        self.assertTrue(self.m.open_relics())
        open_all, close = self.taps
        self.assertGreaterEqual(open_all[0], 600)          # Reroll is at x 108-258
        self.assertEqual(close, (450, 1300))
        self.taps.clear()
        self.m._open_tile = Mock(return_value=frame("relics_result.png"))   # all opened: Open All dark
        self.assertFalse(self.m.open_relics())
        self.assertEqual(self.taps, [])


class UseRuleTests(ItemsBase):
    def test_reserve_running_buffs_and_unheld_items(self):
        img, gray = frame("bag_bread_active.png")
        self.m._fresh = lambda: (img, gray)
        self.m._use_one = Mock(return_value=True)
        used, _bag = self.m._run_uses(["bread", "drone_juice", "primal_meat", "blue_cow"], 3, "test", img, gray)
        # bread runs, drone juice 28 > 3, primal meat 3 is not above reserve 3, no blue cow held
        self.assertEqual(used, ["drone_juice"])
        self.assertEqual(self.m._use_one.call_count, 1)

    def test_use_items_respects_cooldown_and_due_times(self):
        self.assertFalse(self.m.block("obelisk", 7200))           # no use for the key yet: no block
        self.m._key_used_ts["obelisk"] = 990.0                    # used 10 s ago (fake clock at 1000)
        self.assertTrue(self.m.block("obelisk", 7200))
        self.m._open_bag = Mock(side_effect=AssertionError("bag must not open"))
        self.assertEqual(self.m.use_items(["primal_meat"], cooldown_key="obelisk"), [])
        self.m._next_check["rock_cake"] = 5000.0                 # used recently: not due
        self.assertEqual(self.m.use_items(["rock_cake"]), [])

    def test_use_one_selects_checks_icon_and_confirms_lower_count(self):
        bag = self.m.read_bag(*frame("bag.png"))
        self.play("bag_bread_selected.png", "bag_bread_active.png")
        self.assertTrue(self.m._use_one("bread", bag["bread"], bag))
        self.assertEqual(self.taps[0], (bag["bread"]["x"], bag["bread"]["y"]))
        self.assertGreater(self.taps[1][0], 600)                 # the Use button


class WorkflowTickTests(ItemsBase):
    """The bag rules run as the `items` workflow's step, not in a thread
    (docs/SIMPLIFY_PLAN.md S6, 2026-12-31)."""

    def test_off_while_the_master_switch_is_off(self):
        self.settings.ITEMS_ENABLED = False
        self.m.run_cycle = Mock(side_effect=AssertionError("ran"))
        self.assertEqual(self.m.tick(), "off")

    def test_a_cycle_runs_each_tick_and_passes_its_result_on(self):
        self.m.run_cycle = Mock(side_effect=["nothing", "ok"])
        self.assertEqual((self.m.tick(), self.m.tick()), ("nothing", "ok"))
        self.assertFalse(self.state.ingame_action_lock.locked())      # the workflow holds it, not tick

    def test_a_stopped_or_raising_cycle_leaves_the_bag_alone_for_five_minutes(self):
        for failure in ("error", RuntimeError("boom")):
            with self.subTest(failure=failure):
                self.m._retry_at = 0.0
                self.m.run_cycle = Mock(side_effect=[failure, "ok", "ok"])
                self.assertEqual(self.m.tick(now=1000.0), "error")
                self.assertEqual(self.m.tick(now=1000.0 + self.m.ERROR_RETRY_S - 1), "waiting")
                self.assertEqual(self.m.run_cycle.call_count, 1)
                self.assertEqual(self.m.tick(now=1000.0 + self.m.ERROR_RETRY_S), "ok")

    def test_start_loads_templates_and_starts_no_thread(self):
        before = threading.active_count()
        self.m.start()
        self.m.start()
        self.assertEqual(threading.active_count(), before)
        for gone in ("_worker", "_try_run_with_lock", "_thread", "_stop_evt"):
            self.assertFalse(hasattr(self.m, gone), gone)


class ItemsWorkflowTests(unittest.TestCase):
    def test_the_shipped_workflow_checks_every_minute_and_is_restored(self):
        from config import config_workflows as cw
        wf = cw._DEFAULT_WORKFLOWS["items"]
        self.assertEqual(wf["triggers"], [{"every_s": 60}])
        self.assertEqual(wf["steps"], [{"type": "items_cycle"}])
        self.assertTrue(wf["enabled_default"])
        self.assertIn("items", cw.RESTORED_WORKFLOWS)
        self.assertNotIn("items", cw.WORKER_AUTO_SEEDS)      # ITEMS_ENABLED stays the master switch

    def test_the_step_never_fails_and_marks_a_hit_only_when_something_was_done(self):
        from features import items, workflows
        self.assertIs(workflows._STEP_EXECUTORS["items_cycle"], workflows._step_items_cycle)
        self.assertIn("items_cycle", workflows._SELF_HIT_STEPS)
        for result, hits in (("off", 0), ("waiting", 0), ("nothing", 0), ("error", 0), ("ok", 1)):
            with self.subTest(result=result), \
                    patch.object(items, "tick", return_value=result), \
                    patch.object(workflows, "_note_hit") as hit, patch.object(workflows, "_log_step"):
                self.assertTrue(workflows._step_items_cycle({"type": "items_cycle"}, {"name": "Items"}))
                self.assertEqual(hit.call_count, hits)

    def test_the_interval_setting_is_retired(self):
        import config.settings as s
        from config import settings_migration
        self.assertFalse(hasattr(s, "ITEMS_CHECK_INTERVAL_S"))
        self.assertIn(("items", "ITEMS_CHECK_INTERVAL_S"), settings_migration.RETIRED)
        from config.validation import validate_settings
        validate_settings({"items": {"ITEMS_ENABLED": True}})
        with self.assertRaises(Exception):
            validate_settings({"items": {"ITEMS_CHECK_INTERVAL_S": 60}})


class StepAndSettingsTests(unittest.TestCase):
    def test_use_items_and_item_cooldown_steps_are_validated(self):
        from config.validation import validate_workflows
        validate_workflows({"wf": {"steps": [
            {"type": "use_items", "items": "primal_meat, rock_cake", "reserve": 0, "cooldown_key": "obelisk"},
            {"type": "item_cooldown", "key": "obelisk", "seconds": 7200}]}})
        for bad in ({"type": "use_items", "items": "golden_banana"}, {"type": "use_items", "items": ""},
                    {"type": "item_cooldown", "key": "x", "seconds": 0}):
            with self.assertRaises(ValueError):
                validate_workflows({"wf": {"steps": [bad]}})

    def test_items_settings_section_is_validated(self):
        from config.validation import validate_settings
        validate_settings({"items": {"ITEMS_ENABLED": True, "ITEMS_KEEP_RUNNING": "bread, pike",
                                     "ITEMS_RESERVE": 2, "ITEMS_CHESTS_INTERVAL_S": 1800}})
        with self.assertRaises(ValueError):
            validate_settings({"items": {"ITEMS_KEEP_RUNNING": "bread, cake"}})


if __name__ == "__main__":
    unittest.main()
