"""PR 2 of docs/COMBO_ROWS_PLAN.md: combo rows in shadow.

Covers the combo_rows belief (cache, error, snapshot), Decision.combo and its
journal, the claim memory passed by floors._decide_bomb, the shared expected
difference classifier, and the combo replay. No ADB, no store, no bot.
"""
import json
import os
import tempfile
import types
import unittest
from unittest import mock

import config.settings as s
from config import strategies
from features import arbiter, beliefs, floors
from features.beliefs import Belief
from features.policy import activities, combo_diffs, combos
from features.policy import combos_legacy as cl
from features.policy import strategy as ps
from tools import strategy_replay

NOW = 1000.0
CFG = {"tiers": None, "resource_bombs": True, "resource_min": None, "excess": 1050,
       "excess_range": 100, "destruct_floor": 60, "destruct_min": 50,
       "chain_floor": 60, "mine_holds": False,
       "mine_holds_bomb_min": 300, "transmute_hold": "off", "transmute_hold_force": "off",
       "exp_buff_autofire": True, "deepest_floor": 40, "star_exp_min_floor": 25,
       "veinmorph_min_floor": 0, "star_max_floor": 48, "star_prefer": None,
       "delve_hold_s": 45.0, "veins_last_floor": 78, "climb_floor": 102}
LIVE_SETTINGS = {"TRANSMUTE_HOLD": "pulse", "TRANSMUTE_HOLD_CLICKS": 0}


def deep():
    return ps.Strategy(activities=frozenset({"delve"}),
                       floor_mode="contracts",
                       bombs=ps.Bombs(order=strategies.DEEP_BOMB_ORDER, park=(),
                                      exp=ps.Exp(after_exp_gain=24, from_floor=44,
                                                 excess_from_floor=38)))


def belief(value, exact=True):
    return Belief(value, "test", NOW, exact)


def rows_deep(settings=None):
    return cl.rows_from_legacy(settings or {}, {"active": "deep", "overrides": {}}, "deep")


def make(rows=None, **kw):
    b = {
        "floor": belief(30), "floor_guess": belief(30), "applied": belief("plenty"),
        "automation_paused": belief(False), "star_floor_active": belief(False),
        "parked_floor": belief(None), "target_floor": belief(None), "target_veins": belief(""),
        "target_ore": belief(False), "saving": belief(""), "delve_live": belief(False),
        "floor_hold_until": belief(0.0),
        "exp_buff": belief(False), "world1_done": belief(True),
        "cfg": belief({**CFG, **(kw.get("cfg") or {})}),
        "strategy": belief(deep().as_dict()),
    }
    for name in ("exp", "plenty", "transmuter", "mega", "infinity", "veinmorph"):
        b[f"bombs.{name}"] = belief({"plenty": 300, "transmuter": 400}.get(name, 0))
    if rows is not None:
        b["combo_rows"] = belief(rows)
    return b


class ComboRowsBeliefTest(unittest.TestCase):
    def setUp(self):
        beliefs._combo_cache.clear()
        beliefs._combo_errors.clear()

    def tearDown(self):
        beliefs._combo_cache.clear()
        beliefs._combo_errors.clear()

    def test_rows_come_from_the_legacy_settings_and_are_cached(self):
        record = types.SimpleNamespace(name="deep")
        section = {"active": "deep", "overrides": {"deep": {}}}
        with mock.patch.object(ps, "current", return_value=record), \
                mock.patch.object(ps, "_store_section", return_value=section), \
                mock.patch.object(s, "TRANSMUTE_HOLD", "pulse", create=True), \
                mock.patch.object(s, "TRANSMUTE_HOLD_CLICKS", 0, create=True), \
                mock.patch.object(cl, "rows_from_legacy",
                                  wraps=cl.rows_from_legacy) as rows_call:
            first = beliefs.combo_rows_belief()
            second = beliefs.combo_rows_belief()
            self.assertIsNotNone(first)
            self.assertEqual(first.source, "legacy settings")
            self.assertEqual(set(first.value), set(combos.ROWS))
            self.assertEqual(first.value["other"]["pulse"], "transmuter")
            self.assertEqual(second.value, first.value)
            self.assertEqual(rows_call.call_count, 1)
            section["overrides"]["deep"] = {"drones.protocol": "stars_bars"}
            third = beliefs.combo_rows_belief()
            self.assertEqual(rows_call.call_count, 2)
            self.assertIsNotNone(third)

    def test_a_setting_change_evicts_the_cache(self):
        record = types.SimpleNamespace(name="deep")
        section = {"active": "deep", "overrides": {}}
        with mock.patch.object(ps, "current", return_value=record), \
                mock.patch.object(ps, "_store_section", return_value=section), \
                mock.patch.object(cl, "rows_from_legacy",
                                  wraps=cl.rows_from_legacy) as rows_call:
            with mock.patch.object(s, "TRANSMUTE_HOLD", "pulse", create=True), \
                    mock.patch.object(s, "TRANSMUTE_HOLD_CLICKS", 0, create=True):
                beliefs.combo_rows_belief()
            with mock.patch.object(s, "TRANSMUTE_HOLD", "pulse", create=True), \
                    mock.patch.object(s, "TRANSMUTE_HOLD_CLICKS", 4, create=True):
                beliefs.combo_rows_belief()
        self.assertEqual(rows_call.call_count, 2)

    def test_an_error_logs_once_and_yields_no_belief(self):
        record = types.SimpleNamespace(name="deep")
        with mock.patch.object(ps, "current", return_value=record), \
                mock.patch.object(ps, "_store_section",
                                  return_value={"active": "deep", "overrides": {}}), \
                mock.patch.object(cl, "rows_from_legacy", side_effect=ValueError("boom")), \
                mock.patch("core.file_logger.bot_log") as logged:
            self.assertIsNone(beliefs.combo_rows_belief())
            self.assertIsNone(beliefs.combo_rows_belief())
            self.assertIsNone(beliefs.combo_rows_belief())
        self.assertEqual(logged.call_count, 1)
        self.assertIn("[COMBO] rows unavailable: ValueError: boom", logged.call_args.args[0])
        self.assertEqual(logged.call_args.args[1], "TXT")

    def test_snapshot_carries_combo_rows_when_available(self):
        rows = rows_deep()
        with mock.patch.object(beliefs, "combo_rows_belief",
                               return_value=Belief(rows, "test", NOW)):
            snap = beliefs.snapshot(NOW, remember=False)
        self.assertIs(snap["combo_rows"].value, rows)
        with mock.patch.object(beliefs, "combo_rows_belief", return_value=None):
            snap = beliefs.snapshot(NOW, remember=False)
        self.assertNotIn("combo_rows", snap)


class ArbiterComboTest(unittest.TestCase):
    def test_combo_is_journaled_beside_the_actuated_fields(self):
        rows = rows_deep()
        plain = make()
        base = arbiter.decide(plain, NOW)
        with_rows = make(rows)
        decision = arbiter.decide(with_rows, NOW)
        self.assertIsInstance(decision.combo, dict)
        self.assertFalse(decision.combo["actuated"])
        self.assertEqual(decision.combo["row"], "other")
        self.assertEqual(decision.combo["row_value"], rows["other"])
        self.assertIsNot(decision.combo["row_value"], rows["other"])
        self.assertNotIn("steps", decision.combo)
        for name in ("bomb", "bomb_because", "hand", "suit", "suit_because",
                     "suit_urgent", "chain", "drone_mode", "right_toggle",
                     "toggles", "mine_holds", "activity"):
            self.assertEqual(getattr(decision, name), getattr(base, name), name)
        self.assertIsNone(base.combo)

    def test_a_combo_error_does_not_touch_the_other_fields(self):
        plain = make()
        base = arbiter.decide(plain, NOW)
        bad = make({"star": {"auto": "bogus"}})
        decision = arbiter.decide(bad, NOW)
        self.assertIn("error", decision.combo)
        self.assertIn("KeyError", decision.combo["error"])
        for name in ("bomb", "bomb_because", "hand", "suit", "suit_because",
                     "chain", "drone_mode", "right_toggle", "toggles", "mine_holds",
                     "activity"):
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
        for name in ("bomb", "bomb_because", "hand", "suit", "suit_because",
                     "chain", "drone_mode", "right_toggle", "toggles", "mine_holds"):
            self.assertEqual(getattr(without, name), getattr(with_hold, name), name)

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
        self.assertEqual(first["combo"], decision.combo)
        self.assertEqual(first["combo_rows"], rows)
        self.assertNotIn("combo_rows", first["beliefs"])
        self.assertNotIn("combo_rows", second)
        self.assertEqual(lines[0]["combo"]["row_value"], rows["other"])
        self.assertEqual(lines[1]["combo"]["row_value"], rows["other"])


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
                mock.patch.object(arbiter, "decide", side_effect=fake_decide):
            got = floors._decide_bomb(True, 30, 100, "", None, True, None, None,
                                      lambda *a, **k: None, now=NOW)
        self.assertEqual(got, "plenty")
        self.assertEqual(captured["memory"], memory)


class ClassifierTest(unittest.TestCase):
    def test_mega_and_infinity_by_name(self):
        left, hits, _covered = combo_diffs.classify(
            {"claim_activity": "climb", "row": "other"}, {"auto": "mega"},
            {"auto": "infinity"}, {"auto"})
        self.assertFalse(left)
        self.assertIn("naming", hits)

    def test_a_star_move_keeps_the_old_starburst_suits(self):
        old = {"claim_activity": "star_follow", "row": "other",
               "drones": ("elixir", "bombbear", "starburst")}
        new = {"claim_activity": "star_follow", "row": "other",
               "drones": ("elixir", "bombbear", "frogger")}
        ctx = {"claim_activity": "star_follow", "row": "other", "exact": True}
        left, hits, _covered = combo_diffs.classify(ctx, old, new, {"drones"})
        self.assertFalse(left)
        self.assertIn("star_while_moving", hits)


def replay_record(rows=None, **kw):
    from tests.test_strategy_replay import record
    rec = record(floor=30, applied="plenty", plenty=300, transmuter=400,
                 actuated="plenty", **kw)
    rec["decision"] = {"bomb": "plenty",
                       "hand": {"bomb": "transmuter", "style": "hold"},
                       "suit_because": "test"}
    if rows is not None:
        rec["suit_table"] = list(rows["other"]["drones"])
    return rec


class ComboReplayTest(unittest.TestCase):
    def test_a_record_uses_its_rows_and_carries_them_forward(self):
        rows = rows_deep(LIVE_SETTINGS)
        first = replay_record(rows)
        first["combo_rows"] = rows
        second = replay_record(rows)
        out = strategy_replay.replay_combos([first, second], settings=LIVE_SETTINGS)
        self.assertEqual(out["records"], 2)
        self.assertEqual(out["compared"], 2)
        self.assertEqual(out["equal"], 2)
        self.assertEqual(out["differences"], 0)
        self.assertEqual(out["rows_sources"], {"record": 1, "carried": 1})
        self.assertEqual(out["unexpected"], [])

    def test_without_record_rows_the_settings_fallback_is_used(self):
        rows = rows_deep(LIVE_SETTINGS)
        rec = replay_record(rows)
        out = strategy_replay.replay_combos([rec], settings=LIVE_SETTINGS)
        self.assertEqual(out["rows_sources"], {"fallback": 1})
        self.assertEqual(out["equal"], 1)

    def test_pulse_records_are_replayed_not_skipped(self):
        rows = rows_deep(LIVE_SETTINGS)
        rec = replay_record(rows)
        rec["combo_rows"] = rows
        rec["settings"] = {"TRANSMUTE_HOLD": "pulse", "TRANSMUTE_HOLD_CLICKS": 0}
        out = strategy_replay.replay_combos([rec], settings=LIVE_SETTINGS)
        self.assertEqual(out["compared"], 1)
        self.assertEqual(out["equal"], 1)

    def test_the_settings_file_is_flattened(self):
        with tempfile.TemporaryDirectory(prefix="combo-settings-") as tmp:
            path = os.path.join(tmp, "user_settings.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"TRANSMUTE_HOLD": "pulse",
                           "bombs": {"BOMB_DESTRUCT_FLOOR": 90}}, fh)
            flat = strategy_replay.load_settings_file(path)
        self.assertEqual(flat["TRANSMUTE_HOLD"], "pulse")
        self.assertEqual(flat["BOMB_DESTRUCT_FLOOR"], 90)

    def test_cli_exit_codes(self):
        rows = rows_deep(LIVE_SETTINGS)
        equal = replay_record(rows)
        equal["combo_rows"] = rows
        unexpected = replay_record(rows)
        unexpected["actuated"] = "exp"
        with tempfile.TemporaryDirectory(prefix="combo-cli-") as tmp:
            good = os.path.join(tmp, "good.jsonl")
            bad = os.path.join(tmp, "bad.jsonl")
            settings_path = os.path.join(tmp, "settings.json")
            with open(good, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(equal) + "\n")
            with open(bad, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(unexpected) + "\n")
            with open(settings_path, "w", encoding="utf-8") as fh:
                json.dump(LIVE_SETTINGS, fh)
            with mock.patch("sys.stdout"):
                self.assertEqual(strategy_replay.main([good, "--combos"]), 0)
                self.assertEqual(strategy_replay.main(
                    [bad, "--combos", "--settings", settings_path]), 1)
            with mock.patch("sys.stderr"):
                self.assertEqual(strategy_replay.main(
                    [good, "--combos", "--settings", os.path.join(tmp, "missing")]), 2)


if __name__ == "__main__":
    unittest.main()
