"""The combo rows decide the bomb, the Transmuter hand and the suits
(docs/COMBO_ROWS_PLAN.md).

The rows come from the strategy store: a stored row, else the preset's
default. The arbiter's bomb, hand and suits are the answer of the row the
activity claim selects; a row failure decides nothing and logs one line. The
auto-fire check wears the row's suits. Tests use no ADB, device or bot.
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
from features import floor_buffs
from features.beliefs import Belief
from features.policy import activities, combos
from features.policy import strategy
from features import workflows
from tests import legacy_modes
from tests import test_arbiter as ta

NOW = ta.NOW
HOLD_HAND = {"bomb": "transmuter", "style": "hold"}
CLIMB = activities.Claim("climb", "free")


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


def combo_beliefs(rows=None, **kw):
    """Beliefs with these rows; `rows` None leaves the rows belief out."""
    target_veins = kw.pop("target_veins", None)
    b = ta.make(rows=rows, **kw)
    if target_veins is not None:
        b["target_veins"] = target_veins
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
        beliefs._combo_errors.clear()
        strategy._invalidate_store()
        self.addCleanup(beliefs._combo_errors.clear)
        self.addCleanup(strategy._invalidate_store)

    def seed(self, strategy_section):
        self.path.write_text(json.dumps({"strategy": strategy_section}), encoding="utf-8")
        strategy._invalidate_store()

    def saved(self):
        return json.loads(self.path.read_text(encoding="utf-8"))["strategy"]


class RowsSourceTest(StoreFixture):
    def test_a_store_without_rows_reads_the_preset_defaults_and_writes_nothing(self):
        self.seed({"active": "deep", "overrides": {
            "deep": {"prestige.at_level": 171, "drones.pause_below_floor": 62}}})
        before = self.path.read_text(encoding="utf-8")
        prestige_before = dataclasses.asdict(strategy.current().prestige)
        snap = beliefs.snapshot(NOW, remember=False)
        self.assertEqual(snap["combo_rows"].source, "stored rows")
        self.assertEqual(snap["combo_rows"].value, ta.preset_rows("deep"))
        self.assertNotIn("combo_actuate", snap)
        # Reading the rows writes nothing and leaves the prestige data alone.
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)
        self.assertEqual(dataclasses.asdict(strategy.current().prestige), prestige_before)

    def test_a_stored_row_wins_over_the_preset_default(self):
        rows = rows_for_cutover()
        self.seed({"active": "deep", "overrides": {},
                   "rows": {"deep": {"star": rows["star"]}}})
        got = beliefs.combo_rows_belief()
        self.assertEqual(got.source, "stored rows")
        self.assertEqual(got.value["star"], rows["star"])
        preset = ta.preset_rows("deep")
        for name in ("target_ore", "target_veins", "other"):
            self.assertEqual(got.value[name], preset[name], name)

    def test_the_rows_follow_the_active_preset(self):
        self.seed({"active": "leveling", "overrides": {}})
        got = beliefs.combo_rows_belief()
        self.assertEqual(got.value, ta.preset_rows("leveling"))
        self.assertNotEqual(got.value["other"], ta.preset_rows("deep")["other"])

    def test_without_a_real_store_there_are_no_rows(self):
        self.assertFalse(self.path.exists())
        snap = beliefs.snapshot(NOW, remember=False)
        self.assertNotIn("combo_rows", snap)
        self.assertFalse(self.path.exists())

    def test_the_old_controls_are_gone_from_the_home_card_and_the_strategy_card(self):
        keys = {"PLENTY_FIRST", "BOMB_DESTRUCT_ON", "BOMB_DESTRUCT_FLOOR",
                "TRANSMUTE_HOLD", "COMBO_ROWS_ACTUATE"}
        self.assertFalse(keys & {f["key"] for f in registry.quick(s)})
        self.assertFalse(keys & {r.key for r in registry.SETTINGS})
        self.seed({"active": "deep", "overrides": {}})
        payload = strategy.payload()
        self.assertNotIn("combo_actuate", payload)
        self.assertNotIn("drones.protocol", {f["key"] for f in payload["fields"]})

    def test_the_first_edit_records_the_preset_default_as_previous(self):
        self.seed({"active": "deep", "overrides": {}})
        default = combos.validate_row(strategies.COMBO_ROWS["deep"]["star"])
        custom = rows_for_cutover()["star"] | {"auto": "exp"}
        strategy.set_row("star", custom, preset="deep")
        stored = self.saved()
        self.assertEqual(stored["rows"], {"deep": {"star": custom}})
        self.assertEqual(stored["rows_previous"]["deep"]["star"], default)
        # Only that row of that preset changed.
        for name in strategies.PRESET_NAMES:
            want = {row: combos.validate_row(value)
                    for row, value in strategies.COMBO_ROWS[name].items()}
            if name == "deep":
                want["star"] = custom
            self.assertEqual(strategy.effective_rows(name, stored), want, name)

    def test_a_reset_on_a_store_without_rows_changes_nothing(self):
        for action in ("reset_row", "reset_rows"):
            with self.subTest(action=action):
                self.seed({"active": "deep", "overrides": {}})
                before = self.saved()
                if action == "reset_row":
                    strategy.reset_row("star", preset="deep")
                else:
                    strategy.reset_rows(preset="deep")
                self.assertEqual(self.saved(), before)     # no rows, no previous values
                self.assertEqual(strategy.effective_rows("deep"),
                                 {row: combos.validate_row(value)
                                  for row, value in strategies.COMBO_ROWS["deep"].items()})


COUNTS = dict(floor=30, applied="plenty", plenty=500, exp=500, veinmorph=500, transmuter=500)


class ArbiterComboRowsTest(unittest.TestCase):
    def setUp(self):
        beliefs._combo_errors.clear()
        self.addCleanup(beliefs._combo_errors.clear)

    def decide(self, rows=None, claim=None, **kw):
        b = combo_beliefs(rows, **kw)
        if claim is not None:
            with mock.patch.object(arbiter.claims_policy, "claims",
                                   return_value=(claim,)):
                return arbiter.decide(b, NOW)
        return arbiter.decide(b, NOW)

    def rows(self):
        return rows_for_cutover()

    def test_each_row_decides_its_bomb_hand_and_suits(self):
        rows = self.rows()
        cases = (
            ("star", activities.Claim("star_park", 30), {}, "plenty",
             HOLD_HAND, ("chain", "midas")),
            ("target_ore", activities.Claim("target_farm", 30), {}, "exp",
             None, ("midas",)),
            ("target_veins", activities.Claim("target_farm", 30),
             {"target_veins": Belief("veins", "test", NOW)}, "veinmorph",
             None, None),
            ("other", CLIMB, {}, "transmuter", None, ("elixir", "void")),
        )
        for name, claim, extra, bomb, hand, suits in cases:
            with self.subTest(row=name):
                d = self.decide(rows, claim=claim, **COUNTS, **extra)
                self.assertNotIn("actuated", d.combo)
                self.assertEqual(d.combo["row"], name)
                self.assertEqual(d.combo["row_value"], rows[name])
                self.assertEqual(d.activity, claim.activity)
                self.assertEqual(d.bomb, bomb)
                self.assertEqual(d.hand, hand)
                self.assertEqual(d.suit, suits)

    def test_the_reason_is_the_rows(self):
        rows = self.rows()
        rows["other"].update({"auto": "plenty", "pulse": "transmuter"})
        d = self.decide(rows, claim=CLIMB, **COUNTS)
        text = " | ".join(d.because)
        self.assertNotIn("bomb table:", text)
        self.assertNotIn("hand:", text)
        self.assertIn("Chain ", text)
        self.assertIn("drone pause mode", text)
        self.assertIn("right toggle", text)
        self.assertIn(f"combo row {d.combo['row']}: {d.combo['why']}", d.because)
        self.assertEqual(d.bomb_because, d.combo["why"])
        self.assertEqual(d.because[-1], arbiter._suit_reason_line(d))

        b = combo_beliefs(rows, **COUNTS)
        b["forced"] = Belief("exp", "test", NOW)
        with mock.patch.object(arbiter.claims_policy, "claims", return_value=(CLIMB,)):
            forced = arbiter.decide(b, NOW)
        forced_text = " | ".join(forced.because)
        self.assertNotIn("bomb table:", forced_text)
        self.assertIn("Prestige: Exp Bomb (forced)", forced_text)

    def test_the_suit_line_uses_the_row_reason_and_leave_says_left_alone(self):
        rows = self.rows()
        rows["other"].update({"drones": "leave", "auto": "plenty",
                              "pulse": "transmuter"})
        d = self.decide(rows, claim=CLIMB, **COUNTS)
        text = " | ".join(d.because)
        self.assertIsNone(d.suit)
        self.assertEqual(d.suit_because, "Everything else: suits left alone")
        self.assertIn("suits left alone (Everything else: suits left alone)", text)

        d = self.decide(self.rows(), claim=CLIMB, **COUNTS)
        text = " | ".join(d.because)
        self.assertEqual(d.suit, ("elixir", "void"))
        self.assertEqual(d.suit_because, "Everything else: elixir+void (combo row)")
        self.assertIn(f"suit elixir+void ({d.suit_because})", text)

    def test_suit_switching_off_leaves_the_suits_and_keeps_the_bomb(self):
        b = combo_beliefs(self.rows(), **COUNTS)
        record = copy.deepcopy(b["strategy"].value)
        record["drones"]["switching"] = False
        b["strategy"] = Belief(record, "test", None)
        with mock.patch.object(arbiter.claims_policy, "claims", return_value=(CLIMB,)):
            d = arbiter.decide(b, NOW)
        self.assertEqual(d.bomb, "transmuter")
        self.assertIsNone(d.suit)
        self.assertIn("suit switching off", d.suit_because)

    def test_a_step_only_pulse_still_holds_the_transmuter(self):
        rows = self.rows()
        rows["other"].update({"pulse": "off", "auto": "plenty",
                              "steps": [{"from": 50, "pulse": "transmuter"}]})
        d = self.decide(rows, claim=CLIMB, floor=30, applied="exp",
                        plenty=500, exp=500, transmuter=500)
        # The row has no pulse on floor 30, but the hand is carried so the
        # worker can follow the row's steps between checks.
        self.assertEqual(d.combo["pulse"], False)
        self.assertEqual(d.bomb, "plenty")
        self.assertEqual(d.hand, HOLD_HAND)

    def test_hand_waits_for_transmuter_stock_or_a_running_hold(self):
        rows = self.rows()
        rows["other"].update({"auto": "plenty", "pulse": "transmuter"})
        for transmuter, running, hand in (
                (None, False, None), (0, False, None), (0, True, None),
                (50, False, None), (50, True, HOLD_HAND),
                (100, False, HOLD_HAND)):
            with self.subTest(transmuter=transmuter, running=running):
                b = combo_beliefs(rows, floor=30, applied="exp", plenty=500,
                                  exp=500, transmuter=transmuter, veinmorph=500)
                b["hold_running"] = Belief(running, "test", NOW)
                with mock.patch.object(arbiter.claims_policy, "claims",
                                       return_value=(CLIMB,)):
                    d = arbiter.decide(b, NOW)
                self.assertEqual(d.hand, hand)

    def test_paused_keeps_the_applied_bomb_and_leaves_hand_and_suits(self):
        rows = self.rows()
        with mock.patch.object(arbiter.combos, "decide",
                               wraps=arbiter.combos.decide) as called:
            d = self.decide(rows, claim=CLIMB, floor=30, applied="mega", plenty=500,
                            exp=500, transmuter=500, veinmorph=500, paused=True)
        # the pause itself is handed on, not only through Facts.paused
        called.assert_called_once()
        self.assertTrue(called.call_args.args[4])
        self.assertEqual(d.bomb, "mega")
        self.assertIsNone(d.hand)
        self.assertIsNone(d.suit)
        self.assertIsNone(d.combo["auto"])

    def test_guessed_floor_keeps_the_applied_bomb_and_suits(self):
        rows = self.rows()
        rows["other"].update({"pulse": "off", "steps": [{"from": 50, "auto": "exp"}]})
        d = self.decide(rows, claim=CLIMB, floor=30, exact=False, guess=30, applied="mega",
                        plenty=500, exp=500, transmuter=500, veinmorph=500)
        self.assertEqual(d.bomb, "mega")
        self.assertIsNone(d.suit)
        self.assertIn("guessed floor", d.suit_because)

    def test_unknown_stock_keeps_the_applied_bomb(self):
        rows = self.rows()
        rows["other"].update({"auto": "transmuter", "pulse": "off"})
        d = self.decide(rows, claim=CLIMB, floor=30, applied="plenty", plenty=500,
                        exp=500, transmuter=None, veinmorph=500)
        self.assertEqual(d.bomb, "plenty")
        self.assertIsNone(d.combo["auto"])

    def test_forced_prestige_bomb_bypasses_rows_and_suppresses_pulse_and_suits(self):
        rows = self.rows()
        rows["other"].update({"auto": "plenty", "pulse": "transmuter"})
        b = combo_beliefs(rows, **COUNTS)
        b["forced"] = Belief("exp", "test", NOW)
        with mock.patch.object(arbiter.claims_policy, "claims", return_value=(CLIMB,)):
            d = arbiter.decide(b, NOW)
        self.assertEqual(d.bomb, "exp")
        self.assertIsNone(d.hand)
        self.assertIsNone(d.suit)
        self.assertIsNone(d.combo["row"])
        self.assertIsNone(d.combo["row_value"])

    def assert_only_the_row_fields_are_undecided(self, d, normal):
        self.assertIsNone(d.bomb)
        self.assertIsNone(d.hand)
        self.assertIsNone(d.suit)
        self.assertEqual(set(d.combo), {"error"})
        self.assertTrue(d.bomb_because.startswith("no combo row decision: "))
        for name in ("chain", "chain_because", "drone_mode", "right_toggle", "toggles",
                     "mine_holds", "activity", "claim", "claims", "floor", "floor_exact"):
            self.assertEqual(getattr(d, name), getattr(normal, name), name)

    def test_a_row_error_decides_nothing_and_logs_once(self):
        b = combo_beliefs(self.rows(), **COUNTS)
        normal = arbiter.decide(b, NOW)
        self.assertEqual(normal.bomb, "transmuter")
        with mock.patch.object(combos, "decide", side_effect=RuntimeError("bad row")), \
                mock.patch("core.file_logger.bot_log") as logged:
            first = arbiter.decide(b, NOW)
            second = arbiter.decide(b, NOW)
        self.assertEqual(logged.call_count, 1)
        self.assertIn("[COMBO] decision unavailable: RuntimeError: bad row",
                      logged.call_args.args[0])
        self.assertEqual(first.combo, {"error": "RuntimeError: bad row"})
        self.assertEqual(second.combo, first.combo)
        self.assert_only_the_row_fields_are_undecided(first, normal)

    def test_missing_rows_decide_nothing_and_log_once(self):
        normal = arbiter.decide(combo_beliefs(self.rows(), **COUNTS), NOW)
        b = combo_beliefs(None, **COUNTS)
        with mock.patch("core.file_logger.bot_log") as logged:
            d = arbiter.decide(b, NOW)
            arbiter.decide(b, NOW)
        self.assertEqual(logged.call_count, 1)
        self.assertIn("no combo_rows belief", d.combo["error"])
        self.assert_only_the_row_fields_are_undecided(d, normal)


class SuitsAndFloorModesTest(unittest.TestCase):
    def settle_suits(self, decision, p=None, paused=False, prestige=False, rec=None):
        rec = rec or {"status": "switched", "want": decision.suit, "hold_s": 0.0,
                      "fails": 0, "why": ""}
        p = {"force": None, "decided": True, **(p or {})}
        floors.S.last_trace.clear()
        saved = floors.S.last_decision
        floors.S.last_decision = (decision, {})
        self.addCleanup(setattr, floors.S, "last_decision", saved)
        self.addCleanup(floors.S.last_trace.clear)
        with mock.patch.object(state, "automation_paused", paused, create=True), \
                mock.patch.object(floors, "prestige_runs", return_value=prestige), \
                mock.patch.object(drone_suits, "settle", return_value=rec) as settle:
            result = floors._settle_suits(None, lambda *a: None, lambda *a: None,
                                          lambda m: None, p)
        return result, settle

    def decision(self):
        b = combo_beliefs(rows_for_cutover(), **COUNTS)
        with mock.patch.object(arbiter.claims_policy, "claims", return_value=(CLIMB,)):
            decision = arbiter.decide(b, NOW)
        self.assertEqual(decision.suit, ("elixir", "void"))
        return decision

    def test_the_rows_suits_are_settled_once(self):
        result, settle = self.settle_suits(self.decision())
        self.assertEqual(result, "")
        settle.assert_called_once()
        self.assertEqual(settle.call_args.args[4], ("elixir", "void"))
        self.assertEqual(settle.call_args.kwargs, {"blocked": ""})
        self.assertEqual(floors.S.last_trace["suit_table"], ("elixir", "void"))
        self.assertEqual(floors.S.last_trace["suit_status"], "switched")
        self.assertEqual(floors.S.last_trace["suit_because"],
                         "Everything else: elixir+void (combo row)")
        self.assertNotIn("suit_interim", floors.S.last_trace)

    def test_a_prestiging_run_or_a_forced_bomb_blocks_the_drones_menu(self):
        _result, settle = self.settle_suits(self.decision(), prestige=True)
        self.assertEqual(settle.call_args.kwargs, {"blocked": "prestige"})
        _result, settle = self.settle_suits(self.decision(), p={"force": "exp"})
        self.assertEqual(settle.call_args.kwargs, {"blocked": "prestige"})

    def test_nothing_is_settled_without_a_decision_suits_or_while_paused(self):
        _result, settle = self.settle_suits(self.decision(), p={"decided": False})
        settle.assert_not_called()
        self.assertIsNone(floors.S.last_trace["suit_table"])
        _result, settle = self.settle_suits(self.decision(), paused=True)
        settle.assert_not_called()
        leave = dataclasses.replace(self.decision(), suit=None)
        _result, settle = self.settle_suits(leave)
        settle.assert_not_called()

    def test_a_visit_that_left_the_drones_menu_open_stops_the_check(self):
        rec = {"status": "failed", "want": ("elixir", "void"), "hold_s": 0.0, "fails": 1,
               "why": "not back on the mine"}
        result, _settle = self.settle_suits(self.decision(), rec=rec)
        self.assertEqual(result, "suit swap left the mine")

    def test_forced_decision_with_no_row_goes_nowhere_without_a_malformed_log(self):
        decision = types.SimpleNamespace(combo={
            "row": None, "row_value": None,
            "why": "Prestige: Exp Bomb (forced)"})
        with mock.patch.object(transmute_hold, "_decision",
                               return_value=decision), \
                mock.patch("core.file_logger.bot_log") as logged:
            row = transmute_hold._row()
            why = transmute_hold.blocked(row=row)
        self.assertIs(row, transmute_hold._ROW_NONE)
        self.assertEqual(why, "no combo row in charge now")
        self.assertEqual(logged.call_count, 0)

    def star_beliefs(self, mode, acts):
        b = combo_beliefs(rows_for_cutover(), floor=30, applied="plenty", plenty=500,
                          veinmorph=0, delve_live=True, wf={"auto_prestige": False},
                          cfg={"star_max_floor": 60})
        record = copy.deepcopy(b["strategy"].value)
        # The old floor mode as the parameters it stood for (S3b).
        record.update(legacy_modes.flags(mode))
        record["activities"] = sorted(acts)
        b["strategy"] = Belief(record, "test", None)
        b["star_floors"] = Belief((20, 24, 30), "test", NOW)
        return b

    def test_the_star_floor_modes_follow_stars_without_vein_stock(self):
        """`veinmorph` and `delve_stars` are plain star following: an empty
        Veinmorpher does not send them delving."""
        for mode in ("veinmorph", "delve_stars"):
            with self.subTest(mode=mode):
                d = arbiter.decide(self.star_beliefs(mode, {"star_follow", "delve"}), NOW)
                self.assertIsNone(d.claim_error)
                self.assertEqual(d.activity, "star_follow")
                record = legacy_modes.record(mode)
                with mock.patch.object(floors.policy, "current", return_value=record):
                    self.assertEqual((floors.climbs_first(), floors.park_follows()),
                                     (False, True))
        for mode, want in (("contracts", (False, False)), ("pets", (True, False)),
                           ("happybot", (True, False)), ("leveling", (False, False))):
            record = legacy_modes.record(mode)
            with mock.patch.object(floors.policy, "current", return_value=record):
                self.assertEqual((floors.climbs_first(), floors.park_follows()), want)

    def test_nothing_waits_for_the_floor_on_a_veinmorpher_stock(self):
        record = types.SimpleNamespace(activities=frozenset({"star_follow", "target_farm"}),
                                       order=activities.DEFAULT_ORDER, star_after_climb=False)
        with mock.patch.object(floors.policy, "current", return_value=record), \
                mock.patch.object(floor_buffs, "star_buff_active", return_value=False), \
                mock.patch.object(floors.S, "_last_vein", 5000), \
                mock.patch("features.targets._armed", None, create=True), \
                mock.patch.object(state, "target_hold", "", create=True):
            self.assertEqual(floors.floor_waiter(), "")

    def test_a_stored_vein_spend_activity_claims_nothing(self):
        self.assertNotIn("vein_spend", [activity.__name__ for activity in activities.ranked()])
        d = arbiter.decide(self.star_beliefs("contracts", {"vein_spend"}), NOW)
        self.assertIsNone(d.claim_error)
        self.assertNotIn("vein_spend", d.claims)
        self.assertEqual(d.activity, "climb")


if __name__ == "__main__":
    unittest.main()
