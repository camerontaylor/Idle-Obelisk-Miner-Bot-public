"""The decision journal: phase 3a wrote `table` next to `actuated`; since
phase 3c the table's bomb IS the decision (`decision.bomb`).

No ADB, no store: the journal is written to a temporary directory.
"""
import json
import os
import tempfile
import unittest
from unittest import mock

import config.settings as s
from config import strategies
from features import arbiter
from features.beliefs import Belief
from features.policy import autofire
from features.policy import strategy as ps

NOW = 1000.0
CFG = {"tiers": None, "resource_bombs": True, "resource_min": None, "excess": 1050,
       "excess_range": 100, "destruct_floor": 60, "destruct_min": 50,
       "grainbow_max_floor": 30, "chain_floor": 60, "mine_holds": False,
       "mine_holds_bomb_min": 300, "transmute_hold": "off", "transmute_hold_force": "off",
       "exp_buff_autofire": True, "deepest_floor": 40, "star_exp_min_floor": 25,
       "veinmorph_min_floor": 0, "star_max_floor": 48, "star_prefer": None}


def deep():
    return ps.Strategy(activities=frozenset({"delve"}),
                       bombs=ps.Bombs(order=strategies.DEEP_BOMB_ORDER,
                                      exp=ps.Exp(after_exp_gain=24, from_floor=44,
                                                 excess_from_floor=38)))


def belief(value, exact=True):
    return Belief(value, "test", NOW, exact)


def make():
    b = {
        "floor": belief(30), "floor_guess": belief(30), "applied": belief("plenty"),
        "automation_paused": belief(False), "star_floor_active": belief(False),
        "parked_floor": belief(None), "target_floor": belief(None), "target_veins": belief(""),
        "target_ore": belief(False), "saving": belief(""), "delve_live": belief(False),
        "grainbow_release_until": belief(0.0), "floor_hold_until": belief(0.0),
        "exp_buff": belief(False), "world1_done": belief(True),
        "cfg": belief(dict(CFG)), "strategy": belief(deep().as_dict()),
    }
    for name in ("exp", "plenty", "transmuter", "mega", "infinity", "veinmorph"):
        b[f"bombs.{name}"] = belief({"plenty": 300, "transmuter": 400}.get(name, 0))
    return b


class JournalTest(unittest.TestCase):
    def test_decide_takes_the_table_answer(self):
        """Phase 3c: the table is the decision, not a shadow next to it."""
        snap = make()
        d = arbiter.decide(snap, arbiter.intents_from(snap, NOW), NOW)
        self.assertEqual((d.bomb, d.bomb_because), autofire.table(snap, deep(), now=NOW))
        self.assertEqual(d.bomb, "transmuter")
        self.assertIn("value order", d.bomb_because)

    def test_a_claim_error_is_journaled_not_raised(self):
        snap = make()
        with mock.patch.object(arbiter.claims_policy, "params_from",
                               side_effect=ValueError("bad claim")):
            d = arbiter.decide(snap, arbiter.intents_from(snap, NOW), NOW)
        self.assertIsNone(d.claim)
        self.assertEqual(d.claims, ())
        self.assertIn("ValueError", d.claim_error)

    def test_finish_journals_the_memory_the_decision_used(self):
        # Review follow-up 1 (CR F2): the actuated decide call passes no
        # memory, so its record must carry {} even when the shadow memory is
        # non-empty.
        snap = make()
        memory = {"delve": {"floor": 35, "expires": NOW + 30}}
        with mock.patch.object(arbiter.claims_policy, "memory", return_value=memory):
            d = arbiter.decide(snap, arbiter.intents_from(snap, NOW), NOW)
            arbiter._last_claim_memory = None
            with tempfile.TemporaryDirectory(prefix="policy-journal-") as tmp, \
                    mock.patch.object(s, "TEMP_DIR", tmp):
                rec = arbiter._finish("exp_autofire", NOW, "ok", {}, d, [], [], [],
                                      snap, ["autofire"], None)
        self.assertEqual(rec["claim_memory"], {})
        self.assertEqual(d.claim_memory, {})

    def test_the_claim_memory_is_written_only_when_it_changes(self):
        snap = make()
        d = arbiter.decide(snap, arbiter.intents_from(snap, NOW), NOW)
        arbiter._last_claim_memory = None
        with tempfile.TemporaryDirectory(prefix="policy-journal-") as tmp, \
                mock.patch.object(s, "TEMP_DIR", tmp):
            first = arbiter._finish("exp_autofire", NOW, "ok", {}, d, [], [], [],
                                    snap, ["autofire"], None)
            second = arbiter._finish("exp_autofire", NOW, "ok", {}, d, [], [], [],
                                     snap, ["autofire"], None)
        self.assertIn("claim_memory", first)
        self.assertNotIn("claim_memory", second)

    def test_the_table_error_is_journaled_not_raised(self):
        snap = make()
        malformed = deep().as_dict()
        malformed["bombs"]["order"] = 5        # the arbiter reads only bombs.exp.first
        snap["strategy"] = belief(malformed)
        d = arbiter.decide(snap, arbiter.intents_from(snap, NOW), NOW)
        self.assertIsNone(d.bomb)
        self.assertIn("table error", d.bomb_because)

    def test_finish_writes_the_bomb_and_the_hold_settings(self):
        snap = make()
        d = arbiter.decide(snap, arbiter.intents_from(snap, NOW), NOW)
        arbiter._last_claim_memory = None
        with tempfile.TemporaryDirectory(prefix="policy-journal-") as tmp, \
                mock.patch.object(s, "TEMP_DIR", tmp):
            rec = arbiter._finish("exp_autofire", NOW, "ok", {"forced": "transmuter"}, d,
                                  [], [], [], snap, ["autofire"], None)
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
        self.assertIn("legacy_owner", lines[0])
        self.assertIn("target_prestige_hold", lines[0])
        self.assertIn("settings", lines[0])
        self.assertIn("TRANSMUTE_HOLD", lines[0]["settings"])
        self.assertIn("TRANSMUTE_HOLD_FORCE", lines[0]["settings"])
        self.assertIn("TRANSMUTE_HOLD_BANDS", lines[0]["settings"])
        self.assertEqual(rec["decision"]["bomb"], d.bomb)
        self.assertIsNone(rec["decision"]["hand"])       # mask off: no background input

    def test_the_journal_carries_the_hand(self):
        """Owner 2026-12-12: the decision says which background input the
        worker sends, so the journal must carry it (TRANSMUTE_HOLD=long)."""
        snap = make()
        snap["cfg"] = belief({**CFG, "transmute_hold": "long"})
        d = arbiter.decide(snap, arbiter.intents_from(snap, NOW), NOW)
        self.assertEqual(d.bomb, "plenty")
        self.assertEqual(d.hand, {"bomb": "transmuter", "style": "hold"})
        with tempfile.TemporaryDirectory(prefix="policy-journal-") as tmp, \
                mock.patch.object(s, "TEMP_DIR", tmp):
            rec = arbiter._finish("exp_autofire", NOW, "ok", {}, d, [], [], [], snap,
                                  ["autofire"], None)
        self.assertEqual(rec["decision"]["hand"], {"bomb": "transmuter", "style": "hold"})


if __name__ == "__main__":
    unittest.main()
