"""Prestige safety (docs/ARCHITECTURE_IMPLEMENTATION_PLAN.md section 2.3,
phase 0 cases 1 to 7).

Every case drives the real engine functions with the screen and the template
lookup mocked and the tap function recorded, then asserts that the prestige
taps were not sent - or, for case 4, that a wanted prestige still taps both.
Nothing here touches a device: the suite runs with OBELISK_NO_DEVICE=1 (case
7 checks that guard itself).
"""
import copy
import contextlib
import itertools
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

import config.app_state as state
import config.config_workflows as cfg_wf
import config.settings as s
from config import strategies
from core import adb_helper
from features import detect_level, prestige_gate, run_tracker, workflows
from features.policy import prestige, strategy
from tests.frame_helpers import isolate_temp, make_frame

DATA = Path(__file__).resolve().parent / "data" / "strategy" / "live_2026-12-11.json"

# The strategy adapter answers from the legacy settings only while no store
# exists; keep a developer's config/user_settings.json out of these answers.
_store_root = tempfile.TemporaryDirectory(prefix="prestige-safety-")
_store_patch = mock.patch.object(strategy, "BASE_DIR", _store_root.name)


def setUpModule():
    _store_patch.start()


def tearDownModule():
    _store_patch.stop()
    _store_root.cleanup()

IMG = np.zeros((1600, 900, 3), dtype=np.uint8)
HIT = {"found": True, "score": 1.0, "cx": 300, "cy": 500, "angle": 0, "rotations_tried": 1}
ARM = "menu/permanent/prestige/prestige_btn_tpl"
CONFIRM = "menu/permanent/prestige/prestige_confirm_tpl"

PRESTIGE_WF = {"steps": [
    {"type": "click_template", "template": ARM},
    {"type": "click_template", "template": CONFIRM},
]}


class _Engine(unittest.TestCase):
    """The real workflow engine with game I/O mocked and taps recorded."""

    def setUp(self):
        self.taps = []
        self.logs = []
        self._patches = []
        self.patch(state, "workflows", {"auto_prestige": {"enabled": False}})
        self.patch(state, "workflows_running", None)
        self.patch(state, "workflows_waiting", {})
        self.patch(state, "workflows_waiting_since", {})
        self.patch(state, "workflows_waiting_urgent", frozenset())
        self.patch(state, "ingame_action_lock", threading.Lock())
        self.patch(state, "automation_paused", False)
        self.patch(state, "target_hold", "")
        self.patch(workflows, "is_game_running", lambda: True)
        self.patch(workflows, "get_screen", lambda *a, **k: (IMG, 900, 1600))
        self.patch(workflows, "find_template", lambda *a, **k: dict(HIT))
        self.patch(workflows, "find_template_rotating", lambda *a, **k: dict(HIT))
        self.patch(workflows, "tap", lambda *a, **k: self.taps.append(a) or True)
        self.patch(workflows, "scroll", lambda *a, **k: True)
        self.patch(workflows, "_interruptible_sleep", lambda *_: None)
        self.patch(workflows, "_log", lambda msg, wf=None: self.logs.append(msg))
        self.patch(workflows, "_log_step", lambda msg, wf=None: self.logs.append(msg))
        self.patch(workflows, "_log_busy", lambda msg, wf=None: self.logs.append(msg))
        self.patch(workflows, "_push_toast", lambda *a, **k: None)
        self.patch(workflows, "_call_stack", [])
        self.patch(workflows, "_run_abort", [False])
        self.patch(workflows, "_run_yield", [None])
        self.patch(workflows, "_run_hits", [])
        self.patch(workflows, "_step_runs", {})
        self.patch(workflows, "_triggers", {})
        self.patch(workflows, "_urgent_listed", set())
        self.patch(workflows, "_manual_listed", set())
        self.patch(workflows, "_trigger_times", {})
        workflows._cancel_evt.clear()
        workflows._stop_evt.clear()

    def patch(self, target, name, value):
        p = mock.patch.object(target, name, value, create=True)
        p.start()
        self._patches.append(p)

    def tearDown(self):
        for p in reversed(self._patches):
            p.stop()
        workflows._cancel_evt.clear()
        workflows._stop_evt.clear()

    def refused(self):
        return [m for m in self.logs if m.startswith("[PRESTIGE] refused:")]


class ClickTemplateInterlockTests(_Engine):
    def tap_step(self, template):
        self.taps.clear()
        self.logs.clear()
        return workflows._step_click_template({"template": template}, {})

    def test_1_prestige_templates_do_not_tap_while_auto_prestige_is_off(self):
        for template in (ARM, CONFIRM, f"workflows/{ARM}.png"):
            with self.subTest(template=template):
                self.assertFalse(self.tap_step(template))
                self.assertEqual(self.taps, [])
                self.assertTrue(self.refused(), self.logs)

    def test_2_missing_auto_prestige_entry_also_refuses(self):
        with mock.patch.object(state, "workflows", {}):
            for template in (ARM, CONFIRM):
                with self.subTest(template=template):
                    self.assertFalse(self.tap_step(template))
                    self.assertEqual(self.taps, [])
                    self.assertTrue(self.refused(), self.logs)


class WorkflowInterlockTests(_Engine):
    def test_3_manual_run_of_prestige_is_refused(self):
        with mock.patch.object(cfg_wf, "WORKFLOWS", {"prestige": PRESTIGE_WF}), \
                mock.patch.object(run_tracker, "mark_prestige") as marked:
            result = workflows._run_workflow("prestige", PRESTIGE_WF, manual=True)
        self.assertEqual(result, "error")
        self.assertEqual(self.taps, [])
        marked.assert_not_called()
        self.assertTrue(self.refused(), self.logs)

    def test_3a_call_workflow_prestige_is_refused_before_the_target_runs(self):
        step = {"type": "call_workflow", "target": "prestige"}
        for workflows_now in ({"auto_prestige": {"enabled": False}}, {}):
            with self.subTest(workflows=workflows_now):
                self.taps.clear()
                self.logs.clear()
                with mock.patch.object(state, "workflows", workflows_now), \
                        mock.patch.object(cfg_wf, "WORKFLOWS", {"prestige": PRESTIGE_WF}), \
                        mock.patch.object(workflows, "_run_workflow", return_value="ok") as run:
                    self.assertFalse(workflows._step_call_workflow(step, {}))
                run.assert_not_called()
                self.assertEqual(self.taps, [])
                self.assertTrue(self.refused(), self.logs)

    def test_4_a_wanted_prestige_taps_both(self):
        auto = {"steps": [
            {"type": "prestige_check", "rule": "xp"},
            {"type": "if", "branches": [{"condition": {"kind": "last_step_ok"}, "steps": [
                {"type": "call_workflow", "target": "prestige"}]}]},
        ]}
        workflows_now = {"auto_prestige": auto, "prestige": PRESTIGE_WF}
        with mock.patch.object(state, "workflows", {"auto_prestige": {"enabled": True}}), \
                mock.patch.object(cfg_wf, "WORKFLOWS", workflows_now), \
                mock.patch.object(workflows, "_prestige_check_xp", lambda *a, **k: True), \
                mock.patch.object(workflows, "_saved_target_enabled", lambda: ""):
            result = workflows._run_workflow("auto_prestige", auto)
        self.assertEqual(result, "ok")
        self.assertEqual(len(self.taps), 2)          # Prestige (arm) + Confirm
        self.assertFalse(self.refused(), self.logs)


class TriggerInterlockTests(_Engine):
    def test_5_auto_prestige_trigger_is_refused_while_auto_is_off(self):
        with mock.patch.object(cfg_wf, "WORKFLOWS", {"auto_prestige": {"steps": []}}):
            self.assertFalse(workflows.queue_run("auto_prestige", source="watcher prestige_level"))
        self.assertEqual(workflows._triggers, {})
        self.assertTrue(any("'auto_prestige' trigger by watcher prestige_level refused:" in m
                            for m in self.logs), self.logs)

    def test_5_missing_entry_refuses_too(self):
        with mock.patch.object(cfg_wf, "WORKFLOWS", {"auto_prestige": {"steps": []}}), \
                mock.patch.object(state, "workflows", {}):
            self.assertFalse(workflows.queue_run("auto_prestige", source="test"))
        self.assertEqual(workflows._triggers, {})


class TriggerStepInterlockTests(_Engine):
    def test_trigger_workflow_prestige_targets_are_refused_while_not_allowed(self):
        targets = {"prestige": {"steps": []}, "auto_prestige": {"steps": []}}
        for workflows_now in ({"auto_prestige": {"enabled": False}}, {}):
            for target in ("prestige", "auto_prestige"):
                with self.subTest(workflows=workflows_now, target=target):
                    self.logs.clear()
                    with mock.patch.object(state, "workflows", copy.deepcopy(workflows_now)), \
                            mock.patch.object(cfg_wf, "WORKFLOWS", targets):
                        self.assertFalse(workflows._step_trigger_workflow(
                            {"type": "trigger_workflow", "target": target}, {}))
                    self.assertEqual(workflows._triggers, {})
                    self.assertTrue(self.refused(), self.logs)

    def test_trigger_workflow_prestige_is_queued_while_allowed(self):
        with mock.patch.object(state, "workflows", {"auto_prestige": {"enabled": True}}), \
                mock.patch.object(cfg_wf, "WORKFLOWS", {"prestige": {"steps": []}}):
            self.assertTrue(workflows._step_trigger_workflow(
                {"type": "trigger_workflow", "target": "prestige"}, {}))
        self.assertIn("prestige", workflows._triggers)


class LevelWatcherFactsTests(unittest.TestCase):
    """PR 4: the level watcher is the one digit reader; prestige_level only
    compares the run tracker snapshot and the strategy target."""

    def setUp(self):
        run_tracker.reset_for_tests()
        self.addCleanup(run_tracker.reset_for_tests)
        p = mock.patch.object(run_tracker, "_save")
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(run_tracker, "reset_features")
        p.start()
        self.addCleanup(p.stop)
        for name, value in (("current_level", None), ("current_level_ts", 0.0),
                            ("detect_level_enabled", True)):
            p = mock.patch.object(state, name, value)
            p.start()
            self.addCleanup(p.stop)

    def _strategy(self, target=137):
        current = mock.Mock()
        current.prestige.mode_level = target
        return mock.patch.object(strategy, "current", return_value=current)

    @staticmethod
    def _frame(ts=100.0):
        return make_frame(np.zeros((1600, 900), dtype=np.uint8), ts=ts)

    def test_level_and_prestige_watchers_note_a_frame_once(self):
        with mock.patch.object(detect_level, "parse_level", return_value=(137, "")) as parsed, \
                mock.patch.object(run_tracker, "note_level") as noted, \
                mock.patch.object(detect_level, "_record_xp") as xp, \
                mock.patch.object(detect_level, "_last_xp_record_ts", None), \
                mock.patch.object(prestige_gate, "prestige_allowed", return_value=(True, "")), \
                self._strategy(), \
                mock.patch.object(run_tracker, "snapshot",
                                  return_value={"best_level": 137, "run_s": 700.0}):
            frame = self._frame()
            self.assertIsNone(detect_level.level_detect(frame))
            self.assertIsNotNone(detect_level.prestige_level_detect(frame))
        parsed.assert_called_once()
        noted.assert_called_once_with(137, 100.0)
        xp.assert_called_once()
        self.assertEqual(state.current_level, 137)

    def test_one_misread_does_not_start_prestige(self):
        with mock.patch.object(detect_level, "_record_xp"), \
                mock.patch.object(detect_level, "_last_xp_record_ts", None), \
                mock.patch.object(detect_level, "parse_level",
                                  side_effect=[(120, ""), (121, ""), (122, ""), (999, "")]), \
                mock.patch.object(prestige_gate, "prestige_allowed", return_value=(True, "")), \
                self._strategy():
            for ts in (100.0, 200.0, 1000.0, 1003.0):
                detect_level.level_detect(self._frame(ts))
            self.assertEqual(state.current_level, 999)
            self.assertIsNone(detect_level.prestige_level_detect(self._frame(1003.0)))
            self.assertLess(run_tracker.snapshot()["best_level"], 137)

    def test_stale_level_does_not_start_prestige(self):
        with mock.patch.object(state, "current_level", 137), \
                mock.patch.object(state, "current_level_ts", 100.0), \
                mock.patch.object(prestige_gate, "prestige_allowed", return_value=(True, "")), \
                self._strategy(), \
                mock.patch.object(run_tracker, "snapshot",
                                  return_value={"best_level": 137, "run_s": 900.0}):
            self.assertIsNotNone(detect_level.prestige_level_detect(self._frame(220.0)))
            self.assertIsNone(detect_level.prestige_level_detect(self._frame(221.0)))

    def test_failed_read_keeps_the_level_then_clears_after_120_s(self):
        with mock.patch.object(state, "current_level", 137), \
                mock.patch.object(state, "current_level_ts", 100.0), \
                mock.patch.object(detect_level, "parse_level", return_value=(None, "unreadable")), \
                mock.patch.object(detect_level, "_log"):
            detect_level.level_detect(self._frame(150.0))
            self.assertEqual(state.current_level, 137)
            detect_level.level_detect(self._frame(221.0))
            self.assertIsNone(state.current_level)

    def test_mark_prestige_clears_the_level_at_once(self):
        with mock.patch.object(state, "current_level", 137), \
                mock.patch.object(state, "current_level_ts", 50.0):
            run_tracker.mark_prestige()
            self.assertIsNone(state.current_level)
            self.assertEqual(state.current_level_ts, 0.0)

    def test_a_confirmed_level_drop_clears_the_level_at_once(self):
        with mock.patch.object(state, "current_level", 137), \
                mock.patch.object(state, "current_level_ts", 300.0):
            run_tracker.note_level(120, 100.0)
            run_tracker.note_level(121, 200.0)
            run_tracker.note_level(122, 300.0)
            run_tracker.note_level(30, 400.0)
            run_tracker.note_level(45, 500.0)
            run_tracker.note_level(60, 600.0)
            self.assertIsNone(state.current_level)
            self.assertEqual(state.current_level_ts, 0.0)


class LevelFreshnessReadersTest(unittest.TestCase):
    """Every reader applies the one 120 s rule (PR #140 review P2): an old
    reading is unknown, whether the game is running, on a menu or after a
    failed capture, with no per-reader special case."""

    def setUp(self):
        run_tracker.reset_for_tests()
        self.addCleanup(run_tracker.reset_for_tests)
        p = mock.patch.object(run_tracker, "_save")
        p.start()
        self.addCleanup(p.stop)
        self.now = time.time()
        for name, value in (("current_level", 137), ("current_level_ts", self.now - 121.0),
                            ("detect_level_enabled", True), ("game_running", False)):
            p = mock.patch.object(state, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_the_rule_keeps_the_level_through_120_s_then_returns_none(self):
        with mock.patch.object(state, "current_level", 42), \
                mock.patch.object(state, "current_level_ts", 100.0):
            self.assertEqual(detect_level.current_level(220.0), 42)
            self.assertIsNone(detect_level.current_level(220.1))
            self.assertIsNone(detect_level.current_level())

    def test_workflow_conditions_false_for_an_old_level(self):
        self.assertEqual(workflows._cond_level({"value": 137}, "level_eq", None), (False, False))
        with mock.patch.object(state, "current_level_ts", self.now):
            self.assertEqual(workflows._cond_level({"value": 137}, "level_eq", None), (True, False))

    def test_prestige_due_uses_the_rule(self):
        run_tracker._run.update(run_start_ts=self.now - 2000.0, best_level=137,
                                last_levelup_ts=self.now - 1000.0)
        due, why = run_tracker.prestige_due(now=self.now)
        self.assertFalse(due)
        self.assertIn("no recent level reading", why)
        with mock.patch.object(state, "current_level_ts", self.now):
            self.assertTrue(run_tracker.prestige_due(now=self.now)[0])

    def test_prestige_level_watcher_ignores_an_old_level(self):
        current = mock.Mock()
        current.prestige.mode_level = 137
        with mock.patch.object(prestige_gate, "prestige_allowed", return_value=(True, "")), \
                mock.patch.object(strategy, "current", return_value=current), \
                mock.patch.object(run_tracker, "snapshot",
                                  return_value={"best_level": 137, "run_s": 900.0}):
            frame = make_frame(np.zeros((1600, 900), dtype=np.uint8), ts=self.now)
            self.assertIsNone(detect_level.prestige_level_detect(frame))
            with mock.patch.object(state, "current_level_ts", self.now):
                self.assertIsNotNone(detect_level.prestige_level_detect(frame))

    def test_prestige_hold_passes_unknown_level_for_an_old_reading(self):
        from features import prestige_hold
        with mock.patch.object(prestige_hold, "buff_reasons", return_value=([], "test")), \
                mock.patch.object(prestige_hold, "xp_reason", return_value="") as xp:
            self.assertEqual(prestige_hold.reasons_now(self.now), ([], "test"))
            self.assertIsNone(xp.call_args.kwargs["level"])
            with mock.patch.object(state, "current_level_ts", self.now):
                prestige_hold.reasons_now(self.now)
            self.assertEqual(xp.call_args.kwargs["level"], 137)

    def test_state_builder_reports_an_old_level_as_none(self):
        from web import state_builder
        d = state_builder.build_state_dict()
        self.assertIsNone(d["detect_level"]["current"])
        with mock.patch.object(state, "current_level_ts", time.time()):
            d = state_builder.build_state_dict()
        self.assertEqual(d["detect_level"]["current"], 137)


class WatcherInterlockTests(_Engine):
    def test_6_level_watcher_is_silent_while_auto_prestige_is_off(self):
        img = np.zeros((1600, 900), dtype=np.uint8)
        with mock.patch.object(s, "FLOOR_PRIORITY", "happybot", create=True), \
                mock.patch.object(s, "HAPPYBOT_PRESTIGE_LEVEL", 137, create=True), \
                mock.patch.object(state, "current_level", 200), \
                mock.patch.object(state, "current_level_ts", 100.0), \
                mock.patch.object(run_tracker, "snapshot",
                                  return_value={"best_level": 200, "run_s": 900.0}):
            self.assertIsNone(detect_level.prestige_level_detect(make_frame(img)))
            with mock.patch.object(state, "workflows", {"auto_prestige": {"enabled": True}}):
                self.assertIsNotNone(detect_level.prestige_level_detect(make_frame(img)))

    def test_17_the_level_watcher_only_queues_the_check(self):
        """Phase 5: the earlier check is the only thing that watcher may add.
        Its detect queues nothing itself, and its fire asks for auto_prestige
        (the check), never the prestige workflow; no watcher triggers
        `prestige` at all, so the old path is unchanged and can only be
        shortened, not extended."""
        from features import watch_list, watchers
        from core.frames import Frame
        from config import config_workflows as cw
        w = watch_list.get("prestige_level")
        self.assertFalse(hasattr(w, "trigger"))
        self.assertEqual(cw.WORKFLOWS["prestige"]["triggers"], [])
        auto = next(t for t in cw.WORKFLOWS["auto_prestige"]["triggers"]
                    if t.get("watcher") == "prestige_level")
        self.assertEqual((auto["priority"], auto["expires_s"], auto["cooldown_s"]),
                         ("urgent", 60.0, 45.0))
        img = np.zeros((1600, 900), dtype=np.uint8)
        with mock.patch.object(s, "FLOOR_PRIORITY", "happybot", create=True), \
                mock.patch.object(s, "HAPPYBOT_PRESTIGE_LEVEL", 137, create=True), \
                mock.patch.object(state, "current_level", 200), \
                mock.patch.object(state, "current_level_ts", 100.0), \
                mock.patch.object(run_tracker, "snapshot",
                                  return_value={"best_level": 200, "run_s": 900.0}), \
                mock.patch.object(state, "workflows", {"auto_prestige": {"enabled": True}}), \
                mock.patch.object(workflows, "queue_run") as queued:
            hint = detect_level.prestige_level_detect(make_frame(img))
        self.assertIsNotNone(hint)
        queued.assert_not_called()
        frame = Frame(img, img, True, 9_999.9, 10_000.0)
        with mock.patch.object(state, "game_running", True), \
                mock.patch.object(w, "check", return_value=hint), \
                mock.patch.object(workflows, "queue_run", return_value=True) as queued, \
                mock.patch.object(workflows, "_wf_auto_enabled", return_value=True), \
                mock.patch.object(workflows, "_automation_paused", return_value=False), \
                mock.patch.object(state, "workflows", {"auto_prestige": {"enabled": True}}), \
                mock.patch.object(watchers, "bot_log", lambda *a, **k: None):
            watchers.run([w], frame, now=10_000.0)
        queued.assert_called_once()
        self.assertEqual(queued.call_args.args[0], "auto_prestige")
        self.assertEqual(queued.call_args.kwargs["source"], "watcher prestige_level")

    def test_18_the_table_is_never_for_every_never_preset(self):
        """Phase 5, plan section 2.3 case 13 (now 18: the store-arming review
        took 13-16): every never preset must answer never over a grid of
        level, run time, XP stall, Exp stock and target hold. A literal
        prestiging tuple keeps a new preset from passing silently."""
        prestiging = ("prestige", "pets", "happybot")
        checked = 0
        for name in strategies.PRESET_NAMES:
            record = strategy._record({"active": name, "overrides": {}})
            if record.prestige.rule != "never":
                self.assertIn(name, prestiging)
                continue
            for best, run, stall, exp, held in itertools.product(
                    (0, 159, 160, 185, 200), (None, 599.0, 600.0),
                    (None, 119.0, 1799.0, 1800.0), (None, 59, 60, 900), ("", "Jungle")):
                b = prestige.Beliefs(target_hold=held, best_level=best, run_s=run, stall_s=stall,
                                     exp_stock=exp, now=1_000_000.0)
                result, why = prestige.decide(b, record)
                self.assertEqual(result, prestige.NEVER, (name, b))
                self.assertIn("never", why)
                checked += 1
        self.assertGreater(checked, 0)


class FailClosedTests(_Engine):
    def test_missing_key_or_non_bool_or_exception_means_not_allowed(self):
        class Broken:
            def get(self, _key):
                raise RuntimeError("boom")

        for workflows_now in ({}, {"auto_prestige": {}}, {"auto_prestige": {"enabled": "true"}},
                              {"auto_prestige": {"enabled": 1}}, Broken()):
            with self.subTest(workflows_now=workflows_now):
                with mock.patch.object(state, "workflows", workflows_now):
                    allowed, why = prestige_gate.prestige_allowed()
                self.assertFalse(allowed)
                self.assertTrue(why)


class StrategyAdapterTests(unittest.TestCase):
    """Phase 1 prestige safety (plan section 2.3, cases 8 and 9)."""

    def apply_fixture(self, stack, data):
        for section in ("floors", "arbiter"):
            for key, value in (data.get(section) or {}).items():
                stack.enter_context(mock.patch.object(s, key, value, create=True))
        workflows_now = {name: {"enabled": value} for name, value in (data.get("workflows") or {}).items()}
        stack.enter_context(mock.patch.object(state, "workflows", workflows_now, create=True))

    def test_8_live_config_fixture_is_deep_with_a_never_rule(self):
        data = json.loads(DATA.read_text(encoding="utf-8"))
        with contextlib.ExitStack() as stack:
            self.apply_fixture(stack, data)
            record = strategy.current()
        self.assertEqual(record.name, "deep")
        self.assertEqual(record.prestige.rule, "never")
        self.assertEqual(record.floor_mode, "veinmorph")

    def test_9_rule_is_never_unless_auto_prestige_is_on(self):
        modes = ("progression", "stars", "contracts", "leveling", "veinmorph", "pets", "happybot")
        switches = (("on", {"auto_prestige": {"enabled": True}}),
                    ("off", {"auto_prestige": {"enabled": False}}),
                    ("missing", {}))
        for mode in modes:
            for label, workflows_now in switches:
                with self.subTest(mode=mode, auto_prestige=label), \
                        mock.patch.object(s, "FLOOR_PRIORITY", mode, create=True), \
                        mock.patch.object(s, "PETS_PRESTIGE_LEVEL", 163, create=True), \
                        mock.patch.object(s, "HAPPYBOT_PRESTIGE_LEVEL", 137, create=True), \
                        mock.patch.object(s, "PRESTIGE_TARGET_LEVEL", 0, create=True), \
                        mock.patch.object(state, "workflows", workflows_now, create=True):
                    record = strategy.current()
                self.assertEqual(record.floor_mode, mode)
                if label == "on":
                    self.assertNotEqual(record.prestige.rule, "never")
                else:
                    self.assertEqual(record.prestige.rule, "never")


class StoreMigrationSafetyTests(unittest.TestCase):
    """Phase 2 prestige safety (plan section 2.3, cases 10 to 12)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="strategy-migration-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        isolate_temp(self, "prestige-migration-")
        (self.root / "config").mkdir()
        self.path = self.root / "config" / "user_settings.json"
        self.data = json.loads(DATA.read_text(encoding="utf-8"))
        self.warnings = []
        self.mirrors = []
        for p in (mock.patch.object(strategy, "BASE_DIR", self.root),
                  mock.patch.object(strategy, "_fallback_section", None),
                  mock.patch.object(strategy, "_warn", self.warnings.append),
                  mock.patch.object(strategy, "_log_change", lambda record: None),
                  mock.patch.object(workflows, "saved_auto_raw",
                                    lambda: self.data["workflows"]),
                  mock.patch.object(workflows, "apply_policy_switch",
                                    lambda slug, enabled, log=True, persist=True:
                                    self.mirrors.append(slug))):
            p.start()
            self.addCleanup(p.stop)
        for section in ("floors", "arbiter"):
            for key, value in (self.data.get(section) or {}).items():
                p = mock.patch.object(s, key, value, create=True)
                p.start()
                self.addCleanup(p.stop)
        strategy._invalidate_store()
        self.addCleanup(strategy._invalidate_store)

    def write(self, doc):
        self.path.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")

    def test_10_the_live_fixture_migrates_to_deep_with_a_never_rule(self):
        before = dict(self.data["floors"])
        self.write({"floors": before})
        strategy.ensure_store()
        record = strategy.current()
        self.assertEqual((record.name, record.prestige.rule), ("deep", "never"))
        self.assertEqual(record.floor_mode, "veinmorph")
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        # Phase 6 retired these from the settings model; since S4 of
        # docs/SIMPLIFY_PLAN.md they leave the file too, once the store that
        # was seeded from them is saved. The backup keeps the old document.
        self.assertNotIn("floors", saved)
        self.assertEqual(saved["strategy"]["active"], "deep")
        backups = list(self.path.parent.glob("user_settings.json.phase6-*.bak"))
        self.assertEqual(len(backups), 1, backups)
        self.assertEqual(json.loads(backups[0].read_text(encoding="utf-8"))["floors"], before)
        # The store alone is the source now: a restart on the cleaned file
        # reads the same never-prestige record.
        strategy._invalidate_store()
        strategy.ensure_store()
        again = strategy.current()
        self.assertEqual((again.name, again.prestige.rule, again.floor_mode),
                         ("deep", "never", "veinmorph"))
        self.assertTrue(any(m.startswith("[STRATEGY] migration:") for m in self.warnings),
                        self.warnings)
        # The migration mirrors all six switches, and with persist on (CR F6).
        self.assertEqual(set(self.mirrors), set(strategy.POLICY_SWITCHES))

    def test_11_empty_missing_and_corrupt_files_still_cannot_prestige(self):
        cases = (("empty", {}), ("missing", None), ("corrupt", "{not json"))
        for label, content in cases:
            with self.subTest(file=label):
                self.path.unlink(missing_ok=True)
                if content is not None:
                    self.write(content)
                self.warnings.clear()
                strategy._fallback_section = None
                strategy._invalidate_store()
                strategy.ensure_store()
                self.assertEqual(strategy.current().prestige.rule, "never")
                self.assertTrue(any(m.startswith("[STRATEGY] migration:") for m in self.warnings),
                                self.warnings)
                if label == "corrupt":
                    self.assertEqual(self.path.read_text(encoding="utf-8"), "{not json")
                else:
                    self.assertIn("strategy", json.loads(self.path.read_text(encoding="utf-8")))

    def test_12_every_preset_is_never_unless_it_is_listed_here(self):
        # A literal tuple on purpose: a new prestiging preset needs a test change.
        prestiging = ("prestige", "pets", "happybot")
        for name in strategies.PRESET_NAMES:
            with self.subTest(preset=name):
                rule = strategies.preset(name)["prestige.rule"]
                self.assertEqual(rule != "never", name in prestiging)
                self.assertEqual(strategy._record({"active": name, "overrides": {}}).prestige.rule,
                                 rule)
        self.assertEqual(strategy._record({"active": "nope", "overrides": {}}).prestige.rule,
                         "never")


class StoreArmingSafetyTests(unittest.TestCase):
    """Review follow-up 2 (plan section 2.3, cases 13 to 16): every dashboard
    path that can arm prestige asks the owner first, and a raw `prestige.rule`
    in the file cannot arm it (the arming marker and a prestiging preset do;
    see test_14)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="strategy-arming-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        isolate_temp(self, "prestige-arming-")
        (self.root / "config").mkdir()
        self.path = self.root / "config" / "user_settings.json"
        self.warnings = []
        self.mirrors = []
        for p in (mock.patch.object(strategy, "BASE_DIR", self.root),
                  mock.patch.object(strategy, "_fallback_section", None),
                  mock.patch.object(strategy, "_warn", self.warnings.append),
                  mock.patch.object(strategy, "_log_change", lambda record: None),
                  # The migration must not read a developer's saved switches
                  # (review follow-up 5, CR F11): an empty mapping is the
                  # missing-file case.
                  mock.patch.object(workflows, "saved_auto_raw", lambda: {}),
                  mock.patch.object(workflows, "apply_policy_switch",
                                    lambda slug, enabled, log=True, persist=True:
                                    self.mirrors.append(slug))):
            p.start()
            self.addCleanup(p.stop)
        strategy._invalidate_store()
        self.addCleanup(strategy._invalidate_store)

    def write(self, doc):
        self.path.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")

    def test_13_switching_to_an_armed_preset_asks_first(self):
        # The leveling preset carries the owner's earlier arming as an
        # override: its effective rule, not its base rule, is what the switch
        # judges. (The `farm` preset this test used went with Grainbow, PR 1
        # of docs/COMBO_ROWS_PLAN.md; leveling has the same base rule, never.)
        from config.user_overrides import save_strategy_section
        save_strategy_section(self.root, {"active": "deep", "overrides": {
            "leveling": {strategies.ARMED_KEY: True}}})
        result = strategy.set_active("leveling")
        self.assertTrue(result.get("needs_confirm"), result)
        self.assertEqual((result["rule"], result["at_level"]), ("xp", 0))
        self.assertEqual(strategy.payload()["active"], "deep")       # nothing changed
        self.assertEqual(strategy.set_active("leveling", confirm=True)["active"], "leveling")
        self.assertEqual(strategy.current().prestige.rule, "xp")
        # The committed switch mirrors all five policy switches (CR F6).
        self.assertEqual(sorted(self.mirrors), sorted(strategy.POLICY_SWITCHES))

    def test_14_a_file_cannot_arm_prestige(self):
        self.write({"strategy": {"active": "deep", "overrides": {
            "deep": {"prestige.rule": "level"}}}})
        self.assertEqual(strategy.current().prestige.rule, "never")
        self.assertTrue(any("Auto-Prestige" in w for w in self.warnings), self.warnings)
        self.write({"strategy": {"active": "happybot", "overrides": {
            "happybot": {"prestige.rule": "sometimes"}}}})
        self.assertEqual(strategy.current().prestige.rule, "never")  # not the preset default
        self.assertTrue(any("using never" in w for w in self.warnings), self.warnings)

    def test_15_reset_all_that_would_arm_asks_first(self):
        from config.user_overrides import save_strategy_section
        save_strategy_section(self.root, {"active": "pets", "overrides": {
            "pets": {"prestige.rule": "never"}}})
        self.assertEqual(strategy.current().prestige.rule, "never")
        result = strategy.reset_all()
        self.assertTrue(result.get("needs_confirm"), result)
        self.assertEqual((result["rule"], result["at_level"]), ("level", 160))
        self.assertEqual(strategy.current().prestige.rule, "never")  # nothing changed
        self.mirrors.clear()
        strategy.reset_all(confirm=True)
        self.assertEqual(strategy.current().prestige.rule, "level")
        self.assertEqual(sorted(self.mirrors), sorted(strategy.POLICY_SWITCHES))

    def test_16_a_store_removed_after_init_stays_never(self):
        strategy.ensure_store()
        self.assertEqual(strategy.current().prestige.rule, "never")
        self.path.unlink()
        strategy._invalidate_store()
        record = strategy.current()
        self.assertEqual((record.name, record.prestige.rule), ("deep", "never"))
        self.assertEqual(record, strategy.Strategy())


class NoDeviceTests(unittest.TestCase):
    def test_7_adb_raises_before_any_subprocess(self):
        with mock.patch.dict(os.environ, {"OBELISK_NO_DEVICE": "1"}), \
                mock.patch.object(adb_helper.subprocess, "run") as run:
            with self.assertRaises(RuntimeError) as caught:
                adb_helper.adb("shell", "input", "tap", "1", "1")
        self.assertIn("OBELISK_NO_DEVICE", str(caught.exception))
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
