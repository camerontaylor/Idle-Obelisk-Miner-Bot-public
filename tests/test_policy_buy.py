"""The buying table (features/policy/buy.py, phase 5) and its parity with the
reverse shadow of the five `craft_and_buy` conditions.

Plan section 11.6: the table must reproduce today's Upgrades branch exactly,
including the skip while a target collects (also after it gave its floor to a
star buff or an excess Veinmorpher, live c6b654e/878cf90), the lit-only
pickaxe Buy (live d266701), the World 2 pass limit and the floor mode's
every-pass answer. `legacy_upgrades_action` is today's expression, kept beside
the table until the coordinator signs the parity off.
"""
import contextlib
import itertools
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import config.app_state as state
from config import strategies
from features import econ, floors, run_tracker, targets, workflows
from features.policy import buy, strategy

PRESETS = ("deep", "farm", "leveling", "prestige", "pets", "happybot", "platinize")
MODES = ("setting", "pets", "happybot")
# (armed, waiting for a veins/gems cost, state.target_floor)
TARGET_STATES = (
    ("", False, 0),
    ("Target", False, 0),      # armed, its floor given to a star buff/Veinmorpher
    ("Target", True, 0),       # waiting for veins/gems: buying continues
    ("Target", False, 48),     # farming a World 2 floor
)


class _Sandbox(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="policy-buy-"))
        self.addCleanup(__import__("shutil").rmtree, str(self.root), True)
        for p in (mock.patch.object(strategy, "BASE_DIR", self.root),
                  mock.patch.object(strategy, "_fallback_section", None),
                  mock.patch.object(state, "target_floor", 0, create=True)):
            p.start()
            self.addCleanup(p.stop)
        strategy._invalidate_store()
        buy.reset_for_tests()
        self.addCleanup(strategy._invalidate_store)
        self.addCleanup(buy.reset_for_tests)

    def record(self, name="deep", mode="setting", **fields):
        overrides = {"floor_mode": mode, "buy.upgrades": True}
        overrides.update(fields)
        return strategy._record({"active": name, "overrides": {name: overrides}})

    def live(self, record, beliefs=None):
        """The table and today's expression on the same live modules."""
        beliefs = beliefs or buy.gather()
        return buy.upgrades_action(beliefs, record), buy.legacy_upgrades_action(record), beliefs


class LegacyParityGridTest(_Sandbox):
    def test_every_preset_mode_and_target_state_agrees_with_the_legacy_expression(self):
        cells = 0
        for name, mode, (armed, waiting, floor), exp_pending, world2, passes, (deepest, hold) \
                in itertools.product(PRESETS, MODES, TARGET_STATES, (False, True), (False, True),
                                     (0, 2), ((50, 55), (60, 55))):
            record = self.record(name, mode)
            with contextlib.ExitStack() as stack:
                stack.enter_context(mock.patch.object(state, "target_floor", floor))
                stack.enter_context(mock.patch.object(targets, "armed_name", return_value=armed))
                stack.enter_context(mock.patch.object(targets, "waiting_nonbar", return_value=waiting))
                stack.enter_context(mock.patch.object(econ, "exp_gain_pending", return_value=exp_pending))
                stack.enter_context(mock.patch.object(econ, "in_world2", return_value=world2))
                stack.enter_context(mock.patch.object(econ, "buy_all_passes", return_value=passes))
                stack.enter_context(mock.patch.object(econ, "deepest_floor", return_value=deepest))
                stack.enter_context(mock.patch.object(floors, "climb_floor", return_value=hold))
                table, legacy, beliefs = self.live(record)
                spent, _why = buy.buy_all_spent(beliefs, record.buy)
                legacy_spent = buy.legacy_buy_all_spent(record)
            self.assertEqual(table.action, legacy.action,
                             (name, mode, armed, waiting, floor, exp_pending, world2, passes, deepest))
            self.assertEqual(spent, legacy_spent,
                             (name, mode, world2, passes, deepest, hold))
            cells += 1
        self.assertGreater(cells, 0)


class RowsTest(_Sandbox):
    def test_a_collecting_target_skips_buying_even_after_yielding_its_floor(self):
        record = self.record()
        with mock.patch.object(targets, "armed_name", return_value="Target"), \
                mock.patch.object(targets, "waiting_nonbar", return_value=False), \
                mock.patch.object(state, "target_floor", 0):
            self.assertEqual(self.live(record)[0].action, buy.NONE)
        with mock.patch.object(targets, "armed_name", return_value="Target"), \
                mock.patch.object(targets, "waiting_nonbar", return_value=True), \
                mock.patch.object(state, "target_floor", 0):
            self.assertNotEqual(self.live(record)[0].action, buy.NONE)

    def test_buying_off_is_the_first_row(self):
        record = self.record(**{"buy.upgrades": False})
        with mock.patch.object(targets, "armed_name", return_value=""):
            self.assertEqual(self.live(record)[0].action, buy.NONE)

    def test_a_world2_target_floor_buys_the_pickaxe_only(self):
        with mock.patch.object(targets, "armed_name", return_value=""), \
                mock.patch.object(state, "target_floor", 43):
            self.assertEqual(self.live(self.record())[0].action, buy.PICKAXE)

    def test_exp_gain_pending_or_spent_passes_ask_for_exp_gain(self):
        with mock.patch.object(targets, "armed_name", return_value=""), \
                mock.patch.object(econ, "in_world2", return_value=True), \
                mock.patch.object(econ, "buy_all_passes", return_value=2), \
                mock.patch.object(econ, "deepest_floor", return_value=60), \
                mock.patch.object(floors, "climb_floor", return_value=55), \
                mock.patch.object(econ, "exp_gain_pending", return_value=False):
            self.assertEqual(self.live(self.record(**{"buy.buy_all_passes": 2}))[0].action,
                             buy.EXP_GAIN)
        with mock.patch.object(targets, "armed_name", return_value=""), \
                mock.patch.object(econ, "in_world2", return_value=False), \
                mock.patch.object(econ, "exp_gain_pending", return_value=True):
            self.assertEqual(self.live(self.record())[0].action, buy.EXP_GAIN)

    def test_world1_keeps_buy_all_after_the_passes(self):
        with mock.patch.object(targets, "armed_name", return_value=""), \
                mock.patch.object(econ, "in_world2", return_value=False), \
                mock.patch.object(econ, "buy_all_passes", return_value=2), \
                mock.patch.object(econ, "deepest_floor", return_value=60), \
                mock.patch.object(floors, "climb_floor", return_value=55), \
                mock.patch.object(econ, "exp_gain_pending", return_value=False):
            self.assertEqual(self.live(self.record(**{"buy.buy_all_passes": 2}))[0].action,
                             buy.BUY_ALL)

    def test_pets_and_happybot_run_every_pass(self):
        for mode in ("pets", "happybot"):
            with mock.patch.object(targets, "armed_name", return_value=""), \
                    mock.patch.object(econ, "in_world2", return_value=True), \
                    mock.patch.object(econ, "buy_all_passes", return_value=2), \
                    mock.patch.object(econ, "deepest_floor", return_value=40), \
                    mock.patch.object(floors, "climb_floor", return_value=55), \
                    mock.patch.object(econ, "exp_gain_pending", return_value=False):
                self.assertEqual(self.live(self.record(mode=mode))[0].action, buy.BUY_ALL, mode)

    def test_the_last_pass_waits_for_the_climb_floor(self):
        with mock.patch.object(targets, "armed_name", return_value=""), \
                mock.patch.object(econ, "in_world2", return_value=True), \
                mock.patch.object(econ, "buy_all_passes", return_value=1), \
                mock.patch.object(econ, "deepest_floor", return_value=50), \
                mock.patch.object(floors, "climb_floor", return_value=55), \
                mock.patch.object(econ, "exp_gain_pending", return_value=False):
            self.assertEqual(self.live(self.record(**{"buy.buy_all_passes": 2}))[0].action,
                             buy.EXP_GAIN)
        with mock.patch.object(targets, "armed_name", return_value=""), \
                mock.patch.object(econ, "in_world2", return_value=True), \
                mock.patch.object(econ, "buy_all_passes", return_value=1), \
                mock.patch.object(econ, "deepest_floor", return_value=55), \
                mock.patch.object(floors, "climb_floor", return_value=55), \
                mock.patch.object(econ, "exp_gain_pending", return_value=False):
            self.assertEqual(self.live(self.record(**{"buy.buy_all_passes": 2}))[0].action,
                             buy.BUY_ALL)


class PickaxeLitTest(unittest.TestCase):
    def test_both_buy_branches_tap_the_lit_pickaxe_only(self):
        steps = workflows.cfg_wf.WORKFLOWS["craft_and_buy"]["steps"]
        gate = [st for st in steps if st.get("type") == "if"
                and st["branches"][0]["condition"] == {"kind": "not",
                                                       "condition": {"kind": "buy_action_none"}}]
        self.assertEqual(len(gate), 1)
        chain = [st for st in gate[0]["branches"][0]["steps"]
                 if st.get("type") == "if"
                 and any(str(br.get("condition", {}).get("kind", "")).startswith("buy_action_")
                         for br in st.get("branches") or [])]
        self.assertEqual(len(chain), 1, chain)
        by_kind = {br["condition"]["kind"]: br["steps"] for br in chain[0]["branches"]}
        for kind in ("buy_action_pickaxe", "buy_action_exp_gain", "buy_action_buy_all"):
            self.assertIn(kind, by_kind)
        for branch in (by_kind["buy_action_pickaxe"], by_kind["buy_action_exp_gain"]):
            lit = [st for st in branch if st.get("type") == "tap_while_lit"]
            self.assertEqual(len(lit), 1)
            self.assertEqual((lit[0]["x"], lit[0]["y"]), (752, 400))
            self.assertLessEqual(lit[0]["count"], 20)
            self.assertFalse([st for st in branch if st.get("type") == "click_template"
                              and "pickaxe" in str(st.get("template", ""))])
        text = repr(workflows.cfg_wf.WORKFLOWS["craft_and_buy"])
        self.assertNotIn("upgrades/upgrade_pickaxe_tpl", text)


class ConditionTest(_Sandbox):
    def test_the_four_condition_kinds_follow_the_table(self):
        with mock.patch.object(buy, "decide", side_effect=[
                buy.Action(buy.NONE), buy.Action(buy.PICKAXE), buy.Action(buy.PICKAXE),
                buy.Action(buy.EXP_GAIN), buy.Action(buy.BUY_ALL)]):
            self.assertTrue(workflows._eval_condition({"kind": "buy_action_none"}, {}, True, "false")[0])
            self.assertFalse(workflows._eval_condition({"kind": "buy_action_none"}, {}, True, "false")[0])
            self.assertTrue(workflows._eval_condition({"kind": "buy_action_pickaxe"}, {}, True, "false")[0])
            self.assertTrue(workflows._eval_condition({"kind": "buy_action_exp_gain"}, {}, True, "false")[0])
            self.assertTrue(workflows._eval_condition({"kind": "buy_action_buy_all"}, {}, True, "false")[0])

    def test_no_journal_outside_a_craft_and_buy_run(self):
        records = []
        with mock.patch.object(state, "workflows_running", "auto_mine", create=True), \
                mock.patch.object(buy, "decide", return_value=buy.Action(buy.BUY_ALL)), \
                mock.patch("features.arbiter.write_journal", lambda rec: records.append(rec)):
            self.assertTrue(workflows._eval_condition({"kind": "buy_action_buy_all"}, {}, True, "false")[0])
        self.assertEqual(records, [])


class DecideTest(_Sandbox):
    def test_a_table_error_falls_back_to_the_legacy_answer(self):
        record = self.record()
        with mock.patch.object(targets, "armed_name", return_value=""), \
                mock.patch.object(econ, "in_world2", return_value=False), \
                mock.patch.object(econ, "exp_gain_pending", return_value=False), \
                mock.patch.object(buy, "upgrades_action", side_effect=RuntimeError("boom")):
            action = buy.decide(record=record, beliefs=None, now=1000.0)
        self.assertEqual(action.action, buy.BUY_ALL)
        self.assertIn("buy table error", action.why)

    def test_a_cutover_journal_keeps_both_answers_and_logs_a_change(self):
        record = self.record()
        records, logs = [], []
        with mock.patch.object(state, "workflows_running", "craft_and_buy", create=True), \
                mock.patch.object(targets, "armed_name", return_value=""), \
                mock.patch.object(econ, "in_world2", return_value=False), \
                mock.patch.object(econ, "exp_gain_pending", return_value=False), \
                mock.patch("features.arbiter.write_journal", lambda rec: records.append(rec)), \
                mock.patch("core.file_logger.bot_log", lambda msg, *a, **k: logs.append(msg)):
            first = buy.decide(record=record, now=1000.0)
            second = buy.decide(record=record, now=1001.0)   # one record per change
        self.assertEqual(first.action, second.action)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["stage"], "buy")
        self.assertEqual(records[0]["actuated"], buy.BUY_ALL)
        self.assertEqual(records[0]["legacy_buy"], buy.BUY_ALL)
        self.assertEqual(logs, [])


class ColdStartTest(_Sandbox):
    """A restart in the middle of a pass: the stored econ counters and the
    strategy record rebuild the same answer; a stale file from an earlier run
    starts the new run at zero."""

    def setUp(self):
        super().setUp()
        with tempfile.NamedTemporaryFile(delete=False, suffix=".json") as fh:
            self.econ_path = Path(fh.name)
        for p in (mock.patch.object(econ, "_PATH", str(self.econ_path)),
                  mock.patch.object(econ, "_loaded", False, create=True),
                  mock.patch.object(floors, "_max_floor", 50, create=True),
                  mock.patch.object(run_tracker, "run_start_ts", return_value=1000.0)):
            p.start()
            self.addCleanup(p.stop)
        econ.reset_after_prestige()

    def test_a_restart_mid_pass_gives_the_same_action(self):
        records = []
        with mock.patch.object(targets, "armed_name", return_value=""), \
                mock.patch.object(econ, "in_world2", return_value=True), \
                mock.patch.object(econ, "exp_gain_pending", return_value=False), \
                mock.patch.object(state, "workflows_running", "craft_and_buy", create=True), \
                mock.patch("features.arbiter.write_journal", lambda rec: records.append(rec)):
            econ.note_exp_gain(10)
            econ.note_buy_all()
            econ.note_buy_all()
            record = self.record(**{"buy.buy_all_passes": 2})
            before = buy.decide(record=record, now=1000.0)
            self.assertEqual(before.action, buy.EXP_GAIN)
            # A fresh process: module memory gone, the file read again.
            econ._exp_gain_level = None
            econ._buy_all_passes = 0
            econ._run_deepest = 0
            econ._prev_pass_floor = 0
            econ._loaded = False
            after = buy.decide(record=record, now=2000.0)
        self.assertEqual(after.action, before.action)
        self.assertGreaterEqual(len(records), 2)    # one cutover record per process
        self.assertEqual(econ.buy_all_passes(), 2)
        self.assertEqual(econ.exp_gain_level(), 10)

    def test_a_stale_file_starts_the_new_run_at_zero(self):
        self.econ_path.write_text(json.dumps({
            "run_start_ts": 5.0, "exp_gain_level": 300, "buy_all_passes": 2,
            "run_deepest": 60, "prev_pass_floor": 55}), encoding="utf-8")
        econ._loaded = False
        econ._exp_gain_level = None
        econ._buy_all_passes = 0
        econ._run_deepest = 0
        self.assertEqual(econ.buy_all_passes(), 0)
        self.assertFalse(econ.buy_all_spent())


if __name__ == "__main__":
    unittest.main()
