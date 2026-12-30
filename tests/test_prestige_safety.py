"""Prestige safety (docs/ARCHITECTURE_IMPLEMENTATION_PLAN.md section 2.3,
phase 0 cases 1 to 7; cases 19 to 24 are the limits of docs/SIMPLIFY_PLAN.md
S2: every new limit defaults to never and is due only when it is set, the
rule allows a prestige and its fact is fresh).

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
from features.policy import strategy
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
        current = strategy.Strategy(prestige=strategy.Prestige(rule="level", at_level=target))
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
        current = strategy.Strategy(prestige=strategy.Prestige(rule="level", at_level=137))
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

    def test_18_every_never_preset_is_never_over_the_whole_grid(self):
        """Phase 5, plan section 2.3 case 13 (now 18: the store-arming review
        took 13-16): every never preset must answer never over a grid of
        level, run time, XP stall, Exp stock and target hold. A literal
        prestiging tuple keeps a new preset from passing silently.

        Until docs/SIMPLIFY_PLAN.md S2 this asked the shadow table
        (features/policy/prestige.py, deleted there). It now asks the live
        path the same question: whatever the check step answers on the grid,
        the interlock refuses, the level watcher is silent, no limit is due
        and the auto_prestige steps tap nothing."""
        prestiging = ("prestige", "pets", "happybot")
        auto = {"steps": copy.deepcopy(cfg_wf.WORKFLOWS["auto_prestige"]["steps"])}
        self.patch(cfg_wf, "WORKFLOWS", {"auto_prestige": auto, "prestige": PRESTIGE_WF})
        self.patch(workflows, "_saved_target_enabled", lambda: "")
        img = np.zeros((1600, 900), dtype=np.uint8)
        checked = 0
        for name in strategies.PRESET_NAMES:
            record = strategy._record({"active": name, "overrides": {}})
            if record.prestige.rule != "never":
                self.assertIn(name, prestiging)
                continue
            # The same preset with both limits long reached is still never.
            limited = strategy._record({"active": name, "overrides": {
                name: {"prestige.after_minutes": 1, "prestige.at_floor": 1}}})
            self.assertEqual(limited.prestige.rule, "never")
            for record in (record, limited):
                for best, run, stall, exp, held in itertools.product(
                        (0, 159, 160, 185, 200), (None, 599.0, 600.0),
                        (None, 119.0, 1799.0, 1800.0), (None, 59, 60, 900), ("", "Jungle")):
                    snap = {"best_level": best, "run_s": run, "stall_s": stall}
                    facts = prestige_gate.LimitFacts(run_s=run, run_followed=True,
                                                     deepest_floor=120, floor_exact=True)
                    self.taps.clear()
                    with mock.patch.object(strategy, "current", return_value=record), \
                            mock.patch.object(run_tracker, "snapshot", return_value=snap), \
                            mock.patch.object(workflows, "_exp_stock", return_value=exp), \
                            mock.patch.object(state, "target_hold", held), \
                            mock.patch.object(state, "current_level", best or None), \
                            mock.patch.object(state, "current_level_ts", time.time()), \
                            mock.patch.object(prestige_gate, "limit_facts", return_value=facts), \
                            mock.patch.object(workflows, "_prestige_hold",
                                              lambda due, why, wf, hard=False: (due, why)):
                        self.assertFalse(prestige_gate.prestige_allowed()[0], (name, snap))
                        self.assertEqual(prestige_gate.limits_due(record.prestige, facts),
                                         (False, ""), (name, snap))
                        self.assertEqual(prestige_gate.early_check_level(record.prestige), 0)
                        self.assertIsNone(detect_level.prestige_level_detect(make_frame(img)))
                        workflows._run_workflow("auto_prestige", auto)
                    self.assertEqual(self.taps, [], (name, snap, held))
                    checked += 1
        self.assertGreater(checked, 0)


class LimitTests(_Engine):
    """docs/SIMPLIFY_PLAN.md S2: "After minutes" and "At floor". Each defaults
    to never and is due only when it is set, the rule allows a prestige and
    its fact is fresh."""

    FRESH = prestige_gate.LimitFacts(run_s=86_400.0, run_followed=True,
                                     deepest_floor=120, floor_exact=True)

    @staticmethod
    def _prestige(**fields):
        return strategy.Prestige(**{"rule": "level", "at_level": 160, **fields})

    def test_19_every_preset_has_both_limits_off_and_off_is_never(self):
        """The defaults: no preset sets a limit, the conservative record has
        none, and an unset limit is not due on any fact, however old the run
        and however deep the floor."""
        self.assertEqual((strategy.Prestige().after_minutes, strategy.Prestige().at_floor), (0, 0))
        for name in strategies.PRESET_NAMES:
            fields = strategies.preset(name)
            self.assertEqual((fields["prestige.after_minutes"], fields["prestige.at_floor"]),
                             (0, 0), name)
            record = strategy._record({"active": name, "overrides": {}})
            self.assertEqual((record.prestige.after_minutes, record.prestige.at_floor), (0, 0), name)
            for run, fresh, deepest, exact in itertools.product(
                    (None, 0.0, 86_400.0, 1e9), (False, True), (None, 1, 120, 999), (False, True)):
                facts = prestige_gate.LimitFacts(run_s=run, run_followed=fresh,
                                                 deepest_floor=deepest, floor_exact=exact)
                self.assertEqual(prestige_gate.limits_due(record.prestige, facts, 300.0),
                                 (False, ""), (name, facts))
        # A value that is not a positive whole number is off as well.
        for bad in (None, "", "240", -5, 1.5, True, float("nan"), [240]):
            for key in ("after_minutes", "at_floor"):
                p = strategy.Prestige(rule="level", at_level=160, **{key: bad})
                self.assertEqual(prestige_gate.limits_due(p, self.FRESH), (False, ""), (key, bad))

    def test_20_after_minutes_needs_the_run_age_and_a_level_reading_of_this_run(self):
        p = self._prestige(after_minutes=240)
        f = prestige_gate.LimitFacts
        for facts, want in (
                (f(run_s=240 * 60.0, run_followed=True), True),
                (f(run_s=240 * 60.0 - 1, run_followed=True), False),      # not yet
                (f(run_s=None, run_followed=True), False),                # run not tracked
                (f(run_s=1e9, run_followed=False), False),                # no level reading of this run
                (f(run_s=-5.0, run_followed=True), False),
                (f(run_s="900000", run_followed=True), False),
                (f(run_s=True, run_followed=True), False),
                (f(run_s=1e9, run_followed="yes"), False),
                (f(), False)):
            with self.subTest(facts=facts):
                due, why = prestige_gate.limits_due(p, facts)
                self.assertIs(due, want, why)
                self.assertIn("after 240 min" if facts.run_followed is True else "limit not checked", why)
        # The floor facts play no part in the time limit, and the XP rule
        # takes the limit like the level rule does.
        self.assertTrue(prestige_gate.limits_due(
            strategy.Prestige(rule="xp", after_minutes=240), f(run_s=14_400.0, run_followed=True))[0])

    def test_21_at_floor_needs_the_deepest_floor_an_exact_floor_and_the_minimum_run(self):
        p = self._prestige(at_floor=96)
        f = prestige_gate.LimitFacts
        for facts, want in (
                (f(run_s=900.0, run_followed=True, deepest_floor=96, floor_exact=True), True),
                (f(run_s=900.0, run_followed=True, deepest_floor=120, floor_exact=True), True),
                (f(run_s=900.0, run_followed=True, deepest_floor=95, floor_exact=True), False),   # not yet
                (f(run_s=900.0, run_followed=True, deepest_floor=None, floor_exact=True), False), # never read
                (f(run_s=900.0, run_followed=True, deepest_floor=0, floor_exact=True), False),
                (f(run_s=900.0, run_followed=True, deepest_floor=120, floor_exact=False), False), # stale floor
                (f(run_s=900.0, run_followed=True, deepest_floor="120", floor_exact=True), False),
                (f(run_s=900.0, run_followed=True, deepest_floor=True, floor_exact=True), False),
                (f(run_s=None, run_followed=True, deepest_floor=120, floor_exact=True), False),   # run not tracked
                (f(run_s=299.0, run_followed=True, deepest_floor=120, floor_exact=True), False),  # under min_run_s
                (f(), False)):
            with self.subTest(facts=facts):
                due, why = prestige_gate.limits_due(p, facts, min_run_s=300.0)
                self.assertIs(due, want, why)
                self.assertIn("at floor 96" if facts.run_followed is True else "limit not checked", why)
        # The deepest floor is a per-run number too: without a level reading
        # of this run it is not trusted either (review of PR #300).
        due, why = prestige_gate.limits_due(
            p, f(run_s=900.0, run_followed=False, deepest_floor=120, floor_exact=True), 300.0)
        self.assertFalse(due)
        self.assertIn("limit not checked", why)

    def test_22_a_limit_never_overrides_the_switch_and_errors_are_never(self):
        for rule in ("never", "sometimes", "", None, 1):
            p = strategy.Prestige(rule=rule, at_level=160, after_minutes=1, at_floor=1)
            self.assertEqual(prestige_gate.limits_due(p, self.FRESH), (False, ""), rule)
        p = self._prestige(after_minutes=1, at_floor=1)
        # No record, a record without the fields, facts that cannot be read.
        self.assertEqual(prestige_gate.limits_due(None, self.FRESH), (False, ""))
        self.assertEqual(prestige_gate.limits_due(object(), self.FRESH), (False, ""))
        due, why = prestige_gate.limits_due(p, object())
        self.assertFalse(due)
        self.assertIn("limit error", why)
        with mock.patch.object(prestige_gate, "limit_facts", side_effect=RuntimeError("boom")):
            due, why = prestige_gate.limits_due(p)
        self.assertFalse(due)
        self.assertIn("limit error", why)

    def test_23_the_live_facts_are_unknown_until_they_are_fresh(self):
        """`limit_facts` from the real modules: a level reading older than
        120 s, a stale or missing floor and an unread deepest floor are all
        unknown, and one part failing leaves the others readable."""
        from features import econ
        now = 1_000_000.0
        snap = {"best_level": 150, "run_s": 5000.0, "stall_s": 10.0}
        with mock.patch.object(run_tracker, "snapshot", return_value=snap), \
                mock.patch.object(run_tracker, "level_in_run", side_effect=lambda lv: lv >= 145), \
                mock.patch.object(state, "detect_level_enabled", True), \
                mock.patch.object(state, "current_level", 150), \
                mock.patch.object(state, "current_level_ts", now - 10.0), \
                mock.patch.object(state, "current_floor", 90, create=True), \
                mock.patch.object(state, "current_floor_stale", False, create=True), \
                mock.patch.object(econ, "deepest_floor", return_value=96):
            self.assertEqual(prestige_gate.limit_facts(now), prestige_gate.LimitFacts(
                run_s=5000.0, run_followed=True, deepest_floor=96, floor_exact=True))
            with mock.patch.object(state, "current_level_ts", now - 30.0):
                self.assertTrue(prestige_gate.limit_facts(now).run_followed)
            # Older than the limits' own 30 s: a reading from before a prestige
            # the bot did not see must not vouch for the run (PR #300 review).
            for old in (31.0, 121.0, -5.0):
                with mock.patch.object(state, "current_level_ts", now - old):
                    self.assertFalse(prestige_gate.limit_facts(now).run_followed, old)
            with mock.patch.object(state, "current_level_ts", now - 121.0):
                self.assertFalse(prestige_gate.limit_facts(now).run_followed)
            with mock.patch.object(state, "current_level", None):
                self.assertFalse(prestige_gate.limit_facts(now).run_followed)
            with mock.patch.object(state, "current_level", 3):      # fresh, but of another run
                self.assertFalse(prestige_gate.limit_facts(now).run_followed)
            with mock.patch.object(run_tracker, "level_in_run", side_effect=RuntimeError("boom")):
                self.assertFalse(prestige_gate.limit_facts(now).run_followed)
            with mock.patch.object(run_tracker, "level_in_run", return_value="yes"):
                self.assertFalse(prestige_gate.limit_facts(now).run_followed)
            with mock.patch.object(state, "current_floor_stale", True, create=True):
                self.assertFalse(prestige_gate.limit_facts(now).floor_exact)
            with mock.patch.object(state, "current_floor", None, create=True):
                self.assertFalse(prestige_gate.limit_facts(now).floor_exact)
            with mock.patch.object(econ, "deepest_floor", return_value=0):
                self.assertIsNone(prestige_gate.limit_facts(now).deepest_floor)
            with mock.patch.object(econ, "deepest_floor", side_effect=RuntimeError("boom")):
                facts = prestige_gate.limit_facts(now)
                self.assertEqual((facts.deepest_floor, facts.floor_exact), (None, False))
                self.assertEqual((facts.run_s, facts.run_followed), (5000.0, True))
            with mock.patch.object(run_tracker, "snapshot", side_effect=RuntimeError("boom")):
                self.assertIsNone(prestige_gate.limit_facts(now).run_s)
            with mock.patch.object(run_tracker, "snapshot", return_value={"run_s": None}):
                self.assertIsNone(prestige_gate.limit_facts(now).run_s)

    def test_23a_an_unseen_manual_prestige_does_not_lend_its_run_to_the_new_one(self):
        """Review of PR #300 (CodeRabbit, Codex P1): after a prestige the
        tracker was not told about, the first level readings are fresh at
        once while the tracker still times the old run, until three low
        readings confirm the drop. In that window neither limit may fire on
        the old run's age or deepest floor. Driven through the real run
        tracker."""
        from features import econ
        run_tracker.reset_for_tests()
        self.addCleanup(run_tracker.reset_for_tests)
        self.patch(run_tracker, "_save", lambda *a, **k: None)
        self.patch(run_tracker, "reset_features", lambda *a, **k: None)
        self.patch(state, "detect_level_enabled", True)
        self.patch(state, "current_floor", 1)
        self.patch(state, "current_floor_stale", False)
        self.patch(econ, "deepest_floor", lambda: 120)       # the old run's, not reset yet
        now = time.time()
        old = now - 20_000.0                                 # a run of more than 5 hours
        for i, level in enumerate((150, 151, 152)):
            run_tracker.note_level(level, old + i)
        run_tracker._run["run_start_ts"] = old
        p = self._prestige(after_minutes=240, at_floor=96)

        def read(level, ts):
            """One HUD reading as the level watcher records it."""
            state.current_level, state.current_level_ts = level, ts
            run_tracker.note_level(level, ts)

        self.patch(state, "current_level", 152)
        self.patch(state, "current_level_ts", now)
        best = run_tracker.snapshot()["best_level"]          # 151: the median of three readings
        self.assertTrue(run_tracker.level_in_run(152))
        self.assertTrue(run_tracker.level_in_run(best - 5))  # within the tracker's drop margin
        self.assertFalse(run_tracker.level_in_run(best - 6)) # what note_level counts as a drop
        self.assertFalse(run_tracker.level_in_run(None))
        self.assertTrue(prestige_gate.limits_due(p, prestige_gate.limit_facts(now), 300.0)[0])
        # The owner prestiges by hand; the HUD shows level 3, then 4.
        for step, level in enumerate((3, 4)):
            read(level, now + 1 + step)
            facts = prestige_gate.limit_facts(now + 1 + step)
            self.assertGreater(facts.run_s, 240 * 60)        # still the old run's clock
            self.assertFalse(facts.run_followed, (level, facts))
            due, why = prestige_gate.limits_due(p, facts, 300.0)
            self.assertFalse(due, why)
            self.assertIn("limit not checked", why)
        # The third low reading confirms the drop: a new run, a new clock.
        read(5, now + 3)
        self.assertLess(run_tracker.snapshot()["run_s"], 60.0)
        state.current_level, state.current_level_ts = 5, now + 4
        facts = prestige_gate.limit_facts(now + 4)
        self.assertTrue(facts.run_followed)
        self.assertFalse(prestige_gate.limits_due(p, facts, 300.0)[0])   # young run: nothing due
        # No tracked run at all: no level belongs to it.
        run_tracker.reset_for_tests()
        self.assertFalse(run_tracker.level_in_run(150))

    def test_23c_no_rule_decides_while_a_new_run_is_unconfirmed(self):
        """Review of PR #300 (Codex P1): the old run sits at its level, the
        owner prestiges by hand, and the first fresh readings are low while
        the tracker still holds the old best. Neither the level watcher nor
        the check step (level rule at the cap, never held) may act on it."""
        run_tracker.reset_for_tests()
        self.addCleanup(run_tracker.reset_for_tests)
        self.patch(run_tracker, "_save", lambda *a, **k: None)
        self.patch(run_tracker, "reset_features", lambda *a, **k: None)
        self.patch(state, "detect_level_enabled", True)
        self.patch(state, "workflows", {"auto_prestige": {"enabled": True}})
        self.patch(workflows, "_saved_target_enabled", lambda: "")
        self.patch(workflows, "_exp_stock", lambda: 900)
        self.patch(workflows, "_note_hit", lambda *a, **k: None)
        self.patch(workflows, "_prestige_hold", lambda due, why, wf, hard=False: (due, why))
        record = strategy.Strategy(prestige=strategy.Prestige(
            rule="level", at_level=160, latest_level=185))
        self.patch(strategy, "current", lambda: record)
        now = time.time()
        for i, level in enumerate((186, 186, 186)):
            run_tracker.note_level(level, now - 5000.0 + i)
        run_tracker._run["run_start_ts"] = now - 5000.0
        img = np.zeros((1600, 900), dtype=np.uint8)
        step = {"type": "prestige_check", "rule": "xp", "min_run_s": 300, "max_stall_s": 1800}

        def decide(level, ts):
            state.current_level, state.current_level_ts = level, ts
            hint = detect_level.prestige_level_detect(make_frame(img, ts=ts))
            workflows._last_click_template_missed = False
            self.logs.clear()
            workflows._step_prestige_check(step, {})
            return hint, not workflows._last_click_template_missed

        self.patch(state, "current_level", 186)
        self.patch(state, "current_level_ts", now)
        hint, due = decide(186, now)                       # the old run, really at the cap
        self.assertIsNotNone(hint)
        self.assertTrue(due, self.logs)
        for step_no, level in enumerate((2, 3)):            # after the manual prestige
            run_tracker.note_level(level, now + 1 + step_no)
            hint, due = decide(level, now + 1 + step_no)
            self.assertIsNone(hint, level)
            self.assertFalse(due, self.logs)
            self.assertTrue(any("new run is not confirmed" in m for m in self.logs), self.logs)
        run_tracker.note_level(4, now + 3)                  # third reading: the new run starts
        hint, due = decide(4, now + 3.5)
        self.assertIsNone(hint)
        self.assertFalse(due, self.logs)                    # level 4 of a young run
        self.assertFalse(any("not confirmed" in m for m in self.logs), self.logs)
        # An unreadable level is not a contradiction: the rules decide as before.
        self.assertFalse(run_tracker.drop_pending(None))
        run_tracker.reset_for_tests()
        self.assertFalse(run_tracker.drop_pending(3))       # no tracked run

    def test_23b_the_limit_check_uses_the_record_the_decision_read(self):
        """Review of PR #300: one decision reads one record. The level/XP
        path hands its record to the limit check; a preset switched in
        between must not lend its limit to the first preset's hard cap."""
        first = strategy.Strategy(prestige=strategy.Prestige(
            rule="level", at_level=160, latest_level=185))
        second = strategy.Strategy(prestige=strategy.Prestige(
            rule="level", at_level=160, after_minutes=1))
        snap = {"best_level": 150, "run_s": 15_000.0, "stall_s": 10.0}
        seen = []

        def limits(prestige, facts=None, min_run_s=0.0):
            seen.append(prestige)
            return False, ""
        workflows._last_click_template_missed = False
        with mock.patch.object(strategy, "current", side_effect=[first, second, second]), \
                mock.patch.object(run_tracker, "snapshot", return_value=snap), \
                mock.patch.object(workflows, "_exp_stock", return_value=900), \
                mock.patch.object(workflows, "_saved_target_enabled", lambda: ""), \
                mock.patch.object(workflows, "_prestige_hold",
                                  lambda due, why, wf, hard=False: (due, why)), \
                mock.patch.object(prestige_gate, "limits_due", limits):
            workflows._step_prestige_check({"type": "prestige_check", "rule": "xp"}, {})
        self.assertEqual(seen, [first.prestige])

    def _check(self, prestige, facts, snap, held="", hold=None, step=None):
        """The real prestige_check step on one strategy record; True when it
        says due."""
        record = strategy.Strategy(prestige=prestige)
        step = step or {"type": "prestige_check", "rule": "xp", "min_run_s": 300,
                        "max_stall_s": 1800}
        hold = hold or (lambda due, why, wf, hard=False: (due, why))
        workflows._last_click_template_missed = False
        with mock.patch.object(strategy, "current", return_value=record), \
                mock.patch.object(run_tracker, "snapshot", return_value=snap), \
                mock.patch.object(run_tracker, "predict_due", return_value=(False, "XP: not due")), \
                mock.patch.object(run_tracker, "prestige_due", return_value=(False, "stall: not due")), \
                mock.patch.object(workflows, "_exp_stock", return_value=900), \
                mock.patch.object(workflows, "_saved_target_enabled", lambda: ""), \
                mock.patch.object(workflows, "_live_target_hold", lambda: held), \
                mock.patch.object(workflows, "_note_hit", lambda *a, **k: None), \
                mock.patch.object(workflows, "_prestige_hold", hold), \
                mock.patch.object(prestige_gate, "limit_facts", return_value=facts):
            self.logs.clear()
            self.assertTrue(workflows._step_prestige_check(step, {}))
        return not workflows._last_click_template_missed

    def test_24_the_check_step_takes_a_limit_only_when_set_and_fresh(self):
        snap = {"best_level": 150, "run_s": 15_000.0, "stall_s": 10.0}   # below level 160
        fresh = prestige_gate.LimitFacts(run_s=15_000.0, run_followed=True,
                                         deepest_floor=96, floor_exact=True)
        unknown = prestige_gate.LimitFacts()
        for rule_fields in ({"rule": "level", "at_level": 160}, {"rule": "xp", "at_level": 0}):
            with self.subTest(rule=rule_fields["rule"]):
                P = lambda **k: strategy.Prestige(**{**rule_fields, **k})
                # Nothing set: not due, and the log line names no limit.
                self.assertFalse(self._check(P(), fresh, snap))
                self.assertFalse(any("limit" in m for m in self.logs), self.logs)
                # Each limit alone, reached: due, and the line says why.
                self.assertTrue(self._check(P(after_minutes=240), fresh, snap))
                self.assertTrue(any("after 240 min" in m and "DUE" in m for m in self.logs), self.logs)
                self.assertTrue(self._check(P(at_floor=96), fresh, snap))
                self.assertTrue(any("at floor 96" in m and "DUE" in m for m in self.logs), self.logs)
                # Set but not reached, or reached on facts that are unknown.
                self.assertFalse(self._check(P(after_minutes=251, at_floor=97), fresh, snap))
                self.assertFalse(self._check(P(after_minutes=240, at_floor=96), unknown, snap))
                # A target holds the prestige before any limit is read.
                self.assertFalse(self._check(P(after_minutes=240, at_floor=96), fresh, snap,
                                             held="Jungle"))
                # The buff hold still postpones a limit prestige, and it is an
                # ordinary hold (not the hard cap's).
                seen = []

                def hold(due, why, wf, hard=False):
                    seen.append((due, hard))
                    return False, f"{why}; held: star buff"
                self.assertFalse(self._check(P(after_minutes=240), fresh, snap, hold=hold))
                self.assertEqual(seen, [(True, False)])
                # A limit reader that fails is not a prestige.
                with mock.patch.object(prestige_gate, "limits_due", side_effect=RuntimeError("boom")):
                    self.assertFalse(self._check(P(after_minutes=240), fresh, snap))
        # The stall rule's path (a workflow without rule "xp") takes it too.
        stall_step = {"type": "prestige_check", "min_run_s": 300}
        self.assertFalse(self._check(strategy.Prestige(rule="xp"), fresh, snap, step=stall_step))
        self.assertTrue(self._check(strategy.Prestige(rule="xp", at_floor=96), fresh, snap,
                                    step=stall_step))
        # With the rule never the step may not be made due by a limit either.
        self.assertFalse(self._check(strategy.Prestige(rule="never", after_minutes=1, at_floor=1),
                                     fresh, snap))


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
        # The old `veinmorph` floor mode, as the parameters it stood for (S3b):
        # a buff follows the deepest star, no climb first.
        self.assertEqual((record.star_park_follow, record.star_after_climb), (True, False))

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
                # The mode is read as its parameters (S3b); literal sets on purpose.
                self.assertEqual((record.star_after_climb, record.star_park_follow),
                                 (mode in ("progression", "pets", "happybot"),
                                  mode in ("stars", "veinmorph", "delve_stars", "platinize")))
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
        # The old `veinmorph` floor mode, as the parameters it stood for (S3b):
        # a buff follows the deepest star, no climb first.
        self.assertEqual((record.star_park_follow, record.star_after_climb), (True, False))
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
        self.assertEqual((again.name, again.prestige.rule), ("deep", "never"))
        self.assertEqual((again.star_park_follow, again.star_after_climb), (True, False))
        self.assertEqual(again, record)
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
