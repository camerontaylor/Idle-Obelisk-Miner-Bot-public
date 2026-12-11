"""The phase 3a journal replay (tools/strategy_replay.py).

Synthetic records only: no saturn journal, no store, no ADB.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from config import strategies
from features import beliefs
from features.beliefs import Belief
from features.policy import strategy as ps
from tools import strategy_replay

NOW = 1000.0
CFG = {"excess": 1050, "excess_range": 100, "destruct_floor": 60, "destruct_min": 50,
       "star_max_floor": 48, "star_prefer": None, "resource_bombs": True, "resource_min": None,
       "grainbow_max_floor": 30, "chain_floor": 60, "mine_holds": False, "mine_holds_bomb_min": 300,
       "transmute_hold": "off", "transmute_hold_force": "off", "exp_buff_autofire": True,
       "deepest_floor": 40, "star_exp_min_floor": 25, "veinmorph_min_floor": 0, "tiers": None}


def deep():
    return ps.Strategy(activities=frozenset({"delve"}),
                       bombs=ps.Bombs(order=strategies.DEEP_BOMB_ORDER, park=(),
                                      exp=ps.Exp(after_exp_gain=24, from_floor=44,
                                                 excess_from_floor=38)))


def belief(value, exact=True):
    return Belief(value, "test", NOW, exact)


def make(floor=30, applied="plenty", **kw):
    b = {
        "floor": belief(floor), "floor_guess": belief(floor), "applied": belief(applied),
        "automation_paused": belief(False), "star_floor_active": belief(False),
        "parked_floor": belief(None), "target_floor": belief(None), "target_veins": belief(""),
        "target_ore": belief(False), "saving": belief(""), "delve_live": belief(False),
        "grainbow_release_until": belief(0.0), "floor_hold_until": belief(0.0),
        "exp_buff": belief(False), "world1_done": belief(True),
        "cfg": belief({**CFG, **(kw.get("cfg") or {})}),
    }
    for name in ("exp", "plenty", "transmuter", "mega", "infinity", "veinmorph"):
        b[f"bombs.{name}"] = belief(kw.get(name, 0))
    return b


def record(floor=30, applied="plenty", actuated="plenty", arbiter="plenty",
           transmute_hold="off", force="off", stage="exp_autofire", **kw):
    return {"ts": NOW, "time": "2026-12-12 00:00:00", "stage": stage,
            "beliefs": beliefs.to_json(make(floor=floor, applied=applied, **kw), NOW),
            "strategy": deep().as_dict(), "actuated": actuated,
            "decision": {"autofire": arbiter},
            "settings": {"TRANSMUTE_HOLD": transmute_hold, "TRANSMUTE_HOLD_FORCE": force}}


class TrialTest(unittest.TestCase):
    def test_the_adopted_and_off_modes_are_replayed(self):
        self.assertFalse(strategy_replay.is_trial(record(transmute_hold="long")))
        self.assertFalse(strategy_replay.is_trial(record(transmute_hold="off")))
        self.assertFalse(strategy_replay.is_trial({"stage": "exp_autofire"}))

    def test_trial_variants_are_skipped(self):
        self.assertTrue(strategy_replay.is_trial(record(transmute_hold="pulse")))
        self.assertTrue(strategy_replay.is_trial(record(transmute_hold="alternate")))
        self.assertTrue(strategy_replay.is_trial(record(transmute_hold="something")))

    def test_force_is_skipped(self):
        self.assertTrue(strategy_replay.is_trial(record(transmute_hold="long", force="hold_floor")))


class ReplayTest(unittest.TestCase):
    def test_beliefs_are_rebuilt_with_their_age(self):
        rec = record()
        rec["beliefs"]["floor"]["age_s"] = 5.0
        b = strategy_replay.beliefs_from(rec)
        self.assertEqual(b["floor"].value, 30)
        self.assertEqual(b["floor"].ts, NOW - 5.0)
        self.assertTrue(b["floor"].exact)

    def test_replay_compares_table_with_actuated_and_arbiter(self):
        records = [
            record(floor=30, plenty=300, transmuter=400),        # table transmuter
            record(floor=64, applied="infinity", mega=900, infinity=600,
                   actuated="infinity", arbiter="infinity"),     # table infinity
            record(transmute_hold="pulse"),                      # trial: skipped
            record(stage="star_floor"),                          # not exp_autofire
        ]
        out = strategy_replay.replay(records)
        self.assertEqual(out["records"], 3)
        self.assertEqual(out["replayed"], 2)
        self.assertEqual(out["skipped_trial"], 1)
        self.assertEqual(out["errors"], 0)
        self.assertEqual(out["agree_actuated"], 1)
        self.assertEqual(out["agree_arbiter"], 1)
        self.assertEqual(out["agree_both"], 1)
        self.assertEqual(out["groups"]["table transmuter != actuated plenty"]["count"], 1)

    def test_the_claim_is_compared_with_the_recorded_claim_and_legacy_owner(self):
        rec = record()
        rec["claim"] = {"activity": "climb", "floor": "free", "expires": None,
                        "why": "no activity claims the floor"}
        rec["legacy_owner"] = "floor_auto"
        out = strategy_replay.replay([rec])
        self.assertEqual(out["claim_compared"], 1)
        self.assertEqual(out["claim_owner_agree"], 1)
        self.assertEqual(out["claim_recorded"], 1)
        self.assertEqual(out["claim_recompute_agree"], 1)
        self.assertEqual(out["claim_disagreements"], [])

    def test_a_claim_owner_disagreement_is_grouped(self):
        rec = record()
        rec["claim"] = {"activity": "climb", "floor": "free", "expires": None,
                        "why": "no activity claims the floor"}
        rec["legacy_owner"] = "target"
        out = strategy_replay.replay([rec])
        self.assertEqual(out["claim_owner_agree"], 0)
        self.assertEqual(
            out["claim_groups"]["claim climb (floor free) != legacy target"]["count"], 1)

    def test_a_record_without_a_strategy_is_counted_not_guessed(self):
        rec = record()
        rec["strategy"] = None
        out = strategy_replay.replay([rec])
        self.assertEqual(out["records"], 1)
        self.assertEqual(out["replayed"], 0)
        self.assertEqual(out["skipped_no_strategy"], 1)

    def test_a_table_error_is_counted_not_raised(self):
        rec = record()
        rec["cfg"] = None
        rec["beliefs"]["cfg"] = {"value": "not a dict", "source": "test", "exact": True, "age_s": 0}
        out = strategy_replay.replay([rec])
        self.assertEqual(out["records"], 1)
        self.assertEqual(out["errors"], 1)
        self.assertEqual(out["replayed"], 0)

    def test_main_reads_a_journal_and_reports(self):
        with tempfile.TemporaryDirectory(prefix="strategy-replay-") as tmp:
            path = os.path.join(tmp, "decisions.jsonl")
            with open(path, "w", encoding="utf-8") as fh:
                for rec in (record(), record(transmute_hold="pulse")):
                    fh.write(json.dumps(rec) + "\n")
            self.assertEqual(strategy_replay.main([path, "--json"]), 0)
            self.assertEqual(strategy_replay.main([os.path.join(tmp, "missing.jsonl")]), 2)


class CommandTest(unittest.TestCase):
    """Review follow-up 1: the documented command and its exit statuses."""

    def test_an_empty_readable_journal_succeeds(self):
        with tempfile.TemporaryDirectory(prefix="strategy-replay-") as tmp:
            path = os.path.join(tmp, "empty.jsonl")
            open(path, "w", encoding="utf-8").close()
            with mock.patch("sys.stdout"):
                self.assertEqual(strategy_replay.main([path]), 0)

    def test_no_openable_input_exits_two(self):
        """A directory that exists but cannot be opened is not a journal."""
        with tempfile.TemporaryDirectory(prefix="strategy-replay-") as tmp:
            path = os.path.join(tmp, "decisions.jsonl")
            os.mkdir(path)
            with mock.patch("sys.stdout"), mock.patch("sys.stderr"):
                self.assertEqual(strategy_replay.main([path]), 2)

    def test_the_documented_command_runs_from_the_repo_root(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(strategy_replay.__file__)))
        with tempfile.TemporaryDirectory(prefix="strategy-replay-") as tmp:
            path = os.path.join(tmp, "empty.jsonl")
            open(path, "w", encoding="utf-8").close()
            proc = subprocess.run(
                [sys.executable, os.path.join(root, "tools", "strategy_replay.py"), path],
                cwd=root, capture_output=True, text=True, timeout=180,
                env={**os.environ, "OBELISK_NO_DEVICE": "1"})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("exp_autofire records: 0", proc.stdout)


if __name__ == "__main__":
    unittest.main()
