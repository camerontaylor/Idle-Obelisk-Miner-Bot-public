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

    def test_journal_state_carries_the_click_settings(self):
        current = types.SimpleNamespace(
            buy=types.SimpleNamespace(before_prestige=False),
            floor_mode="contracts")
        with mock.patch.object(s, "TRANSMUTE_HOLD_CLICKS", 4), \
                mock.patch.object(s, "TRANSMUTE_HOLD_CLICKS_MIN_FLOOR", 75), \
                mock.patch("features.policy.strategy.current",
                           return_value=current):
            state = arbiter._journal_state("exp_autofire", {}, make())
        self.assertEqual(state["settings"]["TRANSMUTE_HOLD_CLICKS"], 4)
        self.assertEqual(state["settings"]["TRANSMUTE_HOLD_CLICKS_MIN_FLOOR"], 75)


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
    def row(self, auto="plenty", drones=("elixir", "bombbear", "frogger")):
        if not isinstance(drones, str):
            drones = list(drones)
        return {"auto": auto, "pulse": "transmuter",
                "extra": {"clicks": 0}, "drones": drones, "steps": []}

    def ctx(self, row_obj=None, **kw):
        out = {"claim_activity": "climb", "row": "other", "floor": 30,
               "exact": True, "applied": "plenty", "applied_exact": True,
               "row_obj": row_obj if row_obj is not None else self.row()}
        out.update(kw)
        return out

    def test_mega_and_infinity_by_name(self):
        ctx = self.ctx(self.row(auto="infinity"),
                       counts={"mega": 900, "infinity": 100})
        old = {"auto": "mega"}
        new = {"auto": "infinity", "raw_auto": "infinity", "backup": False}
        left, hits, _covered = combo_diffs.classify(ctx, old, new, {"auto"})
        self.assertFalse(left)
        self.assertIn("naming", hits)
        # the other bomb must have had more charges
        ctx["counts"] = {"mega": 100, "infinity": 900}
        left, hits, _covered = combo_diffs.classify(ctx, old, new, {"auto"})
        self.assertEqual(left, {"auto"})
        self.assertNotIn("naming", hits)
        # the new bomb must be the row's bomb and in stock
        ctx["counts"] = {"mega": 900, "infinity": 100}
        ctx["row_obj"] = self.row(auto="mega")
        left, hits, _covered = combo_diffs.classify(ctx, old, new, {"auto"})
        self.assertEqual(left, {"auto"})
        ctx["row_obj"] = self.row(auto="infinity")
        ctx["counts"] = {"mega": 900, "infinity": 0}
        left, hits, _covered = combo_diffs.classify(ctx, old, new, {"auto"})
        self.assertEqual(left, {"auto"})

    def test_old_mega_and_infinity_hold_and_ties_are_accepted(self):
        # the applied Mega below the other stock is kept by the old hold rule
        ctx = self.ctx(self.row(auto="infinity"), applied="mega",
                       counts={"mega": 80, "infinity": 900})
        old = {"auto": "mega"}
        new = {"auto": "infinity", "raw_auto": "infinity", "backup": False}
        left, hits, _covered = combo_diffs.classify(ctx, old, new, {"auto"})
        self.assertFalse(left)
        self.assertIn("naming", hits)
        # equal counts: the old rule's order picks Mega
        ctx = self.ctx(self.row(auto="infinity"), applied="plenty",
                       counts={"mega": 100, "infinity": 100})
        left, hits, _covered = combo_diffs.classify(ctx, old, new, {"auto"})
        self.assertFalse(left)
        self.assertIn("naming", hits)
        ctx["row_obj"] = self.row(auto="mega")
        old_inf = {"auto": "infinity"}
        new_mega = {"auto": "mega", "raw_auto": "mega", "backup": False}
        left, hits, _covered = combo_diffs.classify(
            ctx, old_inf, new_mega, {"auto"})
        self.assertEqual(left, {"auto"})
        self.assertNotIn("naming", hits)

    def test_mega_and_infinity_still_reject_other_old_bombs(self):
        old = {"auto": "mega"}
        new = {"auto": "infinity", "raw_auto": "infinity", "backup": False}
        # the applied Mega is below the minimum: the old pick switches away
        ctx = self.ctx(self.row(auto="infinity"), applied="mega",
                       counts={"mega": 10, "infinity": 500})
        left, hits, _covered = combo_diffs.classify(ctx, old, new, {"auto"})
        self.assertEqual(left, {"auto"})
        self.assertNotIn("naming", hits)
        # another applied bomb and the old pick prefers the new bomb
        ctx = self.ctx(self.row(auto="infinity"), applied="plenty",
                       counts={"mega": 100, "infinity": 900})
        left, hits, _covered = combo_diffs.classify(ctx, old, new, {"auto"})
        self.assertEqual(left, {"auto"})
        self.assertNotIn("naming", hits)

    def test_unknown_stock_covers_only_when_the_row_bomb_is_unread(self):
        row_obj = {"auto": "plenty", "pulse": "off", "extra": {"clicks": 0},
                   "drones": "leave", "steps": []}
        old = {"auto": "transmuter", "pulse": False, "clicks": 0,
               "drones": None, "activity": "target_farm"}
        new = {"auto": None, "raw_auto": None, "pulse": False,
               "clicks": 0, "drones": None, "backup": False}
        ctx = {"claim_activity": "target_farm", "row": "target_ore",
               "floor": None, "exact": False, "applied": None,
               "row_obj": row_obj, "backup": False,
               "counts": {"plenty": None, "transmuter": None}}
        left, hits, _covered = combo_diffs.classify(ctx, old, new, {"auto"})
        self.assertFalse(left)
        self.assertIn("unknown_stock", hits)
        # a known count is a near miss and stays unexplained
        ctx["counts"] = {"plenty": 500, "transmuter": None}
        left, hits, _covered = combo_diffs.classify(ctx, old, new, {"auto"})
        self.assertEqual(left, {"auto"})
        self.assertNotIn("unknown_stock", hits)
        # an answer that is not keep-what-is-applied is not rule 3
        ctx["counts"] = {"plenty": None, "transmuter": None}
        wrong = dict(new, auto="exp", raw_auto="exp")
        left, hits, _covered = combo_diffs.classify(ctx, old, wrong, {"auto"})
        self.assertEqual(left, {"auto"})
        self.assertNotIn("unknown_stock", hits)
        # only the auto difference is covered; a wrong pulse is left alone
        wrong_pulse = dict(new, pulse=True)
        left, hits, _covered = combo_diffs.classify(
            ctx, old, wrong_pulse, {"auto", "pulse"})
        self.assertEqual(left, {"pulse"})
        self.assertIn("unknown_stock", hits)

    def test_a_star_move_keeps_the_old_starburst_suits(self):
        old = {"claim_activity": "star_follow", "row": "other",
               "drones": ("elixir", "bombbear", "starburst")}
        new = {"claim_activity": "star_follow", "row": "other",
               "drones": ("elixir", "bombbear", "frogger")}
        ctx = self.ctx(claim_activity="star_follow", row="other")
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

    def test_a_guessed_static_row_does_not_cover_wrong_answers(self):
        row_obj = {"auto": "plenty", "pulse": "off",
                   "extra": {"clicks": 0}, "drones": "leave", "steps": []}
        old = {"auto": "plenty", "pulse": False, "clicks": 0,
               "drones": None, "applied": "plenty"}
        new = {"auto": "founders", "raw_auto": "founders", "pulse": True,
               "clicks": 0, "drones": None, "backup": False}
        ctx = {"claim_activity": "climb", "row": "other", "floor": 43,
               "exact": False, "row_obj": row_obj, "applied": "plenty",
               "backup": False, "counts": {"plenty": 500, "mega": 500}}
        left, hits, covered = combo_diffs.classify(
            ctx, old, new, {"auto", "pulse"})
        self.assertEqual(left, {"auto", "pulse"})
        self.assertNotIn("guessed", hits)
        self.assertNotIn("auto", covered)
        self.assertNotIn("pulse", covered)

    def test_a_guessed_floor_keeps_suits_even_when_every_step_agrees(self):
        row_obj = self.row()
        row_obj["steps"] = [{"from": 30, "drones": list(row_obj["drones"])}]
        old = {"auto": "plenty", "pulse": True, "clicks": 0,
               "drones": ("elixir", "bombbear", "frogger"), "activity": "climb"}
        new = {"auto": "plenty", "raw_auto": "plenty", "pulse": True,
               "clicks": 0, "drones": None}
        ctx = self.ctx(row_obj=row_obj, exact=False)
        left, hits, covered = combo_diffs.classify(ctx, old, new, {"drones"})
        self.assertFalse(left)
        self.assertIn("guessed", hits)
        self.assertIn("drones", covered)

    def test_an_inexact_slot_explains_the_old_empty_suits(self):
        old = {"auto": "plenty", "pulse": True, "clicks": 0, "drones": None,
               "activity": "climb"}
        new = {"auto": "plenty", "raw_auto": "plenty", "pulse": True,
               "clicks": 0, "drones": ("elixir", "bombbear", "frogger")}
        ctx = self.ctx(applied_exact=False)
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
        ctx = self.ctx(applied_exact=False)
        left, hits, _covered = combo_diffs.classify(ctx, old, new, {"auto", "drones"})
        self.assertEqual(left, {"auto"})
        self.assertIn("unknown_slot", hits)

    def test_vein_spend_claim_only_explains_the_old_veinmorph_pick(self):
        ctx = self.ctx()
        old = {"auto": "mega", "pulse": True, "clicks": 0, "drones": None,
               "activity": "vein_spend"}
        new = {"auto": "plenty", "raw_auto": "plenty", "pulse": True,
               "clicks": 0, "drones": ("elixir", "bombbear", "frogger")}
        left, hits, _covered = combo_diffs.classify(ctx, old, new, {"auto"})
        self.assertEqual(left, {"auto"})
        self.assertNotIn("vein_spend_claim", hits)
        old = {"auto": "off", "pulse": False, "clicks": 0, "drones": None,
               "activity": "vein_spend"}
        new = {"auto": "plenty", "raw_auto": "plenty", "pulse": True,
               "clicks": 0, "drones": ("elixir", "bombbear", "frogger")}
        left, hits, _covered = combo_diffs.classify(ctx, old, new, {"auto", "pulse"})
        self.assertEqual(left, {"auto", "pulse"})
        self.assertNotIn("vein_spend_claim", hits)
        old = {"auto": "veinmorph", "pulse": True, "clicks": 0, "drones": None,
               "activity": "vein_spend"}
        new = {"auto": "plenty", "raw_auto": "plenty", "pulse": True,
               "clicks": 0, "drones": ("chain", "midas", "elixir")}
        ctx["row_obj"] = self.row(drones=("chain", "midas", "elixir"))
        left, hits, _covered = combo_diffs.classify(
            ctx, old, new, {"auto", "pulse", "drones"})
        self.assertEqual(left, {"pulse"})
        self.assertIn("vein_spend_claim", hits)
        # a wrong new bomb or wrong/missing suits is not excused
        wrong_auto = dict(new, auto="mega", raw_auto="mega")
        left, hits, _covered = combo_diffs.classify(
            ctx, old, wrong_auto, {"auto", "pulse", "drones"})
        self.assertEqual(left, {"auto", "pulse", "drones"})
        no_suits = dict(new, drones=None)
        left, hits, _covered = combo_diffs.classify(
            ctx, old, no_suits, {"auto", "pulse", "drones"})
        self.assertEqual(left, {"auto", "pulse", "drones"})
        # suits None is allowed when the row says leave
        ctx["row_obj"] = self.row(drones="leave")
        left, hits, _covered = combo_diffs.classify(
            ctx, old, no_suits, {"auto", "drones"})
        self.assertFalse(left)
        self.assertIn("vein_spend_claim", hits)

    def test_target_star_does_not_clear_a_pulse_difference(self):
        ctx = self.ctx(claim_activity="star_park", row="star")
        old = {"auto": "plenty", "pulse": False, "clicks": 0, "drones": None,
               "activity": "target_farm"}
        new = {"auto": "plenty", "raw_auto": "plenty", "pulse": True,
               "clicks": 0, "drones": ("elixir", "bombbear", "frogger")}
        left, hits, _covered = combo_diffs.classify(
            ctx, old, new, {"auto", "pulse", "drones"})
        self.assertEqual(left, {"pulse"})
        self.assertIn("target_star", hits)
        # wrong row suits or wrong new bomb leave them unexplained
        wrong_suits = dict(new, drones=("elixir", "bombbear", "void"))
        left, hits, _covered = combo_diffs.classify(
            ctx, old, wrong_suits, {"auto", "pulse", "drones"})
        self.assertEqual(left, {"auto", "pulse", "drones"})
        wrong_auto = dict(new, auto="exp", raw_auto="exp")
        left, hits, _covered = combo_diffs.classify(
            ctx, old, wrong_auto, {"auto", "pulse", "drones"})
        self.assertEqual(left, {"auto", "pulse", "drones"})

    def test_prestige_star_requires_the_row_bomb_and_suits(self):
        ctx = self.ctx(claim_activity="star_park", row="star", preset="prestige",
                       floor=20)
        old = {"auto": "veinmorph", "pulse": True, "clicks": 0, "drones": None,
               "activity": "star_park"}
        new = {"auto": "plenty", "raw_auto": "plenty", "pulse": True,
               "clicks": 0, "drones": ("elixir", "bombbear", "frogger")}
        left, hits, _covered = combo_diffs.classify(
            ctx, old, new, {"auto", "drones"})
        self.assertFalse(left)
        self.assertIn("prestige_star_19_21", hits)
        bad = dict(new, drones=("chain", "midas", "elixir"))
        left, hits, _covered = combo_diffs.classify(
            ctx, old, bad, {"auto", "drones"})
        self.assertEqual(left, {"auto", "drones"})


def replay_record(rows=None, floor=30, **kw):
    from tests.test_strategy_replay import record
    rec = record(floor=floor, applied="plenty", plenty=300, transmuter=400,
                 actuated="plenty", **kw)
    rec["beliefs"]["cfg"]["value"].update(cl.legacy_cfg(LIVE_SETTINGS))
    rec["decision"] = {"bomb": "plenty",
                       "hand": {"bomb": "transmuter", "style": "hold"},
                       "suit_because": "test"}
    if rows is not None:
        rec["suit_table"] = list(rows["other"]["drones"])
    return rec


def unknown_stock_record(rows, known=None, exact=False):
    """The 17:30:33 shape: target farming with the stock panel unread, or a
    near miss whose row bomb has a known count."""
    def item(value, is_exact=True):
        return {"value": value, "source": "test", "ts": NOW,
                "exact": is_exact, "age_s": 0}

    rec = replay_record(rows, floor=84)
    rec["combo_rows"] = rows
    rec["decision"] = {"bomb": "transmuter", "hand": None,
                       "bomb_because": "test"}
    rec["strategy"]["activities"] = ["delve", "target_farm", "vein_spend", "hold"]
    rec["beliefs"]["floor"] = item(84, exact)
    rec["beliefs"]["floor_guess"] = item(84 if exact else None, exact)
    rec["beliefs"]["applied"] = item("plenty" if known else None, exact)
    for name in ("exp", "plenty", "transmuter", "mega", "infinity", "veinmorph"):
        value = known if name == "plenty" and known else None
        rec["beliefs"][f"bombs.{name}"] = item(value, value is not None)
    rec["beliefs"]["target_floor"] = item(84)
    rec["beliefs"]["target_veins"] = item(None)
    rec["beliefs"]["target_ore"] = item(False)
    rec["claim"] = {"activity": "target_farm", "floor": 84, "why": "test"}
    if known:
        rec["beliefs"]["cfg"]["value"].update(
            {"transmute_hold": "off", "transmute_hold_bands": "",
             "transmute_hold_force": "off"})
        rec["beliefs"]["bombs.transmuter"] = item(known)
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
        self.assertEqual(len(out["older_build"]), 1)
        json.dumps(out)  # older_build is a JSON-safe list, not tuple-keyed
        groups = out["older_build"]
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

    def test_clicks_compare_from_record_settings_without_a_settings_file(self):
        rows = rows_deep(LIVE_SETTINGS)
        rec = replay_record(rows, floor=80)
        rec["combo_rows"] = rows
        rec["settings"] = {"TRANSMUTE_HOLD": "pulse", "TRANSMUTE_HOLD_CLICKS": 4}
        out = strategy_replay.replay_combos([rec])
        self.assertEqual(out["clicks_compared"], 1)
        self.assertEqual(out["clicks_skipped"], 0)
        self.assertIn("clicks: 4 -> 0", out["groups"])
        self.assertEqual(out["groups"]["clicks: 4 -> 0"]["example"]["diffs"]["clicks"],
                         {"rules": 4, "rows": 0})

    def test_replay_unknown_stock_is_expected_and_a_known_count_is_not(self):
        rows = rows_deep(LIVE_SETTINGS)
        rec = unknown_stock_record(rows)
        out = strategy_replay.replay_combos([rec], settings=LIVE_SETTINGS)
        self.assertEqual(out["records"], 1)
        self.assertEqual(out["compared"], 1)
        self.assertEqual(out["differences"], 1)
        self.assertEqual(out["expected"].get("unknown_stock", {}).get("count"), 1)
        self.assertEqual(out["unexpected"], [])
        known = unknown_stock_record(rows, known=500, exact=True)
        out = strategy_replay.replay_combos([known], settings=LIVE_SETTINGS)
        self.assertIsNone(out["expected"].get("unknown_stock"))
        self.assertEqual(out["unexpected_count"], 1)
        result = strategy_replay.replay_combo_one(
            known, rows=rows, claim_memory={}, settings=LIVE_SETTINGS,
            rows_source="recorded")
        self.assertIn("auto", result["left"])
        self.assertNotIn("unknown_stock", result["hits"])

    def test_old_records_without_click_settings_are_not_reported_equal_silently(self):
        rows = rows_deep(LIVE_SETTINGS)
        rec = replay_record(rows, floor=80)
        rec["combo_rows"] = rows
        rec["settings"] = {"TRANSMUTE_HOLD": "pulse"}
        out = strategy_replay.replay_combos([rec])
        self.assertEqual(out["clicks_compared"], 0)
        self.assertEqual(out["clicks_skipped"], 1)
        self.assertEqual(out["unexpected"], [])
        with tempfile.TemporaryDirectory(prefix="combo-clicks-") as tmp:
            path = os.path.join(tmp, "decisions.jsonl")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(rec) + "\n")
            with mock.patch("sys.stdout", new=io.StringIO()) as shown:
                code = strategy_replay.main([path, "--combos"])
        self.assertEqual(code, 0)
        self.assertIn("clicks: not compared for 1 records", shown.getvalue())
        self.assertIn("--settings", shown.getvalue())

    def test_invalid_journaled_clicks_are_an_error_not_a_crash(self):
        rows = rows_deep(LIVE_SETTINGS)
        rec = replay_record(rows, floor=80)
        rec["combo_rows"] = rows
        rec["settings"] = {"TRANSMUTE_HOLD": "pulse",
                           "TRANSMUTE_HOLD_CLICKS": 99}
        out = strategy_replay.replay_combos([rec])
        self.assertEqual(out["errors"], 1)
        self.assertEqual(out["compared"], 0)
        self.assertIn("TRANSMUTE_HOLD_CLICKS", out["unexpected"][0]["error"])

    def test_cli_combos_json_with_an_older_build_record(self):
        rows = rows_deep(LIVE_SETTINGS)
        rec = replay_record(rows)
        rec["combo_rows"] = rows
        rec["decision"]["bomb"] = "veinmorph"
        rec["decision"]["hand"] = None
        with tempfile.TemporaryDirectory(prefix="combo-json-") as tmp:
            path = os.path.join(tmp, "decisions.jsonl")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(rec) + "\n")
            with mock.patch("sys.stdout", new=io.StringIO()) as shown:
                code = strategy_replay.main([path, "--combos", "--json"])
        self.assertEqual(code, 0)
        parsed = json.loads(shown.getvalue())
        self.assertEqual(parsed["older_build_count"], 1)
        self.assertEqual(parsed["older_build"][0]["old_bomb"], "veinmorph")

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
