"""The decision journal (`arbiter._finish`, temp/decisions.jsonl): the
decision, its claim, the claim memory and the run inputs a reader needs.

No ADB, no store: the journal is written to a temporary directory.
"""
import json
import os
import tempfile
import unittest
from unittest import mock

import config.settings as s
from features import arbiter
from features.beliefs import Belief
from features.policy import strategy as ps
from tests import test_arbiter as ta

NOW = 1000.0
HOLD_HAND = {"bomb": "transmuter", "style": "hold"}


def deep():
    return ps.Strategy(activities=frozenset({"delve"}))


def belief(value, exact=True):
    return Belief(value, "test", NOW, exact)


def make(rows=None):
    b = {
        "floor": belief(30), "floor_guess": belief(30), "applied": belief("plenty"),
        "automation_paused": belief(False), "star_floor_active": belief(False),
        "parked_floor": belief(None), "target_floor": belief(None), "target_veins": belief(""),
        "delve_live": belief(False), "floor_hold_until": belief(0.0),
        "exp_buff": belief(False), "world1_done": belief(True),
        "cfg": belief(dict(ta.CFG)), "strategy": belief(deep().as_dict()),
        "combo_rows": belief(rows if rows is not None else ta.preset_rows("deep")),
    }
    for name in ("exp", "plenty", "transmuter", "mega", "infinity", "veinmorph"):
        b[f"bombs.{name}"] = belief({"plenty": 300, "transmuter": 400}.get(name, 0))
    return b


class JournalTest(unittest.TestCase):
    def test_decide_takes_the_row_answer(self):
        """The combo row is the decision, not a shadow next to it."""
        d = arbiter.decide(make(ta.rows_with(auto="transmuter")), NOW)
        self.assertEqual(d.bomb, "transmuter")
        self.assertEqual(d.bomb_because, "Everything else: Transmuter Bomb")
        self.assertEqual(d.bomb_because, d.combo["why"])

    def test_a_claim_error_is_journaled_not_raised(self):
        snap = make()
        with mock.patch.object(arbiter.claims_policy, "params_from",
                               side_effect=ValueError("bad claim")):
            d = arbiter.decide(snap, NOW)
        self.assertIsNone(d.claim)
        self.assertEqual(d.claims, ())
        self.assertIn("ValueError", d.claim_error)

    def test_finish_journals_the_memory_the_decision_used(self):
        # A decide call that passes no memory journals {} even when the
        # module's claim memory is non-empty.
        snap = make()
        memory = {"delve": {"floor": 35, "expires": NOW + 30}}
        with mock.patch.object(arbiter.claims_policy, "memory", return_value=memory):
            d = arbiter.decide(snap, NOW)
            arbiter._last_claim_memory = None
            with tempfile.TemporaryDirectory(prefix="policy-journal-") as tmp, \
                    mock.patch.object(s, "TEMP_DIR", tmp):
                rec = arbiter._finish("exp_autofire", NOW, "ok", {}, d, [], [],
                                      snap, ["autofire"], None)
        self.assertEqual(rec["claim_memory"], {})
        self.assertEqual(d.claim_memory, {})

    def test_the_claim_memory_is_written_only_when_it_changes(self):
        snap = make()
        d = arbiter.decide(snap, NOW)
        arbiter._last_claim_memory = None
        with tempfile.TemporaryDirectory(prefix="policy-journal-") as tmp, \
                mock.patch.object(s, "TEMP_DIR", tmp):
            first = arbiter._finish("exp_autofire", NOW, "ok", {}, d, [], [],
                                    snap, ["autofire"], None)
            second = arbiter._finish("exp_autofire", NOW, "ok", {}, d, [], [],
                                     snap, ["autofire"], None)
        self.assertIn("claim_memory", first)
        self.assertNotIn("claim_memory", second)

    def test_the_table_error_is_journaled_not_raised(self):
        snap = make()
        with mock.patch.object(arbiter.drones, "right_toggle", side_effect=TypeError("bad row")), \
                mock.patch.object(arbiter, "_combo_error"):
            d = arbiter.decide(snap, NOW)
        self.assertIsNone(d.bomb)
        self.assertEqual(d.chain_because, "table error: TypeError: bad row")
        self.assertEqual(d.right_because, d.chain_because)
        self.assertEqual(d.combo, {"error": "RuntimeError: table facts unavailable"})
        self.assertTrue(d.bomb_because.startswith("no combo row decision:"))
        self.assertEqual(d.activity, "climb")           # the claim is still made

    def test_finish_writes_the_bomb_the_claim_and_the_run_inputs(self):
        snap = make(ta.rows_with(pulse="off"))
        d = arbiter.decide(snap, NOW)
        arbiter._last_claim_memory = None
        with tempfile.TemporaryDirectory(prefix="policy-journal-") as tmp, \
                mock.patch.object(s, "TEMP_DIR", tmp):
            rec = arbiter._finish("exp_autofire", NOW, "ok", {"forced": "transmuter"}, d,
                                  [], [], snap, ["autofire"], None)
            path = os.path.join(tmp, arbiter.JOURNAL)
            self.assertTrue(os.path.exists(path))
            with open(path, encoding="utf-8") as fh:
                lines = [json.loads(line) for line in fh if line.strip()]
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["decision"]["bomb"], d.bomb)
        self.assertEqual(lines[0]["decision"]["bomb_because"], d.bomb_because)
        self.assertIn("claim", lines[0])
        self.assertEqual(lines[0]["claim"]["activity"], "climb")
        self.assertEqual(lines[0]["claims"], ["climb"])
        self.assertIsNone(lines[0]["claim_error"])
        self.assertIsInstance(lines[0]["claim_memory"], dict)
        self.assertEqual(lines[0]["forced"], "transmuter")      # from the check's trace
        self.assertIn("target_prestige_hold", lines[0])
        self.assertEqual(set(lines[0]["settings"]),
                         {"PRESTIGE_TRANSMUTER", "FLOOR_PRIORITY", "STAR_CHASE_FROM_FLOOR"})
        for gone in ("legacy_owner", "legacy_bomb", "legacy_because", "suit_actuate",
                     "suit_switch", "suit_interim", "exp_gate_open"):
            self.assertNotIn(gone, lines[0])
        self.assertNotIn("actuated", lines[0]["decision"]["combo"])
        self.assertEqual(rec["decision"]["bomb"], d.bomb)
        self.assertEqual(d.bomb, "plenty")
        self.assertIsNone(rec["decision"]["hand"])       # the row has no pulse: no background input

    def test_the_journal_carries_the_hand(self):
        """Owner 2026-12-12: the decision says which background input the
        worker sends, so the journal must carry it (a row with the pulse)."""
        snap = make()
        d = arbiter.decide(snap, NOW)
        self.assertEqual(d.bomb, "plenty")
        self.assertEqual(d.hand, HOLD_HAND)
        with tempfile.TemporaryDirectory(prefix="policy-journal-") as tmp, \
                mock.patch.object(s, "TEMP_DIR", tmp):
            rec = arbiter._finish("exp_autofire", NOW, "ok", {}, d, [], [], snap,
                                  ["autofire"], None)
        self.assertEqual(rec["decision"]["hand"], HOLD_HAND)


if __name__ == "__main__":
    unittest.main()
