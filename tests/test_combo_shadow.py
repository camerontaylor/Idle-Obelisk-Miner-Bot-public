"""PR 2 of docs/COMBO_ROWS_PLAN.md: combo rows in shadow.

Covers the combo_rows belief (cache, error, snapshot), Decision.combo and its
journal, the claim memory passed by floors._decide_bomb, the shared expected
difference classifier, and the combo replay. No ADB, no store, no bot.
"""
import copy
import io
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
        journaled = {key: value for key, value in decision.combo.items() if key != "row_value"}
        self.assertEqual(first["decision"]["combo"], journaled)
        self.assertIn("row_value", decision.combo)      # the worker still gets the row
        self.assertEqual(first["combo_rows"], rows)
        self.assertNotIn("combo_rows", first["beliefs"])
        self.assertNotIn("combo_rows", second)
        for line in lines[:2]:
            self.assertNotIn("row_value", line["decision"]["combo"])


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

    def test_a_guessed_floor_uses_a_static_pulse_and_keeps_guard_1_auto_expected(self):
        row_obj = {"auto": "plenty", "pulse": "transmuter",
                   "extra": {"clicks": 0}, "drones": "leave", "steps": []}
        old = {"auto": "plenty", "pulse": False, "clicks": 0, "drones": None,
               "applied": "plenty"}
        new = {"auto": "plenty", "raw_auto": "plenty", "pulse": True,
               "clicks": 0, "drones": None}
        ctx = {"claim_activity": "target_farm", "row": "target_ore",
               "exact": False, "row_obj": row_obj, "applied": "plenty"}
        left, hits, covered = combo_diffs.classify(ctx, old, new, {"pulse"})
        self.assertFalse(left)
        self.assertIn("guessed", hits)
        self.assertIn("pulse", covered)
        old = {"auto": "mega", "pulse": True, "clicks": 0, "drones": None,
               "applied": "mega"}
        new = {"auto": "plenty", "raw_auto": "plenty", "pulse": False,
               "clicks": 0, "drones": None}
        ctx = {"claim_activity": "climb", "row": "other", "exact": False,
               "row_obj": row_obj, "applied": "mega"}
        left, hits, covered = combo_diffs.classify(ctx, old, new, {"auto"})
        self.assertFalse(left)
        self.assertIn("guessed", hits)
        self.assertIn("auto", covered)

    def test_an_inexact_slot_explains_the_old_empty_suits(self):
        old = {"auto": "plenty", "pulse": True, "clicks": 0, "drones": None,
               "activity": "climb"}
        new = {"auto": "plenty", "raw_auto": "plenty", "pulse": True,
               "clicks": 0, "drones": ("elixir", "bombbear", "frogger")}
        ctx = {"claim_activity": "climb", "row": "other", "exact": True,
               "applied": "plenty", "applied_exact": False}
        left, hits, _covered = combo_diffs.classify(ctx, old, new, {"drones"})
        self.assertFalse(left)
        self.assertIn("unknown_slot", hits)
        ctx["applied_exact"] = True
        left, _hits, _covered = combo_diffs.classify(ctx, old, new, {"drones"})
        self.assertEqual(left, {"drones"})

    def test_a_drone_predicate_never_excuses_a_bomb(self):
        old = {"auto": "plenty", "pulse": True, "clicks": 0, "drones": None,
               "activity": "climb"}
        new = {"auto": "transmuter", "raw_auto": "transmuter", "pulse": True,
               "clicks": 0, "drones": ("elixir", "bombbear", "frogger")}
        ctx = {"claim_activity": "climb", "row": "other", "exact": True,
               "applied": "plenty", "applied_exact": False}
        left, hits, _covered = combo_diffs.classify(ctx, old, new, {"auto", "drones"})
        self.assertEqual(left, {"auto"})
        self.assertIn("unknown_slot", hits)

    def test_vein_spend_claim_only_explains_the_old_veinmorph_pick(self):
        ctx = {"claim_activity": "climb", "row": "other", "exact": True}
        old = {"auto": "mega", "pulse": True, "clicks": 0, "drones": None,
               "activity": "vein_spend"}
        new = {"auto": "plenty", "raw_auto": "plenty", "pulse": True,
               "clicks": 0, "drones": None}
        left, hits, _covered = combo_diffs.classify(ctx, old, new, {"auto"})
        self.assertEqual(left, {"auto"})
        self.assertNotIn("vein_spend_claim", hits)
        old = {"auto": "off", "pulse": False, "clicks": 0, "drones": None,
               "activity": "vein_spend"}
        new = {"auto": "plenty", "raw_auto": "plenty", "pulse": True,
               "clicks": 0, "drones": None}
        left, hits, _covered = combo_diffs.classify(ctx, old, new, {"auto", "pulse"})
        self.assertEqual(left, {"auto", "pulse"})
        self.assertNotIn("vein_spend_claim", hits)
        old = {"auto": "veinmorph", "pulse": True, "clicks": 0, "drones": None,
               "activity": "vein_spend"}
        new = {"auto": "plenty", "raw_auto": "plenty", "pulse": True,
               "clicks": 0, "drones": ("chain", "midas", "elixir")}
        left, hits, _covered = combo_diffs.classify(
            ctx, old, new, {"auto", "pulse", "drones"})
        self.assertEqual(left, {"pulse"})
        self.assertIn("vein_spend_claim", hits)

    def test_target_star_does_not_clear_a_pulse_difference(self):
        ctx = {"claim_activity": "star_park", "row": "star", "exact": True}
        old = {"auto": "plenty", "pulse": False, "clicks": 0, "drones": None,
               "activity": "target_farm"}
        new = {"auto": "plenty", "raw_auto": "plenty", "pulse": True,
               "clicks": 0, "drones": ("elixir", "bombbear", "frogger")}
        left, hits, _covered = combo_diffs.classify(
            ctx, old, new, {"auto", "pulse", "drones"})
        self.assertEqual(left, {"pulse"})
        self.assertIn("target_star", hits)


def replay_record(rows=None, **kw):
    from tests.test_strategy_replay import record
    rec = record(floor=30, applied="plenty", plenty=300, transmuter=400,
                 actuated="plenty", **kw)
    rec["beliefs"]["cfg"]["value"].update(cl.legacy_cfg(LIVE_SETTINGS))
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
        self.assertEqual(out["rows_sources"], {"recorded": 1, "carried": 1})
        self.assertEqual(out["unexpected"], [])

    def test_cli_reads_a_fresh_journal_with_recorded_rows(self):
        rows = rows_deep(LIVE_SETTINGS)
        first = replay_record(rows)
        first["combo_rows"] = rows
        second = replay_record(rows)
        with tempfile.TemporaryDirectory(prefix="combo-recorded-") as tmp:
            path = os.path.join(tmp, "decisions.jsonl")
            settings_path = os.path.join(tmp, "settings.json")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(first) + "\n" + json.dumps(second) + "\n")
            with open(settings_path, "w", encoding="utf-8") as fh:
                json.dump(LIVE_SETTINGS, fh)
            with mock.patch("sys.stdout", new=io.StringIO()) as shown:
                code = strategy_replay.main(
                    [path, "--combos", "--settings", settings_path])
            self.assertEqual(code, 0)
            self.assertIn("rows sources: carried=1, recorded=1", shown.getvalue())

    def test_cli_reports_slot_lag_in_one_line_not_as_a_difference(self):
        rows = rows_deep(LIVE_SETTINGS)
        rec = replay_record(rows)
        rec["combo_rows"] = rows
        rec["actuated"] = "exp"
        with tempfile.TemporaryDirectory(prefix="combo-lag-") as tmp:
            path = os.path.join(tmp, "decisions.jsonl")
            settings_path = os.path.join(tmp, "settings.json")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(rec) + "\n")
            with open(settings_path, "w", encoding="utf-8") as fh:
                json.dump(LIVE_SETTINGS, fh)
            with mock.patch("sys.stdout", new=io.StringIO()) as shown:
                code = strategy_replay.main(
                    [path, "--combos", "--settings", settings_path])
            text = shown.getvalue()
            self.assertEqual(code, 0)
            self.assertIn("slot not yet there: 1 records", text)
            self.assertNotIn("[UNEXPECTED]", text)

    def test_without_record_rows_the_record_and_settings_derive_them(self):
        rows = rows_deep(LIVE_SETTINGS)
        rec = replay_record(rows)
        rec["beliefs"]["cfg"]["value"].update(cl.legacy_cfg(LIVE_SETTINGS))
        out = strategy_replay.replay_combos([rec], settings=LIVE_SETTINGS)
        self.assertEqual(out["rows_sources"], {"derived": 1})
        self.assertEqual(out["equal"], 1)

    def test_derived_rows_follow_record_inputs_and_are_cached_on_them(self):
        base = replay_record(None)
        base["strategy"] = copy.deepcopy(base["strategy"])
        base["strategy"]["drones"]["protocol"] = "el_bear_plus"
        same = copy.deepcopy(base)
        changed = copy.deepcopy(base)
        changed["strategy"]["drones"]["protocol"] = "el_bear_void"
        with mock.patch.object(cl, "rows_from_cfg", wraps=cl.rows_from_cfg) as rows_call:
            out = strategy_replay.replay_combos(
                [base, same, changed], settings=LIVE_SETTINGS)
        self.assertEqual(out["rows_sources"], {"derived": 3})
        self.assertEqual(rows_call.call_count, 2)

    def test_derived_rows_use_the_record_cfg_not_the_settings_file(self):
        rec = replay_record(None)
        cfg = rec["beliefs"]["cfg"]["value"]
        cfg["destruct_floor"] = 60
        cfg.pop("deep_floor", None)
        cfg["plenty_first"] = True
        resolved = strategy_replay._rows_cfg_from_record(
            rec, {"BOMB_DESTRUCT_FLOOR": 90})
        self.assertEqual(resolved["destruct_floor"], 60)
        self.assertEqual(resolved["deep_floor"], 60)
        self.assertTrue(resolved["plenty_first"])
        self.assertEqual(
            strategy_replay._rows_settings_from_record(
                rec, {"TRANSMUTE_HOLD_CLICKS": 4})["TRANSMUTE_HOLD_CLICKS"], 4)
        rec["settings"]["TRANSMUTE_HOLD_CLICKS"] = 2
        self.assertEqual(
            strategy_replay._rows_settings_from_record(
                rec, {"TRANSMUTE_HOLD_CLICKS": 4})["TRANSMUTE_HOLD_CLICKS"], 2)

    def test_recorded_activity_and_claim_drive_the_vein_spend_predicate(self):
        rec = replay_record(None)
        cfg = rec["beliefs"]["cfg"]["value"]
        cfg.update({"vein_excess": True, "plenty_first": False})
        rec["beliefs"]["bombs.veinmorph"] = {
            "value": 5000, "source": "test", "ts": NOW, "exact": True, "age_s": 0}
        rec["strategy"]["activities"] = ["delve", "vein_spend"]
        rec["claim"] = {"activity": "climb", "floor": "free"}
        rec["combo_rows"] = copy.deepcopy(rows_deep(LIVE_SETTINGS))
        rec["decision"] = {
            "bomb": "veinmorph",
            "hand": {"bomb": "transmuter", "style": "hold"},
            "bomb_because": "vein spend: the Veinmorpher is in excess",
            "activity": "vein_spend",
        }
        out = strategy_replay.replay_combos([rec], settings=LIVE_SETTINGS)
        self.assertEqual(out["expected"].get("vein_spend_claim", {}).get("count"), 1)
        self.assertEqual(out["unexpected"], [])

    def test_an_older_build_decision_is_counted_apart(self):
        rows = rows_deep(LIVE_SETTINGS)
        rec = replay_record(rows)
        rec["combo_rows"] = rows
        rec["decision"]["bomb"] = "veinmorph"
        rec["decision"]["hand"] = None
        out = strategy_replay.replay_combos([rec], settings=LIVE_SETTINGS)
        self.assertEqual(out["older_build_count"], 1)
        self.assertEqual(out["compared"], 0)
        self.assertEqual(out["differences"], 0)
        self.assertEqual(out["unexpected"], [])
        groups = list(out["older_build"].values())
        self.assertEqual(groups[0]["old_bomb"], "veinmorph")
        self.assertEqual(groups[0]["new_bomb"], "plenty")
        self.assertEqual(groups[0]["count"], 1)
        self.assertEqual(groups[0]["first"], "2026-12-12 00:00:00")

    def test_a_lagging_slot_is_one_line_not_a_difference(self):
        rows = rows_deep(LIVE_SETTINGS)
        rec = replay_record(rows)
        rec["combo_rows"] = rows
        rec["actuated"] = "exp"
        out = strategy_replay.replay_combos([rec], settings=LIVE_SETTINGS)
        self.assertEqual(out["slot_count"], 1)
        self.assertEqual(out["differences"], 0)
        self.assertEqual(out["unexpected"], [])
        self.assertEqual(out["slot_not_yet"][0]["observed"], "exp")
        self.assertEqual(out["slot_not_yet"][0]["decision"], "plenty")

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
        changed = copy.deepcopy(rows)
        changed["other"]["auto"] = "transmuter"
        unexpected["combo_rows"] = changed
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

    def test_cli_prints_one_group_and_lists_records_only_verbose(self):
        rows = rows_deep(LIVE_SETTINGS)
        rec = replay_record(rows)
        changed = copy.deepcopy(rows)
        changed["other"]["auto"] = "transmuter"
        rec["combo_rows"] = changed
        with tempfile.TemporaryDirectory(prefix="combo-cli-") as tmp:
            path = os.path.join(tmp, "bad.jsonl")
            settings_path = os.path.join(tmp, "settings.json")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(rec) + "\n" + json.dumps(rec) + "\n")
            with open(settings_path, "w", encoding="utf-8") as fh:
                json.dump(LIVE_SETTINGS, fh)
            with mock.patch("sys.stdout", new=io.StringIO()) as shown:
                code = strategy_replay.main(
                    [path, "--combos", "--settings", settings_path])
            text = shown.getvalue()
            self.assertEqual(code, 1)
            self.assertIn("2x [UNEXPECTED]", text)
            self.assertNotIn("unexpected {", text)
            with mock.patch("sys.stdout", new=io.StringIO()) as shown:
                code = strategy_replay.main(
                    [path, "--combos", "--settings", settings_path, "--verbose"])
            text = shown.getvalue()
            self.assertEqual(code, 1)
            self.assertEqual(text.count("unexpected {"), 2)


if __name__ == "__main__":
    unittest.main()
