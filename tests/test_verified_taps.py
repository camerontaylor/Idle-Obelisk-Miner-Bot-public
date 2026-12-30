"""Verified taps: `expect` on click_template / tap_xy steps (dropped-tap
retry, retry count, failure -> incident, no extra taps when met at once),
their validation, and the main-menu steps of the built-in workflows."""
import importlib.util
from pathlib import Path
import types
import unittest
from unittest.mock import Mock, patch

import numpy as np

from config.validation import validate_workflows
import test_workflow_safety as safety

MENU = {"type": "click_template", "template": "menu/main_menu_tpl", "roi": [350, 1470, 550, 1560],
        "threshold": 0.85}
TILE = {"kind": "template_visible", "template": "menu/this_prestige/contracts_tpl",
        "roi": [10, 769, 890, 1400], "threshold": 0.9}


def load_defaults(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parent.parent
                                                  / "config" / "config_workflows.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def frame(value):
    return np.full((160, 90), value, dtype=np.uint8)


class _Taps(unittest.TestCase):
    def setUp(self):
        safety.WorkflowSafetyTests.setUp(self)
        self.clock = {"t": 0.0}
        self.w.find_template.return_value = {"found": True, "score": 0.99, "cx": 450, "cy": 1515}
        self.w.get_screen.return_value = (frame(0), 90, 160)
        self.incident = Mock()
        fake_time = types.SimpleNamespace(monotonic=lambda: self.clock["t"], time=lambda: self.clock["t"])
        for p in (patch.object(self.w, "time", fake_time),
                  patch.object(self.w, "_interruptible_sleep", self.sleep),
                  patch.object(self.w, "_tap_incident", self.incident)):
            p.start()
            self.addCleanup(p.stop)

    def sleep(self, seconds):
        self.clock["t"] += seconds

    def logs(self):
        return [str(c.args[0]) for c in self.w.bot_log.call_args_list]

    def tile_after(self, menu_taps):
        """find_template: the main-menu button always matches; the tile only
        once the main menu was tapped `menu_taps` times."""
        def find(img, path, roi=None, threshold=0.8):
            shown = "main_menu" in path or self.w.tap.call_count >= menu_taps
            return {"found": shown, "score": 0.99 if shown else 0.2, "cx": 450, "cy": 1515}
        self.w.find_template.side_effect = find


    def tile_on_check(self, n):
        """The tile shows from the n-th tile check on, whatever was tapped
        (a menu that opens just after the timeout)."""
        checks = {"n": 0}

        def find(img, path, roi=None, threshold=0.8):
            if "main_menu" in path:
                return {"found": True, "score": 0.99, "cx": 450, "cy": 1515}
            checks["n"] += 1
            shown = checks["n"] >= n
            return {"found": shown, "score": 0.99 if shown else 0.2, "cx": 450, "cy": 1515}
        self.w.find_template.side_effect = find


class ClickTemplateExpectTests(_Taps):
    def test_no_extra_taps_when_the_expectation_is_met_at_once(self):
        self.tile_after(1)
        self.assertTrue(self.w._step_click_template(dict(MENU, expect=TILE), {}))
        self.assertEqual(self.w.tap.call_count, 1)
        self.assertFalse(any("tap not taken" in line for line in self.logs()))
        self.incident.assert_not_called()

    def test_late_transition_skips_the_retap(self):
        # timeout 0.6 s = two polls, both unmet; the tile shows at the check
        # right before the re-tap: no second tap, no incident.
        self.tile_on_check(3)
        self.assertTrue(self.w._step_click_template(dict(MENU, expect=TILE, expect_timeout_s=0.6), {}))
        self.assertEqual(self.w.tap.call_count, 1)
        self.assertTrue(any("expectation met late, no retry" in line for line in self.logs()))
        self.assertFalse(any("tap not taken: retry" in line for line in self.logs()))
        self.incident.assert_not_called()

    def test_dropped_tap_is_tapped_again_after_relocating(self):
        self.tile_after(2)                  # the first tap is dropped
        self.assertTrue(self.w._step_click_template(dict(MENU, expect=TILE), {}))
        self.assertEqual(self.w.tap.call_count, 2)
        self.assertTrue(any("[WF] tap not taken: retry 1/1" in line for line in self.logs()))
        self.incident.assert_not_called()
        # the timeout (2 s default) bounded the wait before the retry
        self.assertGreaterEqual(self.clock["t"], 2.0)
        self.assertLess(self.clock["t"], 3.0)

    def test_retry_count_and_failure_requests_an_incident(self):
        self.tile_after(99)
        step = dict(MENU, expect=TILE, expect_retries=2, expect_timeout_s=0.5)
        self.assertFalse(self.w._step_click_template(step, {}))
        self.assertEqual(self.w.tap.call_count, 3)
        self.assertEqual(sum("tap not taken: retry" in line for line in self.logs()), 2)
        self.incident.assert_called_once()
        self.assertIn("tap not taken after 3 attempt(s)", self.incident.call_args.args[0])

    def test_zero_retries_fails_after_one_tap(self):
        self.tile_after(99)
        self.assertFalse(self.w._step_click_template(dict(MENU, expect=TILE, expect_retries=0), {}))
        self.assertEqual(self.w.tap.call_count, 1)

    def test_optional_step_reports_a_functional_miss(self):
        self.tile_after(99)
        self.assertTrue(self.w._step_click_template(dict(MENU, expect=TILE, optional=True), {}))
        self.assertTrue(self.w._last_click_template_missed)
        self.incident.assert_called_once()

    def test_failure_aborts_the_run_unless_on_error_continue(self):
        self.tile_after(99)
        after = {"type": "tap_xy", "x": 1, "y": 2}
        self.assertEqual(self.w._run_workflow("wf", {"steps": [dict(MENU, expect=TILE), after]}), "error")
        self.assertEqual(self.w.tap.call_count, 2)          # tap + retry, the tap_xy never ran
        self.w.tap.reset_mock()
        self.assertEqual(self.w._run_workflow(
            "wf", {"steps": [dict(MENU, expect=TILE, on_error="continue"), after]}), "ok")
        self.assertEqual(self.w.tap.call_count, 3)

    def test_template_gone_before_the_retry(self):
        calls = {"n": 0}

        def find(img, path, roi=None, threshold=0.8):
            calls["n"] += 1
            found = "main_menu" in path and calls["n"] == 1
            return {"found": found, "score": 0.5, "cx": 1, "cy": 1}
        self.w.find_template.side_effect = find
        self.assertFalse(self.w._step_click_template(dict(MENU, expect=TILE), {}))
        self.assertEqual(self.w.tap.call_count, 1)
        self.assertTrue(any("template gone before retry" in line for line in self.logs()))

    def test_changed_uses_the_signature_of_the_roi(self):
        # The tapped frame is the baseline; the screen stays the same, then
        # changes only after the second tap.
        before, after = frame(0), frame(0)
        after[0:40, 0:40] = 200
        self.w._wf_screen = Mock(side_effect=lambda force=False: after if self.w.tap.call_count >= 2 else before)
        step = dict(MENU, expect="changed", expect_roi=[0, 0, 45, 45])
        self.assertTrue(self.w._step_click_template(step, {}))
        self.assertEqual(self.w.tap.call_count, 2)
        # a change outside the ROI does not count
        self.w.tap.reset_mock()
        self.assertFalse(self.w._step_click_template(dict(step, expect_roi=[50, 80, 90, 160]), {}))
        self.assertEqual(self.w.tap.call_count, 2)

    def test_changed_never_assumes_success_without_frames(self):
        self.w._wf_screen = Mock(side_effect=[frame(0)] + [None] * 50)
        self.assertFalse(self.w._step_click_template(dict(MENU, expect="changed", expect_retries=0), {}))

    def test_cancel_during_the_wait_stops_without_retry_or_incident(self):
        self.tile_after(99)

        def sleep(seconds):
            self.clock["t"] += seconds
            self.w._cancel_evt.set()
        with patch.object(self.w, "_interruptible_sleep", sleep):
            try:
                self.assertFalse(self.w._step_click_template(dict(MENU, expect=TILE), {}))
            finally:
                self.w._cancel_evt.clear()
        self.assertEqual(self.w.tap.call_count, 1)
        self.incident.assert_not_called()


class TapXyExpectTests(_Taps):
    def test_late_transition_skips_the_retap(self):
        self.tile_on_check(3)
        step = {"type": "tap_xy", "x": 450, "y": 1515, "expect": TILE, "expect_timeout_s": 0.6}
        self.assertTrue(self.w._step_tap_xy(step, {}))
        self.assertEqual(self.w.tap.call_count, 1)
        self.assertTrue(any("expectation met late, no retry" in line for line in self.logs()))
        self.incident.assert_not_called()

    def test_dropped_tap_xy_is_repeated_with_its_count(self):
        self.tile_after(3)      # count=2: the first pair of taps is dropped
        step = {"type": "tap_xy", "x": 450, "y": 1515, "count": 2, "expect": TILE}
        self.assertTrue(self.w._step_tap_xy(step, {}))
        self.assertEqual(self.w.tap.call_count, 4)
        self.assertTrue(any("tap not taken: retry 1/1 tap_xy(450,1515)" in line for line in self.logs()))

    def test_changed_takes_a_baseline_frame_before_the_tap(self):
        before, after = frame(0), frame(120)
        self.w._wf_screen = Mock(side_effect=lambda force=False: after if self.w.tap.call_count else before)
        self.assertTrue(self.w._step_tap_xy({"type": "tap_xy", "x": 1, "y": 1, "expect": "changed"}, {}))
        self.assertEqual(self.w.tap.call_count, 1)
        self.assertTrue(all(c.kwargs.get("force") for c in self.w._wf_screen.call_args_list))

    def test_without_expect_nothing_is_captured(self):
        self.w._wf_screen = Mock()
        self.assertTrue(self.w._step_tap_xy({"type": "tap_xy", "x": 1, "y": 1}, {}))
        self.w._wf_screen.assert_not_called()


class IncidentTests(unittest.TestCase):
    def setUp(self):
        safety.WorkflowSafetyTests.setUp(self)

    def test_tap_incident_names_the_running_workflow(self):
        self.w.state.workflows_running = "contracts_delve"
        with patch("core.flight_recorder.dump_incident", return_value=None) as dump:
            self.w._tap_incident("detail")
        dump.assert_called_once_with("wf_contracts_delve_tap_not_taken", "detail", auto=True)


class ExpectValidationTests(unittest.TestCase):
    def wf(self, **fields):
        return {"wf": {"steps": [dict(MENU, **fields)]}}

    def test_accepts_changed_conditions_and_combinators(self):
        validate_workflows(self.wf(expect="changed", expect_roi=[0, 0, 10, 10], expect_timeout_s=1.5,
                                   expect_retries=2))
        validate_workflows(self.wf(expect=TILE))
        validate_workflows(self.wf(expect={"kind": "any", "conditions": [TILE, {"kind": "last_step_ok"}]}))
        validate_workflows({"wf": {"steps": [{"type": "tap_xy", "x": 1, "y": 2, "expect": "changed"}]}})

    def test_rejects_bad_expectations(self):
        bad = [dict(expect="moved"), dict(expect=["changed"]), dict(expect={"kind": "nope"}),
               dict(expect=dict(TILE, use_prev_screenshot=True)),
               dict(expect={"kind": "not", "condition": dict(TILE, use_prev_screenshot=True)}),
               dict(expect=TILE, expect_retries=9), dict(expect=TILE, expect_timeout_s=-1)]
        for fields in bad:
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                validate_workflows(self.wf(**fields))
        with self.assertRaises(ValueError):    # not offered on other step types
            validate_workflows({"wf": {"steps": [{"type": "tap_roi", "roi": [0, 0, 5, 5], "expect": "changed"}]}})


class BuiltinWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.cw = load_defaults("verified_taps_defaults")

    @staticmethod
    def step_lists(steps):
        """Every step list: the top level and each if-branch / else list."""
        yield steps or []
        for st in steps or []:
            if st.get("type") == "if":
                for br in st.get("branches") or []:
                    yield from BuiltinWorkflowTests.step_lists(br.get("steps"))
                yield from BuiltinWorkflowTests.step_lists(st.get("else_steps"))

    def menu_steps(self, slug):
        return [st for lst in self.step_lists(self.cw._DEFAULT_WORKFLOWS[slug]["steps"]) for st in lst
                if st.get("template") == "menu/main_menu_tpl"]

    def test_main_menu_steps_expect_the_tile_the_next_step_taps(self):
        for slug in ("craft_and_buy", "contracts_buy", "contracts_delve", "prestige"):
          for steps in self.step_lists(self.cw._DEFAULT_WORKFLOWS[slug]["steps"]):
            for i, st in enumerate(steps):
                if st.get("template") != "menu/main_menu_tpl":
                    continue
                with self.subTest(slug=slug, step=i):
                    nxt = steps[i + 1]
                    self.assertEqual(st["expect"]["template"], nxt["template"])
                    self.assertEqual(st["expect"]["roi"], nxt["roi"])
                    # prestige pets branches (owner 2026-12-10, Craft All before and, since
                    # 2026-12-14, Buy All after the Sell All): best effort, every step
                    # optional; "back to the main menu" (the Buy All branch) 3 tries
                    pets_branch = slug == "prestige" and bool(st.get("optional"))
                    # prestige: more tries, it often starts during the climb to the hold floor
                    if slug != "prestige":
                        self.assertEqual(st["expect_retries"], 1)
                    else:
                        back = st.get("note") == "back to the main menu"
                        self.assertEqual(st["expect_retries"], 3 if pets_branch and back else 5)
                    if pets_branch:
                        self.assertTrue(nxt.get("optional"))
                    else:
                        self.assertFalse(nxt.get("optional"))
        validate_workflows(self.cw._DEFAULT_WORKFLOWS)

    def test_prestige_menu_tap_outlasts_a_floor_climb(self):
        """Watcher 2026-12-09: during the climb back to the hold floor (Auto on) the game
        drops taps for ~8 s; 2 tries in ~5 s failed at 00:08, 00:47 and 01:38."""
        st = self.menu_steps("prestige")[0]
        tries = st["expect_retries"] + 1
        # 03:19 the climb from a contract floor (36) dropped taps for ~12 s
        self.assertGreaterEqual(tries * st["expect_timeout_s"], 15.0)

    # 2026-12-25: the close steps carry expect as well. The rule this widens is
    # "no confirm or other destructive tap is ever re-tapped", and a close X is
    # not destructive: closing is the safe direction. The three guards in
    # click_template's retry are what make it safe in practice - it re-locates
    # the template on a fresh frame, re-checks the expectation immediately
    # before the re-tap ("a menu that opened just after the timeout must not be
    # toggled closed again" -> "expectation met late, no retry"), and refuses to
    # tap at all when the template has gone. So a close retry cannot tap a
    # stale coordinate, and cannot undo a close that landed late. Before this,
    # the close used settle and continued past a close it knew had failed,
    # which is how an event_collect visit came to tap behind an open menu.
    RETAPPABLE = ("menu/main_menu_tpl", "menu/close_menu_tpl", "hud/panel_close_tpl")

    def test_only_main_menu_opens_and_closes_have_expect(self):
        """No confirm or other destructive tap is ever re-tapped: in the
        built-in workflows only the main-menu open steps and the close X's
        carry expect, and the Prestige workflow has exactly one main-menu
        open per branch."""
        def walk(steps):
            for st in steps or []:
                yield st
                if st.get("type") == "if":
                    for br in st.get("branches") or []:
                        yield from walk(br.get("steps"))
                    yield from walk(st.get("else_steps"))
        for slug, wf in self.cw._DEFAULT_WORKFLOWS.items():
            for st in walk(wf.get("steps")):
                if any(k.startswith("expect") for k in st):
                    with self.subTest(slug=slug, note=st.get("note")):
                        self.assertIn(st.get("template"), self.RETAPPABLE)

    def test_no_other_template_becomes_retappable_by_accident(self):
        """The widening above must stay exactly three templates: a confirm, a
        Buy or a Prestige tile gaining expect would make it re-tappable."""
        self.assertEqual(self.RETAPPABLE,
                         ("menu/main_menu_tpl", "menu/close_menu_tpl", "hud/panel_close_tpl"))
        close = self.cw._close_menu("x")["branches"][0]["steps"][0]
        self.assertEqual(close["expect_retries"], 1)       # one retry, not a loop
        self.assertTrue(close["optional"])                 # a stuck close never aborts a workflow

    def test_the_prestige_main_menu_taps_are_exactly_five(self):
        """owner 2026-12-09: Sell -> Drones -> back to the main menu for the
        Prestige tile; owner 2026-12-10: the pets branch (Craft) comes first;
        owner 2026-12-14: its Buy All (Upgrades) runs after the Sell All;
        owner 2026-12-26: the final contract count before the Prestige tile.
        Filtered to the main-menu template since 2026-12-25, because the close
        steps in the same workflow now carry expect too."""
        def walk(steps):
            for st in steps or []:
                yield st
                if st.get("type") == "if":
                    for br in st.get("branches") or []:
                        yield from walk(br.get("steps"))
                    yield from walk(st.get("else_steps"))
        prestige = [st for st in walk(self.cw._DEFAULT_WORKFLOWS["prestige"]["steps"])
                    if "expect" in st and st.get("template") == "menu/main_menu_tpl"]
        self.assertEqual([st["note"] for st in prestige],
                         ["open the main menu",       # pets: Craft
                          "open the main menu",       # Sell
                          "back to the main menu",    # pets: Upgrades (Buy All)
                          "main menu for the contract count",
                          "back to the main menu"])   # Prestige tile

    def test_deep_delve_has_no_hand_written_retry_branch(self):
        lists = list(self.step_lists(self.cw._DEFAULT_WORKFLOWS["contracts_delve"]["steps"]))
        self.assertEqual(len(self.menu_steps("contracts_delve")), 1)
        self.assertFalse(any(st.get("type") == "if" and st["branches"][0]["condition"]["kind"] == "last_step_failed"
                             for lst in lists for st in lst))

    def test_deep_delve_decides_before_navigating(self):
        """Owner 2026-12-05: no page opens unless the follower will act."""
        steps = self.cw._DEFAULT_WORKFLOWS["contracts_delve"]["steps"]
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0]["type"], "if")
        self.assertEqual(steps[0]["branches"][0]["condition"]["kind"], "delve_active")


class DeepDelveMenuTests(_Taps):
    """The built-in Deep Delve main-menu step keeps the old behaviour: one
    more main-menu tap when the Contracts tile does not show, then fail."""

    def menu_step(self):
        cw = load_defaults("verified_taps_delve")
        return next(st for lst in BuiltinWorkflowTests.step_lists(cw._DEFAULT_WORKFLOWS["contracts_delve"]["steps"])
                    for st in lst if st.get("template") == "menu/main_menu_tpl")

    def test_dropped_main_menu_tap_is_repeated_once(self):
        self.tile_after(2)
        self.assertTrue(self.w._step_click_template(self.menu_step(), {}))
        self.assertEqual(self.w.tap.call_count, 2)

    def test_two_dropped_taps_fail_like_the_old_branch(self):
        self.tile_after(3)
        self.assertFalse(self.w._step_click_template(self.menu_step(), {}))
        self.assertEqual(self.w.tap.call_count, 2)
        self.incident.assert_called_once()


if __name__ == "__main__":
    unittest.main()
