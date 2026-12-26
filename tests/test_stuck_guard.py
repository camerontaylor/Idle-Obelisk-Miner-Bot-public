"""Stuck guard (core/stuck_guard.py) with synthetic taps, frames and steps."""
import threading
import types
import unittest
from unittest import mock

import numpy as np

from core import frames, stuck_guard as sg


def settings(**over):
    base = dict(STUCK_GUARD_MODE="observe", STUCK_GUARD_REPEAT_TAPS=6, STUCK_GUARD_REPEAT_WINDOW_S=60.0,
                STUCK_GUARD_SAME_DIFF=12.0, STUCK_GUARD_LOOP_TAPS=12, STUCK_GUARD_LOOP_WINDOW_S=180.0,
                STUCK_GUARD_STEP_REPEATS=30, STUCK_GUARD_STEP_FAILS=3, STUCK_GUARD_STEP_WINDOW_S=900.0,
                STUCK_GUARD_NO_PROGRESS_MIN=5.0)
    base.update(over)
    return types.SimpleNamespace(**base)


def sig(value, cell=None, cell_value=None):
    a = np.full((sg.SIG_H, sg.SIG_W), value, dtype=np.int16)
    if cell is not None:
        a[cell] = cell_value
    return a


class SameTargetTests(unittest.TestCase):
    def setUp(self):
        self.g = sg.Guard(settings())

    def run_taps(self, frame_for_tap, n=6, name="menu/buy_tpl", scope="click_template", t0=1000.0):
        """Frame before each tap (from frame_for_tap(i)), tap 1 s later; returns all fired."""
        self.g.note_frame(sig(50), now=t0 - 1)
        fired = []
        for i in range(n):
            t = t0 + 2 * i
            if i:
                self.g.note_frame(frame_for_tap(i), now=t - 0.5)
            fired += self.g.note_tap(name, scope, "wf", 100, 200, now=t)
        return fired

    def test_fires_when_the_screen_does_not_change(self):
        fired = self.run_taps(lambda i: sig(50, (3, 3), 50 + i))      # a few grey levels of noise
        self.assertEqual([r for r, _ in fired], ["same_target:menu/buy_tpl"])
        self.assertIn("screen unchanged", fired[0][1])

    def test_quiet_when_the_screen_changes(self):
        # A digit change inside one cell (cost rose after a buy) is enough.
        self.assertEqual(self.run_taps(lambda i: sig(50, (20, 10), 50 + 20 * i)), [])

    def test_quiet_below_the_tap_count(self):
        self.assertEqual(self.run_taps(lambda i: sig(50), n=5), [])

    def test_no_frames_is_unverified_not_stuck(self):
        fired = []
        for i in range(8):
            fired += self.g.note_tap("menu/buy_tpl", "click_template", "wf", 1, 2, now=1000.0 + i)
        self.assertEqual([r for r, _ in fired if r.startswith("same_target")], [])
        self.assertGreater(self.g.stats["same_target_unverified"], 0)

    def test_taps_outside_the_window_do_not_count(self):
        fired = []
        for i in range(6):
            t = 1000.0 + 20 * i                                   # 100 s span > 60 s window
            self.g.note_frame(sig(50), now=t - 0.5)
            fired += self.g.note_tap("menu/buy_tpl", "click_template", "wf", 1, 2, now=t)
        self.assertEqual([r for r, _ in fired if r.startswith("same_target")], [])


class ExclusionTests(unittest.TestCase):
    """Legitimate repeated taps: recorded, never counted."""

    def test_every_excluded_scope_is_ignored(self):
        expected = {"star-catcher-worker", "grainbow", "event_collect", "farm_pulse",
                    "hold_and_wiggle", "step_repeat", "buy_rows", "stuck_guard",
                    "arch_split", "arch_crosshairs"}
        self.assertEqual(set(sg.EXCLUDED_SCOPES), expected)
        for scope in expected:
            g = sg.Guard(settings())
            g.note_frame(sig(50), now=999.0)
            fired = []
            for i in range(40):                                   # 40 holds on one spot, static screen
                g.note_frame(sig(50), now=1000.0 + i - 0.2)
                fired += g.note_tap(f"{scope}@420,780", scope, "wf", 450, 800, now=1000.0 + i)
            self.assertEqual(fired, [], scope)
            self.assertEqual(len(g.taps), 40)
            self.assertFalse(any(t.counted for t in g.taps))

    def test_farm_pulse_taps_carry_their_scope(self):
        from features import floors
        seen = []
        floors_tap = lambda x, y: seen.append(sg.current_scope())
        with mock.patch.object(floors, "_farm_pulse", side_effect=lambda *a: floors_tap(1, 2) or "ok"):
            floors.farm_pulse(None, floors_tap, None, None, 5)
        self.assertEqual(seen, ["farm_pulse"])

    def test_a_steps_declared_repeats_count_once(self):
        # craft_and_buy's tap_xy (752,400) count=20 (live log 2026-12-04).
        from features import workflows
        g = sg.Guard(settings())
        fired = []

        def fake_tap(x, y, **k):
            fired.extend(g.note_tap(k.get("name"), sg.current_scope(), "craft_and_buy", x, y,
                                    now=1000.0 + len(g.taps)))
            return True
        with mock.patch.object(workflows, "tap", side_effect=fake_tap), \
                mock.patch.object(workflows, "_interruptible_sleep"):
            self.assertTrue(workflows._step_tap_xy({"x": 752, "y": 400, "count": 20, "count_interval_s": 0.15}, {}))
        self.assertEqual(len(g.taps), 20)
        self.assertEqual(sum(t.counted for t in g.taps), 1)
        self.assertEqual(fired, [])

    def test_workflow_steps_tap_inside_their_step_scope(self):
        from features import workflows
        seen = []
        wf = {"steps": [{"type": "grainbow"}]}
        with mock.patch.dict(workflows._STEP_EXECUTORS,
                             {"grainbow": lambda step, wf: seen.append(sg.current_scope()) or True}):
            self.assertEqual(workflows._run_step_list("grainbow_fire", wf, wf["steps"], 0, [False]), "ok")
        self.assertEqual(seen, ["grainbow"])


class ClickLoopTests(unittest.TestCase):
    def test_twelve_on_one_name(self):
        g = sg.Guard(settings())
        fired = []
        for i in range(12):
            fired += g.note_tap("lootbug:Buy", "lootbug", None, 1, 2, now=1000.0 + i)
        self.assertEqual([r for r, _ in fired], ["click_loop:lootbug:Buy"])

    def test_six_each_on_two_names(self):
        g = sg.Guard(settings())
        fired = []
        for i in range(12):
            name = "menu/main_menu_tpl" if i % 2 else "menu/close_menu_tpl"
            fired += g.note_tap(name, "click_template", "wf", 1, 2, now=1000.0 + i)
        self.assertEqual([r for r, _ in fired], ["click_loop:menu/close_menu_tpl+menu/main_menu_tpl"])

    def test_completed_workflows_leave_the_history(self):
        # Back-to-back menu workflows: close_menu/main_menu reached 5+5 in the live log.
        g = sg.Guard(settings())
        fired = []
        for run in range(8):
            slug = f"wf{run}"
            fired += g.note_tap("menu/close_menu_tpl", "click_template", slug, 1, 2, now=1000.0 + 4 * run)
            fired += g.note_tap("menu/main_menu_tpl", "click_template", slug, 1, 2, now=1001.0 + 4 * run)
            g.workflow_done(slug)
        self.assertEqual(fired, [])
        for i in range(12):                                         # a run that never completes
            fired += g.note_tap("menu/close_menu_tpl" if i % 2 else "menu/main_menu_tpl",
                                "click_template", "stuck_wf", 1, 2, now=2000.0 + i)
        self.assertEqual(len(fired), 1)

    def test_varied_taps_and_old_taps_do_not_loop(self):
        g = sg.Guard(settings())
        fired = []
        for i in range(60):
            fired += g.note_tap(f"t{i % 5}", "click_template", "wf", 1, 2, now=1000.0 + i)   # 12 each, 5 names
        for i in range(12):
            fired += g.note_tap("slow", "click_template", "wf", 1, 2, now=2000.0 + 30 * i)  # 1 per 30 s
        self.assertEqual(fired, [])


class StepTests(unittest.TestCase):
    def test_step_entered_too_often(self):
        g = sg.Guard(settings())
        fired = []
        for i in range(30):
            fired += g.note_step("a/0.2:call_workflow", now=1000.0 + i)
        self.assertEqual([r for r, _ in fired], ["step_loop:a/0.2:call_workflow"])

    def test_step_aborting_repeatedly(self):
        g = sg.Guard(settings())
        fired = []
        for i in range(3):
            fired += g.note_step_end("bomb_gem_chain/0.2:click_template", False, now=1000.0 + 200 * i)
        self.assertEqual([r for r, _ in fired], ["step_abort_loop:bomb_gem_chain/0.2:click_template"])
        g2 = sg.Guard(settings())
        spread = []
        for i in range(3):
            spread += g2.note_step_end("x/0.1:click_template", False, now=1000.0 + 600 * i)   # 20 min
        self.assertEqual(spread, [])
        self.assertEqual(g2.note_step_end("x/0.1:click_template", True, now=3000.0), [])


class ProgressTests(unittest.TestCase):
    def test_no_mine_for_five_minutes(self):
        g = sg.Guard(settings())
        self.assertEqual(g.check_progress("mine", True, now=0.0), [])
        self.assertEqual(g.check_progress("unknown", True, now=200.0), [])
        fired = g.check_progress("unknown", True, now=301.0)
        self.assertEqual([r for r, _ in fired], ["no_progress"])

    def test_mine_and_worked_menus_are_progress(self):
        g = sg.Guard(settings())
        g.check_progress("mine", True, now=0.0)
        for t in range(15, 1200, 15):
            page = "menu_page" if t % 30 else "main_menu"
            self.assertEqual(g.check_progress(page, True, lock_held=True, now=float(t)), [])

    def test_a_menu_nobody_works_in_is_not_progress(self):
        g = sg.Guard(settings())
        g.check_progress("mine", True, now=0.0)
        fired = []
        for t in range(15, 400, 15):
            fired += g.check_progress("menu_page", True, lock_held=False, now=float(t))
        self.assertEqual([r for r, _ in fired], ["no_progress"])

    def test_inactive_automation_resets_the_clock(self):
        g = sg.Guard(settings())
        g.check_progress("mine", True, now=0.0)
        g.check_progress(None, False, now=280.0)
        self.assertEqual(g.check_progress("unknown", True, now=400.0), [])

    def test_one_response_per_reason_per_ten_minutes(self):
        g = sg.Guard(settings())
        g.check_progress("mine", True, now=0.0)
        fired = []
        for t in range(300, 1300, 15):
            fired += g.check_progress("unknown", True, now=float(t))
        self.assertEqual(len(fired), 2)                            # at 300 s and 900 s
        self.assertGreater(g.stats["no_progress"], 2)


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.guard = sg.Guard(settings())
        patches = [mock.patch.object(sg, "_guard", self.guard), mock.patch.object(sg, "_started", True),
                   mock.patch.object(sg, "s", settings()), mock.patch.object(sg, "_abort", None), mock.patch.object(sg, "_run", None)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_tapper_records_names(self):
        from core import tapper
        tapper.set_input_sink(lambda kind, args: None)
        self.addCleanup(tapper.set_input_sink, None)
        sg.register_points({(777, 888): "test:button"})
        self.addCleanup(sg._known_points.pop, (777, 888))
        self.assertTrue(tapper.tap(10, 20, name="menu/close_menu_tpl"))
        sg.name_next("founders:lootbox")
        self.assertTrue(tapper.tap(30, 40))
        self.assertTrue(tapper.tap(777, 888))
        with sg.scope("target_upgrade"):
            self.assertTrue(tapper.tap(130, 250))
        names = [t.name for t in self.guard.taps]
        self.assertEqual(names, ["menu/close_menu_tpl", "founders:lootbox", "test:button",
                                 "target_upgrade@120,240"])

    def test_observe_logs_and_dumps_once(self):
        logs = []
        with mock.patch.object(sg, "_log", side_effect=logs.append), \
                mock.patch("core.flight_recorder.dump_incident", return_value=None) as dump:
            for i in range(14):
                sg.note_tap(5, 5, "lootbug:Buy")
        stuck = [m for m in logs if m.startswith("[STUCK] click_loop")]
        self.assertEqual(len(stuck), 1)
        self.assertIn("mode observe", stuck[0])
        dump.assert_called_once()
        self.assertEqual(dump.call_args.args[0], "stuck_click_loop:lootbug:Buy")
        self.assertIsNone(sg._abort)

    def test_act_aborts_only_the_named_workflow(self):
        with mock.patch.object(sg, "s", settings(STUCK_GUARD_MODE="act")), \
                mock.patch.object(sg, "_log"), mock.patch("core.flight_recorder.dump_incident"):
            sg._respond([("step_loop:x", "d")], "contracts_buy")
            self.assertIsNone(sg.take_abort("other"))
            self.assertEqual(sg.take_abort("contracts_buy"), "step_loop:x")
            self.assertIsNone(sg.take_abort("contracts_buy"))      # consumed

    def test_off_mode_records_nothing(self):
        with mock.patch.object(sg, "s", settings(STUCK_GUARD_MODE="off")):
            sg.note_tap(1, 2, "x")
            sg.note_step("wf", "0.1", "wait")
        self.assertEqual(len(self.guard.taps), 0)
        self.assertEqual(len(self.guard.steps), 0)

    def _run(self, slug, wf, executors, children=None):
        from features import workflows
        with mock.patch.object(workflows, "is_game_running", return_value=True), \
                mock.patch.dict(workflows.cfg_wf.WORKFLOWS, children or {}), \
                mock.patch.dict(workflows._STEP_EXECUTORS, executors), \
                mock.patch.object(workflows, "_game_io", return_value=(None, None, None)):
            return workflows._run_workflow(slug, wf)

    def test_abort_request_is_dropped_at_every_run_end(self):
        def fail(step, wf):
            sg._respond([("step_abort_loop:x", "d")], sg.current_run())
            return False
        with mock.patch.object(sg, "s", settings(STUCK_GUARD_MODE="act")), \
                mock.patch.object(sg, "_log"), mock.patch("core.flight_recorder.dump_incident"):
            result = self._run("buyer", {"steps": [{"type": "fail_now"}]}, {"fail_now": fail})
            self.assertEqual(result, "error")
            self.assertIsNone(sg._abort)                           # not left for the next run
            self.assertIsNone(sg.current_run())
            sg._respond([("x", "d")], "buyer")
            sg.run_ended("buyer", "cancelled")
            self.assertIsNone(sg.take_abort("buyer"))

    def test_nested_steps_see_the_top_level_abort(self):
        ran, recovered = [], []
        thread = threading.current_thread()
        old_name = thread.name

        def fire(step, wf):                                       # a tap inside the nested run loops
            thread.name = "workflows-worker"
            try:
                with mock.patch.object(self.guard, "note_tap", return_value=[("click_loop:x", "d")]):
                    sg.note_tap(1, 2, "x")
            finally:
                thread.name = old_name
            ran.append("fire")
            return True
        child = {"steps": [{"type": "fire"}, {"type": "after"}]}
        parent = {"steps": [{"type": "call_workflow", "target": "child"}, {"type": "after"}]}
        with mock.patch.object(sg, "s", settings(STUCK_GUARD_MODE="act")), \
                mock.patch.object(sg, "_log"), mock.patch("core.flight_recorder.dump_incident"), \
                mock.patch.object(sg, "recover", side_effect=lambda *a, **k: recovered.append(1)):
            result = self._run("parent", parent,
                               {"fire": fire, "after": lambda step, wf: ran.append("after") or True},
                               {"child": child})
        self.assertEqual(result, "error")
        self.assertEqual(ran, ["fire"])                            # nested step 2 and parent step 2 skipped
        self.assertEqual(recovered, [1])
        self.assertIsNone(sg._abort)

    def test_taps_and_aborts_carry_the_top_level_slug(self):
        sg.run_started("parent")
        self.addCleanup(sg.run_ended, "parent", "ok")
        thread = threading.current_thread()
        old_name, thread.name = thread.name, "workflows-worker"
        try:
            sg.note_tap(5, 6, "nested_tpl")
        finally:
            thread.name = old_name
        self.assertEqual(self.guard.taps[-1].workflow, "parent")
        with mock.patch.object(sg, "s", settings(STUCK_GUARD_MODE="act")), \
                mock.patch.object(sg, "_log"), mock.patch("core.flight_recorder.dump_incident"):
            sg.note_step_end("child", "0.1", "click_template", False)
            for _ in range(2):
                sg.note_step_end("child", "0.1", "click_template", False)
        self.assertEqual(sg._abort[2], "parent")
        self.assertEqual(sg.take_abort(), "step_abort_loop:child/0.1:click_template")

    def test_bundles_are_always_automatic(self):
        with mock.patch.object(sg, "_log"), \
                mock.patch("core.flight_recorder.dump_incident", return_value=None) as dump, \
                mock.patch("core.flight_recorder.enabled", return_value=False):
            sg._respond([("no_progress", "d")])
        self.assertTrue(dump.call_args.kwargs["auto"])

    def test_workflow_aborts_and_returns_to_the_mine(self):
        from features import workflows
        ran, recovered = [], []
        wf = {"steps": [{"type": "wait"}, {"type": "wait"}]}
        with mock.patch.object(sg, "take_abort", side_effect=[None, "click_loop:x"]), \
                mock.patch.object(sg, "recover", side_effect=lambda *a, **k: recovered.append(sg.current_scope())), \
                mock.patch.object(workflows, "_game_io", return_value=(None, None, None)), \
                mock.patch.dict(workflows._STEP_EXECUTORS, {"wait": lambda step, wf: ran.append(1) or True}):
            self.assertEqual(workflows._run_step_list("loopy", wf, wf["steps"], 0, [False]), "error")
        self.assertEqual(ran, [1])
        self.assertEqual(len(recovered), 1)

    def test_recover_uses_back_to_mine_and_excluded_scope(self):
        from features import ui_nav
        scopes = []
        with mock.patch.object(ui_nav, "back_to_mine",
                               side_effect=lambda *a, **k: scopes.append(sg.current_scope()) or "mine"), \
                mock.patch.object(sg, "_log"):
            self.assertEqual(sg.recover(None, None, None), "mine")
        self.assertEqual(scopes, ["stuck_guard"])

    def test_monitor_recovers_without_a_workflow_in_act_mode(self):
        import config.app_state as state
        lock = threading.Lock()
        self.guard.progress_ts = 0.0
        with mock.patch.object(sg, "s", settings(STUCK_GUARD_MODE="act")), \
                mock.patch.multiple(state, game_running=True, automation_paused=False,
                                    emulator_restarting=False, workflows_running=None,
                                    ingame_action_lock=lock), \
                mock.patch.object(frames, "latest", return_value=None), \
                mock.patch.object(frames, "age", return_value=1.0), \
                mock.patch.object(sg, "_log"), mock.patch("core.flight_recorder.dump_incident"), \
                mock.patch.object(sg, "recover", return_value="mine") as rec:
            sg._monitor_once()
        rec.assert_called_once()
        self.assertFalse(lock.locked())

    def test_monitor_reports_no_new_frame_for_60s_once_but_not_in_a_restart(self):
        import config.app_state as state
        logs = []
        lock = threading.Lock()
        with mock.patch.multiple(state, game_running=True, automation_paused=False,
                                 emulator_restarting=False, workflows_running=None,
                                 ingame_action_lock=lock), \
                mock.patch.object(frames, "latest", return_value=None), \
                mock.patch.object(frames, "age", return_value=61.0), \
                mock.patch.object(sg, "_guard") as guard, \
                mock.patch.object(sg, "_log", side_effect=logs.append), \
                mock.patch.object(sg, "_no_frame_warned", False):
            guard.check_progress.return_value = []
            sg._monitor_once()
            sg._monitor_once()
            self.assertEqual(len(logs), 1)
            self.assertIn("no new frame for 60 s", logs[0])
            logs.clear()
            with mock.patch.multiple(state, emulator_restarting=True):
                sg._monitor_once()
            self.assertEqual(logs, [])


class SettingsTests(unittest.TestCase):
    def test_defaults_validate_and_reach_settings(self):
        import config.settings as s
        from config.user_overrides import apply_overrides_to_settings
        from config.validation import validate_settings
        defaults = {k: getattr(s, k) for k in dir(s) if k.startswith("STUCK_GUARD_")}
        self.assertEqual(defaults["STUCK_GUARD_MODE"], "observe")
        validate_settings({"stuck_guard": defaults})
        for bad in ({"STUCK_GUARD_MODE": "panic"}, {"STUCK_GUARD_REPEAT_TAPS": 1},
                    {"STUCK_GUARD_LOOP_TAPS": 16}, {"STUCK_GUARD_NO_PROGRESS_MIN": 0}):
            with self.assertRaises(ValueError):
                validate_settings({"stuck_guard": bad})
        target = {}
        apply_overrides_to_settings(target, {"stuck_guard": {"STUCK_GUARD_MODE": "act"}})
        self.assertEqual(target, {"STUCK_GUARD_MODE": "act"})


class LogReplayTests(unittest.TestCase):
    """tools/stuck_replay.py parses the live log format."""

    def test_replay_counts_and_excludes(self):
        import importlib.util
        from pathlib import Path
        path = Path(__file__).resolve().parent.parent / "tools" / "stuck_replay.py"
        spec = importlib.util.spec_from_file_location("stuck_replay_under_test", path)
        tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tool)
        lines = ["[2026-12-04 10:00:00] [WF:craft_and_buy] starting (5 step(s))\n",
                 "[2026-12-04 10:00:01] [WF] tap_xy (752,400) jitter=+/-4px count=20 interval=0.15s\n",
                 "[2026-12-04 10:00:05] [WF] [EVENT] collected: 19 hold(s) (2 path gesture(s)) on 17 slot(s)\n",
                 "[2026-12-04 10:00:06] [CATCH] stars: 2 tap(s), 0 skipped (other input), 0 failed at []\n",
                 "[2026-12-04 10:00:07] [LOOTBUG] tap lootbug at (400,500) jitter=+/-4px\n",
                 "[2026-12-04 10:00:08] [WF:craft_and_buy] completed\n"]
        for i in range(3):
            lines.append(f"[2026-12-04 10:0{i + 1}:00] [WF:bomb_gem_chain] step 2 (click_template) "
                         "reported failure -> abort\n")
        for i in range(14):
            lines.append(f"[2026-12-04 10:05:{10 + i}] [WF] click_template 'menu/buy_tpl' hit (score=0.990) "
                         "-> tap (1,2) offset=(0,0) jitter=+/-4px clicks=1 interval=0.5s\n")
        res = tool.replay(lines, settings=settings())
        self.assertEqual(res["counts"]["excluded (step_repeat)"], 19)
        self.assertEqual(res["counts"]["excluded (event_collect)"], 19)
        self.assertEqual(res["counts"]["excluded (star-catcher-worker)"], 2)
        self.assertEqual(res["counts"]["counted taps"], 1 + 1 + 14)
        reasons = [r for _, r, _ in res["fired"]]
        self.assertIn("step_abort_loop:bomb_gem_chain/0.2:click_template", reasons)
        self.assertIn("click_loop:menu/buy_tpl", reasons)
        self.assertTrue(res["candidates"])                          # same_target: frames unknown


if __name__ == "__main__":
    unittest.main()
