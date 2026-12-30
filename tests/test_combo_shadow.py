"""The combo rows belief, the decision's combo answer and their journal.

Covers the `combo_rows` belief (the store's rows with the card's defaults, an
error, the snapshot), `Decision.combo` and its journal, and the claim memory
`floors._decide_bomb` passes. No ADB, no store file, no bot.
"""
import json
import os
import tempfile
import types
import unittest
from unittest import mock

import config.settings as s
from features import arbiter, beliefs, floors
from features.beliefs import Belief
from features.policy import activities, combos
from features.policy import strategy as ps
from tests import legacy_modes
from tests import test_arbiter as ta

NOW = 1000.0


def deep():
    # "contracts" as the parameters it stood for (S3b).
    return legacy_modes.strategy("contracts", {"delve"})


def belief(value, exact=True):
    return Belief(value, "test", NOW, exact)


def rows_deep():
    return ta.preset_rows("deep")


def make(rows=None, **kw):
    b = {
        "floor": belief(30), "floor_guess": belief(30), "applied": belief("plenty"),
        "automation_paused": belief(False), "star_floor_active": belief(False),
        "parked_floor": belief(None), "target_floor": belief(None), "target_veins": belief(""),
        "delve_live": belief(False), "floor_hold_until": belief(0.0),
        "exp_buff": belief(False), "world1_done": belief(True),
        "cfg": belief({**ta.CFG, **(kw.get("cfg") or {})}),
        "strategy": belief(deep().as_dict()),
    }
    for name in ("exp", "plenty", "transmuter", "mega", "infinity", "veinmorph"):
        b[f"bombs.{name}"] = belief({"plenty": 300, "transmuter": 400}.get(name, 0))
    if rows is not None:
        b["combo_rows"] = belief(rows)
    return b


class ComboRowsBeliefTest(unittest.TestCase):
    def setUp(self):
        beliefs._combo_errors.clear()
        self.addCleanup(beliefs._combo_errors.clear)

    def read(self, section, name="deep", available=True):
        record = types.SimpleNamespace(name=name)
        with mock.patch.object(ps, "current", return_value=record), \
                mock.patch.object(ps, "_store_section", return_value=section), \
                mock.patch.object(ps, "store_available", return_value=available):
            return beliefs.combo_rows_belief()

    def test_rows_are_the_preset_defaults_with_the_card_clicks_written_in(self):
        section = {"active": "deep", "overrides": {"deep": {}}}
        first = self.read(section)
        self.assertIsNotNone(first)
        self.assertEqual(first.source, "stored rows")
        self.assertEqual(set(first.value), set(combos.ROWS))
        self.assertEqual(first.value, rows_deep())
        self.assertEqual(first.value["other"]["pulse"], "transmuter")
        for name, row in first.value.items():
            self.assertIn("extra", row, name)            # a whole row for the worker
            self.assertEqual(combos.validate_row(row), row, name)

    def test_a_stored_row_or_card_default_shows_on_the_next_read(self):
        section = {"active": "deep", "overrides": {}}
        before = self.read(section)
        section["rows"] = {"deep": {"other": {**before.value["other"], "auto": "exp"}}}
        after = self.read(section)
        self.assertEqual(after.value["other"]["auto"], "exp")
        self.assertEqual(after.value["star"], before.value["star"])
        section["combo_defaults"] = {"clicks": 2, "clicks_from": 1, "vein_swap": "plenty"}
        self.assertEqual(self.read(section).value["star"]["extra"], {"clicks": 2})

    def test_an_error_logs_once_and_yields_no_belief(self):
        section = {"active": "deep", "overrides": {}}
        with mock.patch.object(ps, "effective_rows", side_effect=ValueError("boom")), \
                mock.patch("core.file_logger.bot_log") as logged:
            self.assertIsNone(self.read(section))
            self.assertIsNone(self.read(section))
            self.assertIsNone(self.read(section))
        self.assertEqual(logged.call_count, 1)
        self.assertIn("[COMBO] rows unavailable: ValueError: boom", logged.call_args.args[0])
        self.assertEqual(logged.call_args.args[1], "TXT")

    def test_an_invalid_stored_row_yields_no_belief(self):
        section = {"active": "deep", "overrides": {},
                   "rows": {"deep": {"star": {"auto": "bogus"}}}}
        with mock.patch("core.file_logger.bot_log") as logged:
            self.assertIsNone(self.read(section))
        self.assertEqual(logged.call_count, 1)
        self.assertIn("[COMBO] rows unavailable:", logged.call_args.args[0])

    def test_an_unknown_preset_yields_no_belief(self):
        with mock.patch("core.file_logger.bot_log") as logged:
            self.assertIsNone(self.read({"active": "nope", "overrides": {}}, name="nope"))
        self.assertIn("unknown combo row preset 'nope'", logged.call_args.args[0])

    def test_a_store_that_was_not_read_yields_no_belief_and_no_log(self):
        """The conservative fallback record is not the owner's: its rows are
        not used either."""
        with mock.patch("core.file_logger.bot_log") as logged:
            self.assertIsNone(self.read({"active": "deep", "overrides": {}}, available=False))
        logged.assert_not_called()

    def test_snapshot_carries_combo_rows_when_available(self):
        rows = rows_deep()
        with mock.patch.object(beliefs, "combo_rows_belief",
                               return_value=Belief(rows, "test", NOW)):
            snap = beliefs.snapshot(NOW, remember=False)
        self.assertIs(snap["combo_rows"].value, rows)
        with mock.patch.object(beliefs, "combo_rows_belief", return_value=None):
            snap = beliefs.snapshot(NOW, remember=False)
        self.assertNotIn("combo_rows", snap)
        for gone in ("combo_actuate", "saving", "hold_pulse"):
            self.assertNotIn(gone, snap)


class ArbiterComboTest(unittest.TestCase):
    def setUp(self):
        beliefs._combo_errors.clear()
        self.addCleanup(beliefs._combo_errors.clear)

    def test_the_combo_is_the_row_answer_with_a_copy_of_the_row(self):
        rows = rows_deep()
        decision = arbiter.decide(make(rows), NOW)
        self.assertIsInstance(decision.combo, dict)
        self.assertEqual(set(decision.combo),
                         {"row", "auto", "pulse", "extra", "drones", "backup", "why",
                          "row_value"})
        self.assertEqual(decision.combo["row"], "other")
        self.assertEqual(decision.combo["row_value"], rows["other"])
        self.assertIsNot(decision.combo["row_value"], rows["other"])
        # The decision's own fields are that answer.
        self.assertEqual(decision.bomb, decision.combo["auto"])
        self.assertEqual(decision.bomb, "plenty")
        self.assertEqual(decision.bomb_because, decision.combo["why"])
        self.assertTrue(decision.combo["pulse"])
        self.assertEqual(decision.hand, {"bomb": "transmuter", "style": "hold"})
        self.assertEqual(decision.suit, tuple(decision.combo["drones"]))

    def test_a_combo_error_does_not_touch_the_table_fields(self):
        base = arbiter.decide(make(rows_deep()), NOW)
        bad = make({"star": {"auto": "bogus"}})
        with mock.patch("core.file_logger.bot_log"):
            decision = arbiter.decide(bad, NOW)
        self.assertEqual(set(decision.combo), {"error"})
        self.assertIn("KeyError", decision.combo["error"])
        self.assertIsNone(decision.bomb)
        self.assertIsNone(decision.hand)
        self.assertIsNone(decision.suit)
        for name in ("chain", "drone_mode", "right_toggle", "toggles", "mine_holds",
                     "activity", "claim"):
            self.assertEqual(getattr(decision, name), getattr(base, name), name)

    def test_claim_memory_changes_only_the_claim_and_combo(self):
        rows = rows_deep()
        snap = make(rows)
        snap["floor"] = belief(35)
        without = arbiter.decide(snap, NOW, claim_memory={})
        with_hold = arbiter.decide(
            snap, NOW, claim_memory={"delve": {"floor": 35, "expires": NOW + 45}})
        self.assertEqual(without.claim["activity"], "climb")
        self.assertEqual(with_hold.claim["activity"], "delve")
        self.assertEqual((without.activity, with_hold.activity), ("climb", "delve"))
        self.assertEqual(without.bomb, "plenty")         # both claims use the `other` row
        for name in ("bomb", "bomb_because", "hand", "suit", "suit_because",
                     "chain", "drone_mode", "right_toggle", "toggles", "mine_holds"):
            self.assertEqual(getattr(without, name), getattr(with_hold, name), name)

    def test_the_combo_receives_the_forced_bomb_and_the_pause(self):
        rows = rows_deep()
        forced = make(rows)
        forced["forced"] = belief("transmuter")
        with mock.patch.object(arbiter.combos, "decide",
                               wraps=combos.decide) as called:
            decision = arbiter.decide(forced, NOW)
        self.assertEqual(called.call_args.args[3], "transmuter")
        self.assertFalse(called.call_args.args[4])
        combo = decision.combo
        self.assertIsNone(combo["row"])
        self.assertEqual(combo["auto"], "transmuter")
        self.assertFalse(combo["pulse"])
        self.assertEqual(combo["extra"], {"clicks": 0})
        self.assertIsNone(combo["drones"])
        self.assertIn("forced", combo["why"])

        paused = make(rows)
        paused["automation_paused"] = belief(True)
        with mock.patch.object(arbiter.combos, "decide",
                               wraps=combos.decide) as called:
            decision = arbiter.decide(paused, NOW)
        self.assertIsNone(called.call_args.args[3])
        self.assertTrue(called.call_args.args[4])
        combo = decision.combo
        self.assertEqual(combo["row"], "other")
        self.assertIsNone(combo["auto"])
        self.assertFalse(combo["pulse"])
        self.assertEqual(combo["extra"], {"clicks": 0})
        self.assertIsNone(combo["drones"])
        self.assertIn("Paused", combo["why"])

    def test_finish_journals_combo_and_the_rows_only_when_they_change(self):
        rows = rows_deep()
        snap = make(rows)
        decision = arbiter.decide(snap, NOW)
        arbiter._last_claim_memory = None
        arbiter._last_combo_rows = None
        with tempfile.TemporaryDirectory(prefix="combo-journal-") as tmp, \
                mock.patch.object(s, "TEMP_DIR", tmp):
            first = arbiter._finish("exp_autofire", NOW, "ok", {}, decision, [], [],
                                    snap, ["autofire"], None)
            second = arbiter._finish("exp_autofire", NOW, "ok", {}, decision, [], [],
                                     snap, ["autofire"], None)
            with open(os.path.join(tmp, arbiter.JOURNAL), encoding="utf-8") as fh:
                lines = [json.loads(line) for line in fh if line.strip()]
        journaled = {key: value for key, value in decision.combo.items() if key != "row_value"}
        self.assertEqual(first["decision"]["combo"], journaled)
        self.assertIn("row_value", decision.combo)      # the worker still gets the row
        self.assertEqual(first["combo_rows"], rows)
        self.assertNotIn("combo_rows", first["beliefs"])
        self.assertNotIn("combo_rows", second)
        for line in lines[:2]:
            self.assertNotIn("row_value", line["decision"]["combo"])

    def test_rotation_rewrites_the_carried_rows_and_claim_memory(self):
        rows = rows_deep()
        snap = make(rows)
        decision = arbiter.decide(snap, NOW)
        arbiter._last_claim_memory = None
        arbiter._last_combo_rows = None
        arbiter._journal_written = None
        with tempfile.TemporaryDirectory(prefix="combo-rotate-") as tmp, \
                mock.patch.object(s, "TEMP_DIR", tmp):
            path = os.path.join(tmp, arbiter.JOURNAL)
            first = arbiter._finish("exp_autofire", NOW, "ok", {}, decision, [],
                                    [], snap, ["autofire"], None)
            second = arbiter._finish("exp_autofire", NOW, "ok", {}, decision, [],
                                     [], snap, ["autofire"], None)
            self.assertIn("combo_rows", first)
            self.assertIn("claim_memory", first)
            self.assertNotIn("combo_rows", second)
            self.assertNotIn("claim_memory", second)
            os.replace(path, path + ".1")       # a rotation leaves a new file
            third = arbiter._finish("exp_autofire", NOW, "ok", {}, decision, [],
                                    [], snap, ["autofire"], None)
            self.assertIn("combo_rows", third)
            self.assertIn("claim_memory", third)

    def test_a_failed_write_leaves_the_checkpoints_alone(self):
        rows = rows_deep()
        snap = make(rows)
        decision = arbiter.decide(snap, NOW)
        arbiter._last_claim_memory = None
        arbiter._last_combo_rows = None
        arbiter._journal_written = None
        with tempfile.TemporaryDirectory(prefix="combo-failed-") as tmp, \
                mock.patch.object(s, "TEMP_DIR", tmp):
            with mock.patch.object(arbiter, "write_journal", return_value=False):
                failed = arbiter._finish("exp_autofire", NOW, "ok", {}, decision,
                                         [], [], snap, ["autofire"], None)
            self.assertIn("combo_rows", failed)
            self.assertIsNone(arbiter._last_combo_rows)
            self.assertIsNone(arbiter._last_claim_memory)
            second = arbiter._finish("exp_autofire", NOW, "ok", {}, decision, [],
                                     [], snap, ["autofire"], None)
            self.assertIn("combo_rows", second)
            self.assertIn("claim_memory", second)
            third = arbiter._finish("exp_autofire", NOW, "ok", {}, decision, [],
                                    [], snap, ["autofire"], None)
            self.assertNotIn("combo_rows", third)

    def test_write_journal_reports_failure_and_success(self):
        with tempfile.TemporaryDirectory(prefix="combo-write-") as tmp:
            path = os.path.join(tmp, "sub", "decisions.jsonl")
            with mock.patch.object(arbiter.os, "makedirs",
                                   side_effect=OSError("denied")):
                self.assertFalse(arbiter.write_journal({"a": 1}, path))
            self.assertTrue(arbiter.write_journal({"a": 1}, path))
            self.assertTrue(os.path.exists(path))

    def test_journal_state_carries_no_pulse_settings(self):
        """The pulse and its clicks are in the journaled rows, not in settings."""
        current = types.SimpleNamespace(
            buy=types.SimpleNamespace(before_prestige=False),
            star_after_climb=True)
        with mock.patch.object(s, "STAR_CHASE_FROM_FLOOR", 48, create=True), \
                mock.patch("features.policy.strategy.current",
                           return_value=current):
            state = arbiter._journal_state("exp_autofire", {}, make())
        # Phase S3b: the old FLOOR_PRIORITY mode is the CLIMB_FIRST bool.
        self.assertEqual(state["settings"], {"PRESTIGE_TRANSMUTER": False,
                                             "CLIMB_FIRST": True,
                                             "STAR_CHASE_FROM_FLOOR": 48})


class FloorsClaimMemoryTest(unittest.TestCase):
    def test_decide_bomb_passes_the_claim_memory(self):
        snap = make()
        captured = {}

        def fake_decide(snap, now, claim_memory=None):
            captured["memory"] = claim_memory
            return arbiter.Decision(bomb="plenty", bomb_because="test")

        memory = {"delve": {"floor": 35, "expires": NOW + 30}}
        with mock.patch.object(beliefs, "snapshot", return_value=snap), \
                mock.patch.object(activities, "memory", return_value=memory), \
                mock.patch.object(arbiter, "decide", side_effect=fake_decide), \
                mock.patch.object(floors.S, "last_decision", None), \
                mock.patch.object(floors.S, "last_decision_ts", 0.0), \
                mock.patch.object(floors.S, "_hold_seen", (None, 0.0)), \
                mock.patch.object(floors.S, "_decision_published", -1), \
                mock.patch.dict(floors.S.last_trace, clear=True):
            got = floors._decide_bomb(30, 30, 100, None, lambda *a, **k: None, now=NOW)
        self.assertEqual(got, "plenty")
        self.assertEqual(captured["memory"], memory)


if __name__ == "__main__":
    unittest.main()
