"""PR 3 of docs/COMBO_ROWS_PLAN.md: the combo rows actuate.

Rows come from the store once set up, otherwise from the old settings (and
are written on the first check while COMBO_ROWS_ACTUATE is on). The arbiter's
bomb, hand and suits come from the rows; any row failure falls back to the
old rules and logs one line. Tests use no ADB, device, store or bot.
"""
import copy
import dataclasses
import json
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import config.app_state as state
import config.settings as s
from config import registry, strategies
from features import arbiter, beliefs, drone_suits, floors, transmute_hold
from features.beliefs import Belief
from features.policy import activities, combos, combos_legacy as cl
from features.policy import facts, strategy
from features import workflows
from tests import test_arbiter as ta
from tests import test_policy_activities as tpa

NOW = 1_000_000.0


def rows_for_cutover():
    rows = {
        "star": {"auto": "plenty", "pulse": "transmuter", "extra": {"clicks": 2},
                 "drones": ["chain", "midas"], "steps": []},
        "target_ore": {"auto": "exp", "pulse": "off", "extra": {"clicks": 0},
                       "drones": ["midas"], "steps": []},
        "target_veins": {"auto": "veinmorph", "pulse": "off", "extra": {"clicks": 0},
                         "drones": "leave", "steps": []},
        "other": {"auto": "transmuter", "pulse": "off", "extra": {"clicks": 0},
                  "drones": ["elixir", "void"], "steps": []},
    }
    return {name: combos.validate_row(value) for name, value in rows.items()}


def combo_beliefs(rows=None, actuate=True, **kw):
    veinmorph = kw.pop("veinmorph", None)
    target_veins = kw.pop("target_veins", None)
    b = ta.make(**kw)
    if veinmorph is not None:
        b["bombs.veinmorph"] = Belief(veinmorph, "bomb panel", NOW)
    if target_veins is not None:
        b["target_veins"] = target_veins
    b["combo_actuate"] = Belief(bool(actuate), "test", NOW)
    if rows is not None:
        b["combo_rows"] = Belief(rows, "test", NOW)
    return b


class StoreFixture(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="combo-cutover-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "config").mkdir()
        self.path = self.root / "config" / "user_settings.json"
        self.logs = []
        self.warnings = []
        self.mirrors = []
        for p in (mock.patch.object(strategy, "BASE_DIR", self.root),
                  mock.patch.object(strategy, "_fallback_section", None),
                  mock.patch.object(strategy, "_warn", self.warnings.append),
                  mock.patch.object(strategy, "_log_change", lambda record: None),
                  mock.patch("core.file_logger.bot_log",
                             lambda message, *a, **k: self.logs.append(message)),
                  mock.patch.object(workflows, "apply_policy_switch",
                                    lambda slug, enabled, log=True, persist=True:
                                    self.mirrors.append((slug, bool(enabled)))),
                  mock.patch.object(workflows, "_auto_file",
                                    return_value=self.root / "temp" / "workflow_auto.json")):
            p.start()
            self.addCleanup(p.stop)
        beliefs._combo_cache.clear()
        beliefs._combo_errors.clear()
        strategy._invalidate_store()
        self.addCleanup(beliefs._combo_cache.clear)
        self.addCleanup(beliefs._combo_errors.clear)
        self.addCleanup(strategy._invalidate_store)

    def seed(self, strategy_section):
        self.path.write_text(json.dumps({"strategy": strategy_section}), encoding="utf-8")
        strategy._invalidate_store()

    def saved(self):
        return json.loads(self.path.read_text(encoding="utf-8"))["strategy"]


class RowsSourceAndMigrationTest(StoreFixture):
    def test_first_check_with_the_switch_on_stores_every_preset_once(self):
        section = {"active": "deep", "overrides": {
            "deep": {"prestige.at_level": 171, "drones.pause_below_floor": 62}}}
        self.seed(section)
        before = copy.deepcopy(self.saved())
        prestige_before = dataclasses.asdict(strategy.current().prestige)
        with mock.patch.object(s, "COMBO_ROWS_ACTUATE", True), \
                mock.patch.object(cl, "rows_from_legacy", wraps=cl.rows_from_legacy) as rows, \
                mock.patch("core.file_logger.bot_log", self.logs.append):
            snap = beliefs.snapshot(NOW, remember=False, carry_rows=True)
        self.assertTrue(snap["combo_actuate"].value)
        self.assertIsNotNone(snap.get("combo_rows"))
        self.assertEqual(snap["combo_rows"].source, "stored rows")
        self.assertEqual(rows.call_count, len(strategies.PRESET_NAMES))
        stored = self.saved()
        self.assertIn("rows", stored)
        self.assertTrue(strategy.rows_stored())
        # Old overrides and prestige data are byte identical; only rows were added.
        self.assertEqual(stored["overrides"], before["overrides"])
        self.assertEqual(json.dumps(stored["overrides"], sort_keys=True),
                         json.dumps(before["overrides"], sort_keys=True))
        self.assertEqual(dataclasses.asdict(strategy.current().prestige), prestige_before)
        # A second check uses stored rows and edits to old settings do not leak in.
        with mock.patch.object(cl, "rows_from_legacy", wraps=cl.rows_from_legacy) as again:
            with mock.patch.object(s, "TRANSMUTE_HOLD", "long"):
                second = beliefs.combo_rows_belief(actuate=True, migrate=True)
            self.assertIsNotNone(second)
            self.assertEqual(second.value, snap["combo_rows"].value)
            self.assertEqual(again.call_count, 0)
        # off -> on keeps the stored rows, not the edited old settings.
        with mock.patch.object(s, "COMBO_ROWS_ACTUATE", False):
            off = beliefs.combo_rows_belief(actuate=False)
        self.assertEqual(off.value, snap["combo_rows"].value)
        self.assertEqual(off.source, "stored rows")
        with mock.patch.object(s, "COMBO_ROWS_ACTUATE", True):
            on = beliefs.combo_rows_belief(actuate=True)
        self.assertEqual(on.value, snap["combo_rows"].value)

    def test_a_legacy_failure_logs_once_and_retries_later(self):
        self.seed({"active": "deep", "overrides": {}})
        with mock.patch.object(s, "COMBO_ROWS_ACTUATE", True), \
                mock.patch.object(cl, "rows_from_legacy", side_effect=ValueError("boom")), \
                mock.patch("core.file_logger.bot_log") as logged:
            self.assertIsNone(beliefs.combo_rows_belief(actuate=True, migrate=True))
            self.assertIsNone(beliefs.combo_rows_belief(actuate=True, migrate=True))
        self.assertEqual(logged.call_count, 1)
        self.assertIn("[COMBO] rows unavailable: ValueError: boom",
                      logged.call_args.args[0])
        self.assertFalse(strategy.rows_stored())
        # The next call retries and stores.
        good = beliefs.combo_rows_belief(actuate=True, migrate=True)
        self.assertIsNotNone(good)
        self.assertTrue(strategy.rows_stored())

    def test_a_store_failure_logs_once_and_retries(self):
        self.seed({"active": "deep", "overrides": {}})
        with mock.patch.object(s, "COMBO_ROWS_ACTUATE", True), \
                mock.patch.object(strategy, "store_rows",
                                  side_effect=RuntimeError("no write")) as store, \
                mock.patch("core.file_logger.bot_log") as logged:
            self.assertIsNone(beliefs.combo_rows_belief(actuate=True, migrate=True))
            self.assertIsNone(beliefs.combo_rows_belief(actuate=True, migrate=True))
        self.assertEqual(store.call_count, 2)
        self.assertEqual(logged.call_count, 1)
        self.assertIn("rows not stored: RuntimeError: no write",
                      logged.call_args.args[0])
        self.assertFalse(strategy.rows_stored())

    def test_stored_rows_win_and_the_snapshot_reads_preset_once(self):
        rows = rows_for_cutover()
        self.seed({"active": "deep", "overrides": {},
                   "rows": {"deep": {"star": rows["star"]}}})
        with mock.patch.object(s, "COMBO_ROWS_ACTUATE", True):
            got = beliefs.combo_rows_belief(actuate=True)
        self.assertEqual(got.value["star"], rows["star"])
        self.assertEqual(got.source, "stored rows")
        # One snapshot call is used by current() for the record and section.
        record = strategy.current()
        with mock.patch.object(strategy, "current_snapshot",
                               return_value=(record, self.saved())) as snap_call:
            _record = strategy.current()
        self.assertEqual(snap_call.call_count, 1)
        self.assertEqual(_record, record)

    def test_hidden_controls_are_not_shown_and_still_accepted(self):
        keys = {"PLENTY_FIRST", "BOMB_DESTRUCT_ON", "BOMB_DESTRUCT_FLOOR",
                "TRANSMUTE_HOLD"}
        self.assertTrue(keys <= {f["key"] for f in registry.quick(s)})
        with mock.patch.object(s, "COMBO_ROWS_ACTUATE", True):
            shown = {f["key"] for f in registry.quick(s)}
            self.assertFalse(keys & shown)
        self.seed({"active": "deep", "overrides": {}})
        with mock.patch.object(s, "COMBO_ROWS_ACTUATE", True):
            payload = strategy.payload()
            self.assertEqual(payload["combo_actuate"], True)
            self.assertNotIn("drones.protocol",
                             {f["key"] for f in payload["fields"]})
            # No server refusal: the field can still be saved while hidden.
            strategy.set_field("drones.protocol", "stars_bars")
            self.assertEqual(strategy.current().drones.protocol, "stars_bars")
        with mock.patch.object(s, "COMBO_ROWS_ACTUATE", False):
            payload = strategy.payload()
            self.assertIn("drones.protocol",
                          {f["key"] for f in payload["fields"]})

    def test_set_row_before_carry_over_records_the_legacy_previous(self):
        section = {"active": "deep", "overrides": {}}
        self.seed(section)
        settings = {name: getattr(s, name) for name in cl.SETTING_NAMES
                    if getattr(s, name, None) is not None}
        expected = cl.rows_from_legacy(settings, section, "deep")["star"]
        custom = rows_for_cutover()["star"] | {"auto": "exp"}
        strategy.set_row("star", custom, preset="deep")
        self.assertEqual(self.saved()["rows_previous"]["deep"]["star"], expected)

    def test_first_edit_with_the_switch_on_carries_every_preset_in_one_commit(self):
        section = {"active": "deep", "overrides": {}}
        self.seed(section)
        settings = {name: getattr(s, name) for name in cl.SETTING_NAMES
                    if getattr(s, name, None) is not None}
        expected = {name: cl.rows_from_legacy(settings, section, name)
                    for name in strategies.PRESET_NAMES}
        custom = rows_for_cutover()["star"] | {"auto": "exp"}
        with mock.patch.object(s, "COMBO_ROWS_ACTUATE", True):
            strategy.set_row("star", custom, preset="deep")
        stored = self.saved()
        self.assertTrue(strategy.rows_stored(stored))
        self.assertEqual(stored["rows_previous"]["deep"]["star"],
                         expected["deep"]["star"])
        for name in strategies.PRESET_NAMES:
            want = dict(expected[name])
            if name == "deep":
                want["star"] = custom
            self.assertEqual(strategy.effective_rows(name, stored), want, name)

    def test_first_reset_with_the_switch_on_carries_then_resets(self):
        section = {"active": "deep", "overrides": {}}
        settings = {name: getattr(s, name) for name in cl.SETTING_NAMES
                    if getattr(s, name, None) is not None}
        expected = {name: cl.rows_from_legacy(settings, section, name)
                    for name in strategies.PRESET_NAMES}
        for action in ("reset_row", "reset_rows"):
            with self.subTest(action=action):
                self.seed(section)
                with mock.patch.object(s, "COMBO_ROWS_ACTUATE", True):
                    if action == "reset_row":
                        strategy.reset_row("star", preset="deep")
                    else:
                        strategy.reset_rows(preset="deep")
                stored = self.saved()
                self.assertTrue(strategy.rows_stored(stored))
                want_deep = dict(expected["deep"])
                for row_id in combos.ROWS:
                    if action == "reset_row" and row_id != "star":
                        continue
                    want_deep[row_id] = combos.validate_row(
                        strategies.COMBO_ROWS["deep"][row_id])
                self.assertEqual(strategy.effective_rows("deep", stored), want_deep)
                self.assertEqual(stored["rows_previous"]["deep"]["star"],
                                 expected["deep"]["star"])
                for name in strategies.PRESET_NAMES:
                    if name != "deep":
                        self.assertEqual(strategy.effective_rows(name, stored), expected[name], name)

    def test_first_carry_over_that_cannot_be_derived_refuses_the_edit(self):
        section = {"active": "deep", "overrides": {}}
        self.seed(section)
        before = self.path.read_text(encoding="utf-8")
        with mock.patch.object(s, "COMBO_ROWS_ACTUATE", True), \
                mock.patch.object(cl, "rows_from_legacy", side_effect=ValueError("boom")):
            with self.assertRaisesRegex(ValueError, "carry over.*boom"):
                strategy.set_row("star", rows_for_cutover()["star"], preset="deep")
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        self.assertFalse(strategy.rows_stored())

    def test_snapshots_other_than_the_floor_check_never_write_rows(self):
        section = {"active": "deep", "overrides": {}}
        self.seed(section)
        before = self.path.read_text(encoding="utf-8")
        with mock.patch.object(s, "COMBO_ROWS_ACTUATE", True):
            snap = beliefs.snapshot(NOW, remember=False)
        self.assertNotIn("rows", self.saved())
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        self.assertEqual(snap["combo_rows"].source, "legacy settings")
        with mock.patch.object(s, "COMBO_ROWS_ACTUATE", True):
            snap = beliefs.snapshot(NOW, remember=False, carry_rows=True)
        self.assertIn("rows", self.saved())
        self.assertEqual(snap["combo_rows"].source, "stored rows")

    def test_store_rows_and_carry_over_do_nothing_without_a_real_store(self):
        self.assertFalse(self.path.exists())
        rows = rows_for_cutover()
        with self.assertRaises(ValueError):
            strategy.store_rows({"deep": rows})
        self.assertFalse(self.path.exists())
        with mock.patch.object(s, "COMBO_ROWS_ACTUATE", True):
            snap = beliefs.snapshot(NOW, remember=False, carry_rows=True)
        self.assertNotIn("combo_rows", snap)
        self.assertFalse(self.path.exists())


class ArbiterComboCutoverTest(unittest.TestCase):
    def decide(self, rows=None, claim=None, **kw):
        b = combo_beliefs(rows, **kw)
        if claim is not None:
            with mock.patch.object(arbiter.claims_policy, "claims",
                                   return_value=(claim,)):
                return arbiter.decide(b, NOW)
        return arbiter.decide(b, NOW)

    def rows(self):
        return rows_for_cutover()

    def test_each_row_actuates_its_bomb_hand_and_suits(self):
        rows = self.rows()
        counts = dict(plenty=500, exp=500, veinmorph=500, transmuter=500)
        cases = (
            ("star", activities.Claim("star_park", 30), {}, "plenty",
             {"bomb": "transmuter", "style": "hold"}, ("chain", "midas")),
            ("target_ore", activities.Claim("target_farm", 30), {}, "exp",
             None, ("midas",)),
            ("target_veins", activities.Claim("target_farm", 30),
             {"target_veins": Belief("veins", "test", NOW)}, "veinmorph",
             None, None),
            ("other", activities.Claim("climb", "free"), {}, "transmuter",
             None, ("elixir", "void")),
        )
        for name, claim, extra, bomb, hand, suits in cases:
            with self.subTest(row=name):
                b = combo_beliefs(rows, floor=30, applied="plenty",
                                  **counts, **extra)
                with mock.patch.object(arbiter.claims_policy, "claims",
                                       return_value=(claim,)):
                    d = arbiter.decide(b, NOW)
                self.assertEqual(d.combo["actuated"], True)
                self.assertEqual(d.combo["row"], name)
                self.assertEqual(d.bomb, bomb)
                self.assertEqual(d.hand, hand)
                self.assertEqual(d.suit, suits)
                self.assertFalse(d.suit_urgent)

    def test_actuated_reason_is_the_row_only_and_switch_off_keeps_the_table_line(self):
        rows = self.rows()
        rows["other"].update({"auto": "plenty", "pulse": "transmuter"})
        claim = activities.Claim("climb", "free")
        counts = dict(floor=30, applied="plenty", plenty=500, exp=500,
                      veinmorph=500, transmuter=500)
        with_row = self.decide(rows, claim=claim, **counts)
        self.assertTrue(with_row.combo["actuated"])
        text = " | ".join(with_row.because)
        self.assertNotIn("bomb table:", text)
        self.assertNotIn("hand:", text)
        self.assertIn("Chain ", text)
        self.assertIn("drone pause mode", text)
        self.assertIn("suit ", text)
        self.assertEqual(with_row.because[-1],
                         f"combo row {with_row.combo['row']}: {with_row.combo['why']}")
        self.assertEqual(with_row.bomb_because, with_row.combo["why"])

        off = self.decide(rows, claim=claim, actuate=False, **counts)
        self.assertFalse(off.combo["actuated"])
        self.assertIn("bomb table:", " | ".join(off.because))

        b = combo_beliefs(rows, **counts)
        b["forced"] = Belief("exp", "test", NOW)
        with mock.patch.object(arbiter.claims_policy, "claims",
                               return_value=(claim,)):
            forced = arbiter.decide(b, NOW)
        self.assertTrue(forced.combo["actuated"])
        forced_text = " | ".join(forced.because)
        self.assertNotIn("bomb table:", forced_text)
        self.assertIn("Prestige: Exp Bomb (forced)", forced_text)

    def test_the_suit_line_uses_the_row_reason_and_leave_says_left_alone(self):
        rows = self.rows()
        rows["other"].update({"drones": "leave", "auto": "plenty",
                              "pulse": "transmuter"})
        claim = activities.Claim("climb", "free")
        counts = dict(floor=30, applied="plenty", plenty=500, exp=500,
                      veinmorph=500, transmuter=500)
        on = self.decide(rows, claim=claim, **counts)
        off = self.decide(rows, claim=claim, actuate=False, **counts)
        text = " | ".join(on.because)
        self.assertIsNone(on.suit)
        self.assertIn("suits left alone", text)
        self.assertIn(on.suit_because, text)
        self.assertNotIn(f"({off.suit_because})", text)
        # floor, Chain, drone pause and right-toggle lines are kept
        self.assertEqual(on.because[:3], off.because[:3])
        self.assertEqual(on.because[4], off.because[4])
        self.assertIn("Chain ", text)
        self.assertIn("drone pause mode", text)
        self.assertIn("right toggle", text)

        rows = self.rows()
        on = self.decide(rows, claim=claim, **counts)
        off = self.decide(rows, claim=claim, actuate=False, **counts)
        text = " | ".join(on.because)
        self.assertEqual(on.suit, ("elixir", "void"))
        self.assertIn(f"({on.suit_because})", text)
        self.assertNotIn(f"({off.suit_because})", text)

    def test_a_step_only_pulse_still_holds_the_transmuter(self):
        rows = self.rows()
        rows["other"].update({"pulse": "off", "auto": "plenty",
                              "steps": [{"from": 50, "pulse": "transmuter"}]})
        b = combo_beliefs(rows, floor=30, applied="exp",
                          plenty=500, exp=500, transmuter=500)
        b["combo_rows"] = Belief(rows, "test", NOW)
        with mock.patch.object(arbiter.claims_policy, "claims",
                               return_value=(activities.Claim("climb", "free"),)):
            d = arbiter.decide(b, NOW)
        self.assertEqual(d.combo["pulse"], False)
        self.assertEqual(d.bomb, "plenty")
        self.assertEqual(d.hand, {"bomb": "transmuter", "style": "hold"})

    def test_hand_waits_for_transmuter_stock_or_a_running_hold(self):
        rows = self.rows()
        rows["other"].update({"auto": "plenty", "pulse": "transmuter"})
        for transmuter, running, hand in (
                (None, False, None), (0, False, None), (0, True, None),
                (50, False, None), (50, True, {"bomb": "transmuter", "style": "hold"}),
                (100, False, {"bomb": "transmuter", "style": "hold"})):
            with self.subTest(transmuter=transmuter, running=running):
                b = combo_beliefs(rows, floor=30, applied="exp", plenty=500,
                                  exp=500, transmuter=transmuter, veinmorph=500)
                b["hold_running"] = Belief(running, "test", NOW)
                with mock.patch.object(arbiter.claims_policy, "claims",
                                       return_value=(activities.Claim("climb", "free"),)):
                    d = arbiter.decide(b, NOW)
                self.assertEqual(d.hand, hand)

    def test_switch_off_fields_are_unchanged_and_the_combo_is_shadow_only(self):
        rows = self.rows()
        base = combo_beliefs(None, actuate=False, floor=30, applied="plenty",
                             plenty=500, exp=500, veinmorph=500, transmuter=500)
        with_rows = combo_beliefs(rows, actuate=False, floor=30, applied="plenty",
                                  plenty=500, exp=500, veinmorph=500, transmuter=500)
        before = arbiter.decide(base, NOW)
        after = arbiter.decide(with_rows, NOW)
        self.assertFalse(after.combo["actuated"])
        for name in ("bomb", "bomb_because", "hand", "suit", "suit_because",
                     "suit_urgent", "chain", "drone_mode", "right_toggle",
                     "toggles", "mine_holds", "activity", "claim"):
            self.assertEqual(getattr(after, name), getattr(before, name), name)

    def test_paused_keeps_the_applied_bomb_and_leaves_hand_and_suits(self):
        rows = self.rows()
        with mock.patch.object(arbiter.combos, "decide",
                               wraps=arbiter.combos.decide) as called:
            d = self.decide(rows, claim=activities.Claim("climb", "free"),
                            floor=30, applied="mega", plenty=500, exp=500,
                            transmuter=500, veinmorph=500, paused=True)
        # the pause itself is handed on, not only through Facts.paused
        self.assertTrue(called.call_args_list)
        for call in called.call_args_list:
            self.assertTrue(call.args[4])
        self.assertEqual(d.bomb, "mega")
        self.assertIsNone(d.hand)
        self.assertIsNone(d.suit)
        self.assertTrue(d.combo["actuated"])
        self.assertIsNone(d.combo["auto"])

    def test_guessed_floor_keeps_the_applied_bomb_and_suits(self):
        rows = self.rows()
        rows["other"].update({"pulse": "off", "steps": [{"from": 50, "auto": "exp"}]})
        d = self.decide(rows, claim=activities.Claim("climb", "free"),
                        floor=30, exact=False, guess=30, applied="mega",
                        plenty=500, exp=500, transmuter=500, veinmorph=500)
        self.assertEqual(d.bomb, "mega")
        self.assertIsNone(d.suit)
        self.assertTrue(d.combo["actuated"])

    def test_unknown_stock_keeps_the_applied_bomb(self):
        rows = self.rows()
        rows["other"].update({"auto": "transmuter", "pulse": "off"})
        b = combo_beliefs(rows, floor=30, applied="plenty", plenty=500,
                          exp=500, transmuter=None, veinmorph=500)
        with mock.patch.object(arbiter.claims_policy, "claims",
                               return_value=(activities.Claim("climb", "free"),)):
            d = arbiter.decide(b, NOW)
        self.assertEqual(d.bomb, "plenty")
        self.assertTrue(d.combo["actuated"])

    def test_forced_prestige_bomb_bypasses_rows_and_suppresses_pulse_and_suits(self):
        rows = self.rows()
        b = combo_beliefs(rows, floor=30, applied="plenty", plenty=500,
                          exp=500, transmuter=500, veinmorph=500)
        b["forced"] = Belief("exp", "test", NOW)
        with mock.patch.object(arbiter.claims_policy, "claims",
                               return_value=(activities.Claim("climb", "free"),)):
            d = arbiter.decide(b, NOW)
        self.assertEqual(d.bomb, "exp")
        self.assertIsNone(d.hand)
        self.assertIsNone(d.suit)
        self.assertIsNone(d.combo["row"])
        self.assertTrue(d.combo["actuated"])

    def test_a_row_error_falls_back_to_the_old_fields_and_logs_once(self):
        rows = self.rows()
        b = combo_beliefs(rows, floor=30, applied="plenty", plenty=500,
                          exp=500, transmuter=500, veinmorph=500)
        base = combo_beliefs(None, actuate=False, floor=30, applied="plenty",
                             plenty=500, exp=500, transmuter=500, veinmorph=500)
        old = arbiter.decide(base, NOW)
        beliefs._combo_errors.clear()
        with mock.patch.object(combos, "decide", side_effect=RuntimeError("bad row")), \
                mock.patch("core.file_logger.bot_log") as logged:
            first = arbiter.decide(b, NOW)
            second = arbiter.decide(b, NOW)
        self.assertEqual(logged.call_count, 1)
        self.assertIn("[COMBO] decision unavailable: RuntimeError: bad row",
                      logged.call_args.args[0])
        self.assertFalse(first.combo["actuated"])
        self.assertIn("RuntimeError: bad row", first.combo["error"])
        self.assertEqual(second.combo["error"], first.combo["error"])
        for name in ("bomb", "bomb_because", "hand", "suit", "suit_because",
                     "chain", "drone_mode", "right_toggle", "toggles",
                     "mine_holds", "activity"):
            self.assertEqual(getattr(first, name), getattr(old, name), name)

    def test_missing_rows_fall_back_to_the_old_rules(self):
        b = combo_beliefs(None, floor=30, applied="plenty", plenty=500, exp=500)
        base = ta.make(floor=30, applied="plenty", plenty=500, exp=500)
        old = arbiter.decide(base, NOW)
        beliefs._combo_errors.clear()
        with mock.patch("core.file_logger.bot_log") as logged:
            d = arbiter.decide(b, NOW)
            arbiter.decide(b, NOW)
        self.assertEqual(logged.call_count, 1)
        self.assertFalse(d.combo["actuated"])
        self.assertIn("no combo_rows belief", d.combo["error"])
        self.assertEqual(d.bomb, old.bomb)
        self.assertEqual(d.suit, old.suit)

    def test_the_fallback_equals_the_whole_switch_off_answer_for_random_beliefs(self):
        import random
        rng = random.Random(27122026)

        def make_variant(rows, actuate, spec):
            b = combo_beliefs(rows, actuate=actuate, **copy.deepcopy(spec["kwargs"]))
            record = copy.deepcopy(b["strategy"].value)
            record["floor_mode"] = spec["mode"]
            if spec["switching_off"]:
                record["drones"]["switching"] = False
            b["strategy"] = Belief(record, "test", None)
            return b

        def spec_for_case():
            kwargs = {
                "floor": rng.choice([5, 20, 29, 38, 43, 55, 64, 71, 85, None]),
                "exact": rng.choice([True, True, False]),
                "guess": rng.choice([None, 20, 38, 64, 85]),
                "applied": rng.choice([None, "plenty", "exp", "mega",
                                       "infinity", "transmuter", "veinmorph", "off"]),
                "exp": rng.choice([None, 0, 100, 500, 1200]),
                "plenty": rng.choice([None, 0, 100, 500, 1200]),
                "transmuter": rng.choice([None, 0, 50, 500, 1200]),
                "mega": rng.choice([None, 0, 500, 1200]),
                "infinity": rng.choice([None, 0, 500, 1200]),
                "veinmorph": rng.choice([0, 50, 500, 1200]),
                "star": rng.choice([False, True]),
                "parked": rng.choice([None, 29, 64]),
                "target_floor": rng.choice([None, 30, 55]),
                "target_hold": rng.choice(["", "target"]),
                "hold_until": rng.choice([0.0, NOW + 30]),
                "delve_live": rng.choice([False, True]),
                "wf": {"contracts_delve": rng.choice([False, True]),
                       "target_upgrade": rng.choice([False, True]),
                       "auto_prestige": rng.choice([False, True])},
                "cfg": {"climb_floor": rng.choice([0, 48, 60]),
                        "deep_hold_floor": rng.choice([0, 70]),
                        "vein_excess": rng.choice([True, False, None]),
                        "star_floors": rng.choice([(), (30, 64)]),
                        "star_max_floor": rng.choice([None, 75]),
                        "excess": rng.choice([500, 1050]),
                        "excess_range": 100,
                        "delve_hold_s": rng.choice([0, 45])},
                "paused": rng.choice([False, True]),
                "stale_counts": rng.choice([False, True]),
                "slot": rng.choice([None, "plenty", "mega", "exp"]),
                "memory": rng.choice([None, "plenty", "mega"]),
            }
            if rng.choice([False, True]):
                kwargs["target_veins"] = Belief("veins", "test", NOW)
            return {"kwargs": kwargs,
                    "mode": rng.choice(["contracts", "veinmorph", "delve_stars",
                                        "progression", "leveling"]),
                    "switching_off": rng.choice([False, True])}

        def assert_same(label, fallback, off, expected_error):
            self.assertFalse(fallback.combo["actuated"], label)
            self.assertIn(expected_error, fallback.combo["error"], label)
            on_json, off_json = fallback.to_json(), off.to_json()
            self.assertEqual(on_json.keys(), off_json.keys(), label)
            for key in off_json:
                if key == "combo":
                    continue
                self.assertEqual(on_json[key], off_json[key], f"{label}: {key}")

        with mock.patch("core.file_logger.bot_log"):
            for index in range(30):
                spec = spec_for_case()
                label = f"missing rows #{index} {spec}"
                fallback = arbiter.decide(make_variant(None, True, spec), NOW)
                off = arbiter.decide(make_variant(None, False, spec), NOW)
                assert_same(label, fallback, off, "no combo_rows belief")

                spec = spec_for_case()
                label = f"row error #{index} {spec}"
                rows = rows_for_cutover()
                off = arbiter.decide(make_variant(rows, False, spec), NOW)
                with mock.patch.object(arbiter.combos, "decide",
                                       side_effect=RuntimeError("row failed")):
                    fallback = arbiter.decide(make_variant(rows, True, spec), NOW)
                assert_same(label, fallback, off, "RuntimeError: row failed")


class HoldAndSuitCutoverTest(unittest.TestCase):
    def test_floors_hold_readers_use_the_row_helper_and_keep_guessed_floors(self):
        changing = combos.validate_row({
            "auto": "plenty", "pulse": "off", "extra": {"clicks": 0},
            "drones": "leave", "steps": [{"from": 50, "pulse": "transmuter"}]})
        always = combos.validate_row({
            "auto": "plenty", "pulse": "transmuter", "extra": {"clicks": 0},
            "drones": "leave", "steps": []})
        with mock.patch.object(floors, "_combo_hold_row", return_value=changing):
            self.assertTrue(floors.transmute_hold_on())
            self.assertEqual(floors.transmute_hold_mode(30), "off")
            self.assertEqual(floors.transmute_hold_mode(50), "pulse")
            self.assertEqual(floors.transmute_hold_mode(None), "off")   # differs across steps
            self.assertFalse(floors.transmute_hold_here(30))
            self.assertTrue(floors.transmute_hold_here(50))
            self.assertEqual(floors.hold_fact(50), "pulse")
        with mock.patch.object(floors, "_combo_hold_row", return_value=always):
            self.assertEqual(floors.transmute_hold_mode(None), "pulse")  # stable mode
            self.assertTrue(floors.transmute_hold_here(None))

    def test_combo_suits_are_settled_and_interim_shadow_is_kept(self):
        rows = rows_for_cutover()
        b = combo_beliefs(rows, floor=30, applied="plenty", plenty=500,
                          exp=500, transmuter=500, veinmorph=500)
        with mock.patch.object(arbiter.claims_policy, "claims",
                               return_value=(activities.Claim("climb", "free"),)):
            decision = arbiter.decide(b, NOW)
        self.assertEqual(decision.suit, ("elixir", "void"))
        p = {"floor": 30, "exact": True, "cfg": {}, "force": None,
             "applied": "plenty", "decided": True, "hold_mode": "pulse"}
        floors.last_trace.clear()
        saved = (floors.last_decision, floors._applied)
        floors.last_decision = (decision, {})
        floors._applied = "exp"
        self.addCleanup(setattr, floors, "last_decision", saved[0])
        self.addCleanup(setattr, floors, "_applied", saved[1])
        rec = {"status": "switched", "want": ("elixir", "void"), "hold_s": 0.0,
               "fails": 0, "why": ""}
        try:
            with mock.patch.object(state, "automation_paused", False, create=True), \
                    mock.patch.object(floors, "prestige_runs", return_value=False), \
                    mock.patch.object(floors.policy, "current",
                                      return_value=mock.Mock()), \
                    mock.patch("features.policy.drones.suit",
                               return_value=(("old", "pair"), False, "old row")), \
                    mock.patch.object(drone_suits, "settle", return_value=rec) as settle:
                floors._settle_suits(None, lambda *a: None, lambda *a: None,
                                     lambda m: None, p)
        finally:
            pass
        settle.assert_called_once()
        self.assertEqual(settle.call_args.args[4], ("elixir", "void"))
        self.assertEqual(settle.call_args.kwargs["urgent"], False)
        self.assertEqual(floors.last_trace["suit_interim"],
                         drone_suits.interim_pair("exp"))
        self.assertEqual(floors.last_trace["suit_table"], ("old", "pair"))

    def test_forced_decision_with_no_row_goes_nowhere_without_a_malformed_log(self):
        decision = types.SimpleNamespace(combo={
            "row": None, "actuated": True, "row_value": None,
            "why": "Prestige: Exp Bomb (forced)"})
        with mock.patch.object(transmute_hold, "_decision",
                               return_value=decision), \
                mock.patch("core.file_logger.bot_log") as logged:
            row = transmute_hold._row()
            why = transmute_hold.blocked(row=row)
        self.assertIs(row, transmute_hold._ROW_NONE)
        self.assertEqual(why, "no combo row in charge now")
        self.assertEqual(logged.call_count, 0)

    def test_excess_floor_modes_follow_stars_without_vein_stock_while_on(self):
        from features.policy import strategy as ps
        for mode in ("veinmorph", "delve_stars"):
            for combo_on in (True, False):
                with self.subTest(mode=mode, combo_on=combo_on):
                    record = tpa.deep(floor_mode=mode)
                    b = tpa.make(floor=30, strategy=record, star_floors=(20, 24, 30),
                                 veinmorph=0, delve_live=True,
                                 cfg={"vein_excess": False, "star_max_floor": 60})
                    b["combo_actuate"] = tpa.belief(combo_on)
                    p = activities.params_from(record.as_dict(), b, now=NOW)
                    claim = activities.star_follow(b, p)
                    if combo_on:
                        self.assertIs(p.vein_excess, True)
                        self.assertIsNotNone(claim)
                        self.assertEqual(claim.activity, "star_follow")
                    else:
                        self.assertFalse(p.vein_excess)
                        self.assertIsNone(claim)

    def test_active_priority_and_floor_waiter_ignore_the_old_excess_rule_while_on(self):
        record = types.SimpleNamespace(floor_mode="contracts")
        with mock.patch.object(floors.policy, "current", return_value=record), \
                mock.patch.object(s, "COMBO_ROWS_ACTUATE", True), \
                mock.patch.object(floors, "_vein_excess", return_value=True) as excess:
            self.assertEqual(floors.active_priority(), "contracts")
            excess.assert_not_called()
        for mode in ("veinmorph", "delve_stars"):
            with self.subTest(mode=mode):
                record = types.SimpleNamespace(floor_mode=mode)
                with mock.patch.object(floors.policy, "current", return_value=record), \
                        mock.patch.object(s, "COMBO_ROWS_ACTUATE", True), \
                        mock.patch.object(floors, "_vein_excess", return_value=False):
                    self.assertEqual(floors.active_priority(), "stars")
        with mock.patch.object(floors, "_vein_excess", return_value=True), \
                mock.patch.object(floors, "star_buff_active", return_value=False), \
                mock.patch("features.targets._armed", None, create=True), \
                mock.patch.object(state, "target_hold", "", create=True), \
                mock.patch.object(s, "COMBO_ROWS_ACTUATE", True):
            self.assertEqual(floors.floor_waiter(), "")

    def test_the_switch_makes_the_protocol_actuator_the_one_actor(self):
        with mock.patch.object(s, "COMBO_ROWS_ACTUATE", True), \
                mock.patch.object(s, "SUIT_PROTOCOL_ACTUATE", False):
            self.assertTrue(drone_suits.protocol_actuate_enabled())
        with mock.patch.object(s, "COMBO_ROWS_ACTUATE", False), \
                mock.patch.object(s, "SUIT_PROTOCOL_ACTUATE", False):
            self.assertFalse(drone_suits.protocol_actuate_enabled())

    def test_vein_spend_is_not_claimed_while_the_switch_is_on(self):
        from features.policy import strategy as ps
        record = ps.Strategy(activities=frozenset({"vein_spend"}),
                             bombs=ps.Bombs(order=strategies.DEEP_BOMB_ORDER))
        b = tpa.make(floor=62, star_floors=(55, 59), veinmorph=2600, plenty=600,
                     cfg={"vein_excess": True, "star_max_floor": 60})
        b["strategy"] = tpa.belief(record.as_dict())
        b["combo_actuate"] = tpa.belief(False)
        self.assertIn("vein_spend", facts.build(b, record, now=NOW).claims)
        params = activities.params_from(record.as_dict(), b, now=NOW)
        self.assertIn("vein_spend",
                      [c.activity for c in activities.claims(b, params)])
        b["combo_actuate"] = tpa.belief(True)
        self.assertNotIn("vein_spend", facts.build(b, record, now=NOW).claims)
        params = activities.params_from(record.as_dict(), b, now=NOW)
        self.assertNotIn("vein_spend",
                         [c.activity for c in activities.claims(b, params)])

    def test_the_old_bomb_table_retires_the_vein_spend_bomb_row_while_on(self):
        from features.policy import autofire, strategy as ps
        record = ps.Strategy(activities=frozenset({"vein_spend"}),
                             bombs=ps.Bombs(order=strategies.DEEP_BOMB_ORDER))
        b = tpa.make(floor=58, star_floors=(55, 59), veinmorph=2600, plenty=600,
                     cfg={"vein_excess": True, "star_max_floor": 60})
        b["strategy"] = tpa.belief(record.as_dict())
        old = facts.build(b, record, now=NOW)
        self.assertFalse(old.combo_actuate)
        self.assertEqual(old.activity, "vein_spend")
        self.assertEqual(autofire._lower_rows(old)[0], "veinmorph")
        b["combo_actuate"] = tpa.belief(True)
        on = facts.build(b, record, now=NOW)
        self.assertTrue(on.combo_actuate)
        self.assertNotEqual(on.activity, "vein_spend")
        forced = dataclasses.replace(old, combo_actuate=True)
        pick, why = autofire._lower_rows(forced)
        self.assertFalse(why.startswith("vein spend"), (pick, why))


if __name__ == "__main__":
    unittest.main()
