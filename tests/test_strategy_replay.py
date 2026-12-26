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


def record(floor=30, applied="plenty", actuated="plenty", arbiter="plenty", legacy=None,
           transmute_hold="off", force="off", stage="exp_autofire", **kw):
    return {"ts": NOW, "time": "2026-12-12 00:00:00", "stage": stage,
            "beliefs": beliefs.to_json(make(floor=floor, applied=applied, **kw), NOW),
            "strategy": deep().as_dict(), "actuated": actuated, "legacy_bomb": legacy,
            "decision": {"autofire": arbiter},
            "settings": {"TRANSMUTE_HOLD": transmute_hold, "TRANSMUTE_HOLD_FORCE": force}}


class TrialTest(unittest.TestCase):
    def test_the_adopted_and_off_modes_are_replayed(self):
        self.assertFalse(strategy_replay.is_trial(record(transmute_hold="pulse")))
        self.assertFalse(strategy_replay.is_trial(record(transmute_hold="off")))
        self.assertFalse(strategy_replay.is_trial({"stage": "exp_autofire"}))

    def test_trial_variants_are_skipped(self):
        # owner 2026-12-26: "pulse" is the adopted mode now, not a trial variant
        self.assertTrue(strategy_replay.is_trial(record(transmute_hold="long")))
        self.assertTrue(strategy_replay.is_trial(record(transmute_hold="alternate")))
        self.assertTrue(strategy_replay.is_trial(record(transmute_hold="something")))
        self.assertTrue(strategy_replay.is_trial(record(transmute_hold="inverted")))
        banded = record(transmute_hold="pulse")
        banded["settings"]["TRANSMUTE_HOLD_BANDS"] = "60:alternate,1:inverted"
        self.assertTrue(strategy_replay.is_trial(banded))
        banded["settings"]["TRANSMUTE_HOLD_BANDS"] = "60:pulse"
        self.assertFalse(strategy_replay.is_trial(banded))

    def test_force_is_skipped(self):
        self.assertTrue(strategy_replay.is_trial(record(transmute_hold="pulse", force="hold_floor")))


class ReplayTest(unittest.TestCase):
    def test_beliefs_are_rebuilt_with_their_age(self):
        rec = record()
        rec["beliefs"]["floor"]["age_s"] = 5.0
        b = strategy_replay.beliefs_from(rec)
        self.assertEqual(b["floor"].value, 30)
        self.assertEqual(b["floor"].ts, NOW - 5.0)
        self.assertTrue(b["floor"].exact)

    def test_a_pre_phase_3a_strategy_gets_the_preset_bomb_data(self):
        # Journals before the phase 3a deploy store only the Exp rule fields.
        rec = record(floor=65, applied="exp", exp=900, plenty=700, transmuter=2300)
        rec["strategy"] = {"name": "deep",
                           "bombs": {"exp": {"rule": "exp_gain_gate",
                                             "floor_estimate_ok": False,
                                             "first": False}}}
        filled = strategy_replay._strategy(rec, strategy_replay.beliefs_from(rec))
        self.assertEqual(tuple(filled["bombs"]["order"]), strategies.DEEP_BOMB_ORDER)
        self.assertEqual(tuple(filled["bombs"]["park"]), ())
        self.assertEqual(filled["bombs"]["exp"]["from_floor"], 44)
        out = strategy_replay.replay_one(rec)
        self.assertEqual(out["table"], "transmuter")
        self.assertNotIn("skipped", out)

    def test_the_live_hold_trace_is_replayed_and_the_forced_trial_skipped(self):
        rec = record(floor=30, applied="plenty", plenty=400, transmuter=2600)
        rec["beliefs"]["target_floor"] = belief(30)
        rec["legacy"] = {"transmute_hold": "transmute hold: Plenty on auto-fire, "
                                             "the Transmuter held (400 / 2600 charges)"}
        self.assertFalse(strategy_replay.is_trial(rec))
        self.assertEqual(strategy_replay.replay_one(rec)["table"], "plenty")
        rec["legacy"] = {"transmute_hold": "transmute hold forced on the hold floor "
                                           "over exp: Plenty on auto-fire, the Transmuter held"}
        self.assertTrue(strategy_replay.is_trial(rec))

    def test_the_recorded_run_facts_are_used(self):
        rec = record(floor=50, applied="plenty", exp=1200, plenty=700)
        rec["exp_gate_open"] = False
        rec["settings"]["STAR_CHASE_FROM_FLOOR"] = 50
        beliefs_now = strategy_replay.beliefs_from(rec)
        self.assertNotIn("exp_gain_ready", beliefs_now["cfg"].value)
        facts = strategy_replay._record_facts(beliefs_now, rec)
        self.assertFalse(facts["cfg"].value["exp_gain_ready"])
        self.assertEqual(facts["cfg"].value["climb_floor"], 50)

    def test_replay_compares_table_with_actuated_and_arbiter(self):
        records = [
            record(floor=30, plenty=300, transmuter=400, legacy="transmuter"),  # table transmuter
            record(floor=64, applied="infinity", mega=900, infinity=600,
                   actuated="infinity", arbiter="infinity", legacy="infinity"),  # table infinity
            record(transmute_hold="alternate"),                  # trial: skipped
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
        self.assertEqual(out["agree_legacy"], 2)          # "transmuter" vs "transmuter", "infinity"
        self.assertEqual(out["legacy_records"], 2)
        self.assertEqual(
            out["groups"]["table transmuter != actuated plenty / arbiter plenty / legacy transmuter"]["count"], 1)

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

    def test_a_remembered_hold_is_recomputed_with_the_recorded_memory(self):
        rec = record(floor=35)
        rec["claim"] = {"activity": "delve", "floor": 35, "expires": NOW + 30,
                        "why": "contract hold remembered, 30s left"}
        rec["claim_memory"] = {"delve": {"floor": 35, "expires": NOW + 30}}
        out = strategy_replay.replay([rec])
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

    def test_the_claim_owner_map_only_names_what_legacy_can_emit(self):
        # Review follow-up 1 (M1): prestige has no floor-manager owner, hold
        # is the floor Auto guard's answer, not star.
        self.assertIsNone(strategy_replay.CLAIM_LEGACY_OWNER["prestige"])
        self.assertEqual(strategy_replay.CLAIM_LEGACY_OWNER["hold"], "floor_auto")
        self.assertEqual(strategy_replay.CLAIM_LEGACY_OWNER["climb"], "floor_auto")

    def test_a_claim_evaluation_error_is_reported_without_stopping(self):
        from unittest import mock
        from features.policy import activities
        rec = record()
        with mock.patch.object(activities, "params_from", side_effect=ValueError("bad claim")):
            out = strategy_replay.replay([rec])
        self.assertEqual(out["replayed"], 1)
        self.assertEqual(out["claim_errors"], 1)
        self.assertTrue(any("claim_error" in item for item in out["claim_disagreements"]))

    def test_old_journals_get_the_floor_activities_from_the_mode(self):
        strategy = {"floor_mode": "delve_stars", "activities": ["target_farm", "delve"]}
        filled = strategy_replay._with_activities(strategy)
        self.assertTrue({"star_park", "star_follow", "vein_spend"} <= set(filled["activities"]))
        self.assertIn("target_farm", filled["activities"])
        contracts = strategy_replay._with_activities(
            {"floor_mode": "contracts", "activities": ["target_farm"]})
        self.assertNotIn("star_follow", contracts["activities"])

    def test_the_preset_fills_only_absent_bomb_keys(self):
        strategy = {"name": "deep", "bombs": {"order": [], "park": []}}
        filled = strategy_replay._with_bomb_data(strategy)
        self.assertEqual(filled["bombs"]["order"], [])
        self.assertEqual(filled["bombs"]["park"], [])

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
