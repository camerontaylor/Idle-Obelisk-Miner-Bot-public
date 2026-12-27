"""The pulse worker takes pulse and clicks from the decision's combo row
(docs/COMBO_ROWS_PLAN.md sections 3, 11.4, R6 and R7)."""
import contextlib
import io
import json
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import config.app_state as state
import config.settings as s
from features import floors
from features import transmute_hold as th
from tests.test_transmute_hold import READY, _IO
from tools import click_trial as ct

SECTION = "transmute_hold"
HAND = {"bomb": "transmuter", "style": "hold"}
SLOT = "plenty"


def _row(pulse="transmuter", clicks=0, steps=None, auto="plenty"):
    return {"auto": auto, "pulse": pulse, "extra": {"clicks": clicks},
            "drones": "leave", "steps": list(steps or [])}


def _decision(row, bomb=SLOT, hand=HAND, combo_actuated=True):
    combo = {"actuated": combo_actuated, "row_value": row}
    return types.SimpleNamespace(bomb=bomb, hand=dict(hand) if hand else None,
                                 combo=combo, floor=70, floor_exact=True)


ROW_STEPS = _row(pulse="off", clicks=0, steps=[
    {"from": 70, "pulse": "transmuter", "extra": {"clicks": 2}},
    {"from": 80, "pulse": "off"},
    {"from": 90, "pulse": "transmuter", "extra": {"clicks": 4}},
])


class _Env:
    """Settings, state and a decision for the worker's row readers."""

    def __init__(self, decision=None, floor=70, view=None, over=None,
                 decisions=None, patch_decision=True, bot_log=None):
        self.decision = decision
        self.decisions = decisions
        self.floor = floor
        self.view = dict(READY, **(view or {}))
        self.over = {"TRANSMUTE_HOLD": "off", "TRANSMUTE_HOLD_MIN_FLOOR": 0,
                     "TRANSMUTE_HOLD_BANDS": "", "TRANSMUTE_HOLD_TAP_EVERY_MS": 1250,
                     "TRANSMUTE_HOLD_CYCLE_MS": 1500, "TRANSMUTE_HOLD_MINE_MS": 800,
                     "TRANSMUTE_HOLD_PULSE_TIMING": "interval",
                     "TRANSMUTE_HOLD_CLICKS": 0, "TRANSMUTE_HOLD_CLICKS_MIN_FLOOR": 73,
                     "TRANSMUTE_HOLD_CLICKS_DELAY_MS": 40,
                     "TRANSMUTE_HOLD_CLICKS_WINDOW_MS": 360,
                     "TRANSMUTE_HOLD_CLICKS_PRESS_MS": 0,
                     "TRANSMUTE_HOLD_CLICKS_GAP_MS": 0,
                     "TRANSMUTE_HOLD_CLICKS_RESERVE_MS": 0,
                     "TRANSMUTE_HOLD_CLICKS_STYLE": "taps",
                     "TRANSMUTE_HOLD_CLICKS_GATE": "off",
                     "GAME_SPEED": 2.08, "TAP_HOLD_MS": 30, "INPUT_MIN_GAP_MS": 30,
                     **(over or {})}
        self.patch_decision = patch_decision
        self.bot_log = bot_log
        self.calls = 0

    def _decision(self, now=None):
        self.calls += 1
        if self.decisions is not None:
            return self.decisions(self.calls)
        return self.decision

    def __enter__(self):
        self.lock = threading.Lock()
        self.patches = [mock.patch.object(s, k, v, create=True) for k, v in self.over.items()]
        self.patches += [
            mock.patch.object(state, "automation_paused", False),
            mock.patch.object(state, "emulator_restarting", False, create=True),
            mock.patch.object(state, "game_running", True, create=True),
            mock.patch.object(state, "workflows_waiting", {}),
            mock.patch.object(state, "ingame_action_lock", self.lock),
            mock.patch.object(th, "_known_floor", side_effect=lambda: self.floor),
            mock.patch.object(th, "read", lambda img, bomb="transmuter": dict(self.view)),
            mock.patch.object(th, "_bad_row_msg", None),
            mock.patch("features.catcher.rainbow_lasting", return_value=0.0),
            mock.patch("core.tapper.input_method", return_value="grpc"),
        ]
        if self.patch_decision:
            self.patches.append(mock.patch.object(th, "_decision", side_effect=self._decision))
        if self.bot_log is not None:
            self.patches.append(mock.patch.object(th, "bot_log", side_effect=self.bot_log))
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in reversed(self.patches):
            p.stop()


def _step(host=None, now=1000.0, sent=None):
    host = host or th._Host()
    io_ = _IO()
    logs = []
    wait = th.step(host, io=io_.io, log=logs.append, now=now)
    return wait, io_.sent, logs, host


class RowModelTest(unittest.TestCase):
    def test_helpers_with_no_row_keep_the_old_settings(self):
        with _Env(None, over={"TRANSMUTE_HOLD": "pulse", "TRANSMUTE_HOLD_MIN_FLOOR": 0,
                              "TRANSMUTE_HOLD_CLICKS": 3,
                              "TRANSMUTE_HOLD_CLICKS_MIN_FLOOR": 50}):
            self.assertIsNone(th._row())
            self.assertEqual(th.mode(), "pulse")
            self.assertEqual(th.floor_mode(70), "pulse")
            self.assertEqual(th._clicks_n(70), 3)
            self.assertTrue(th._clicks_on(70))

    def test_actuated_false_reads_the_old_settings(self):
        decision = _decision(ROW_STEPS, combo_actuated=False)
        with _Env(decision, floor=75, over={"TRANSMUTE_HOLD": "off"}):
            self.assertIsNone(th._row())
            self.assertEqual(th.mode(), "off")
            self.assertEqual(th.floor_mode(75), "off")
            self.assertEqual(th._clicks_n(75), 0)
            self.assertFalse(th._clicks_on(75))
        with _Env(decision, floor=75, over={"TRANSMUTE_HOLD": "pulse",
                                            "TRANSMUTE_HOLD_MIN_FLOOR": 0,
                                            "TRANSMUTE_HOLD_CLICKS": 1,
                                            "TRANSMUTE_HOLD_CLICKS_MIN_FLOOR": 0}):
            self.assertEqual(th.mode(), "pulse")
            self.assertEqual(th.floor_mode(75), "pulse")
            self.assertEqual(th._clicks_n(75), 1)      # the old setting, not the row's 2
            self.assertTrue(th._clicks_on(75))

    def test_a_fresh_row_is_read(self):
        decision = _decision(ROW_STEPS)
        with _Env(decision, floor=75):
            row = th._row()
            self.assertEqual(row, th._row())            # validate_row's normalised copy
            self.assertNotIn(row, (None, th._ROW_MALFORMED))
            self.assertEqual(row["pulse"], "off")       # base
            self.assertEqual(len(row["steps"]), 3)

    def test_an_old_decision_is_ignored(self):
        decision = _decision(ROW_STEPS)
        with _Env(None, floor=75, over={"TRANSMUTE_HOLD": "off"}, patch_decision=False), \
                mock.patch.object(floors, "last_decision", (decision, {})), \
                mock.patch.object(floors, "last_decision_ts",
                                  time.time() - th.HAND_MAX_AGE_S - 5.0):
            self.assertIsNone(th._row())
            self.assertEqual(th.mode(), "off")           # the row's pulse is not used
            self.assertEqual(th.floor_mode(75), "off")
            self.assertEqual(th._clicks_n(75), 0)

    def test_a_malformed_row_reads_as_nothing_goes_out_and_logs_once(self):
        bad = {"auto": "plenty", "pulse": "transmuter"}       # missing parts
        decision = _decision(bad)
        logs = []
        with _Env(decision, floor=75, bot_log=lambda msg, *_a: logs.append(msg),
                  over={"TRANSMUTE_HOLD": "pulse", "TRANSMUTE_HOLD_MIN_FLOOR": 0,
                        "TRANSMUTE_HOLD_CLICKS": 5,
                        "TRANSMUTE_HOLD_CLICKS_MIN_FLOOR": 0}):
            self.assertIs(th._row(), th._ROW_MALFORMED)
            self.assertIs(th._row(), th._ROW_MALFORMED)
            self.assertEqual(len(logs), 1)
            self.assertIn("malformed combo row", logs[0])
            self.assertEqual(th.mode(), "off")
            self.assertEqual(th.floor_mode(75), "off")
            self.assertEqual(th._clicks_n(75), 0)
            self.assertFalse(th._clicks_on(75))
            self.assertEqual(th.blocked(), "the combo row is malformed")
            _wait, sent, step_logs, _host = _step()
            self.assertEqual(sent, [])
            self.assertIn("the combo row is malformed", " ".join(step_logs))
            self.assertEqual(len(logs), 1)               # still only the one line
            self.assertEqual(th.status(), "off")

    def test_an_actuated_decision_with_no_row_says_no_row_in_charge(self):
        logs = []
        decision = _decision(None, hand=None)
        with _Env(decision, floor=70, bot_log=lambda msg, *_a: logs.append(msg)):
            self.assertIs(th._row(), th._ROW_NONE)
            self.assertEqual(th.blocked(), "no combo row in charge now")
            self.assertEqual(th.mode(), "off")
            self.assertEqual(th.floor_mode(70), "off")
            self.assertEqual(th._clicks_n(70), 0)
            _wait, sent, step_logs, _host = _step()
            self.assertEqual(sent, [])
            self.assertIn("no combo row in charge now", " ".join(step_logs))
            self.assertEqual(logs, [])

    def test_floor_steps_switch_pulse_and_clicks_with_one_decision(self):
        decision = _decision(ROW_STEPS)
        with _Env(decision, floor=75):
            row = th._row()
            self.assertEqual(th.mode(row), "pulse")     # used at 70 and 90
            for floor, pulse, clicks in ((65, "off", 0), (75, "pulse", 2),
                                         (85, "off", 0), (95, "pulse", 4)):
                self.assertEqual(th.floor_mode(floor, row), pulse, floor)
                self.assertEqual(th._clicks_n(floor, row), clicks, floor)
                self.assertEqual(th._clicks_on(floor, row), clicks > 0, floor)

    def test_unknown_floor_keeps_a_pulse_that_is_the_same_everywhere(self):
        # Owner 2026-12-27: "Do send pulse clicks if in doubt."
        value = {"auto": "plenty", "pulse": "transmuter", "extra": {"clicks": 0},
                 "drones": "leave", "steps": [{"from": 77, "extra": {"clicks": 4}}]}
        with _Env(_decision(value), floor=None):
            self.assertEqual(th.blocked(), "")
            self.assertEqual(th.floor_mode(None), "pulse")
            self.assertEqual(th._clicks_n(None), 4)
            self.assertTrue(th._clicks_on(None))
            _wait, sent, logs, _host = _step()
            self.assertTrue(sent, logs)
            self.assertNotIn("floor unknown", " ".join(logs))
        with _Env(_decision(value), floor=60):
            self.assertEqual(th._clicks_n(60), 0)        # a known floor decides itself
        old = _decision(value, combo_actuated=False)
        with _Env(old, floor=None, over={"TRANSMUTE_HOLD": "pulse",
                                         "TRANSMUTE_HOLD_MIN_FLOOR": 0,
                                         "TRANSMUTE_HOLD_CLICKS": 4}):
            self.assertEqual(th.blocked(), "floor unknown")   # the old settings: unchanged
            self.assertFalse(th._clicks_on(None))

    def test_unknown_floor_drops_a_pulse_that_depends_on_the_floor(self):
        decision = _decision(ROW_STEPS)
        with _Env(decision, floor=None):
            self.assertEqual(th.mode(), "pulse")
            self.assertEqual(th.floor_mode(None), "off")
            self.assertEqual(th.floor_mode(75), "pulse")
            self.assertEqual(th._clicks_n(None), 0)
            self.assertFalse(th._clicks_on(None))
            self.assertEqual(th.blocked(), "floor unknown")
            _wait, sent, logs, _host = _step()
            self.assertEqual(sent, [])
            self.assertIn("floor unknown", " ".join(logs))
            self.assertEqual(th.status(), "pulse:blocked")

    def test_old_settings_changed_while_a_row_is_active_have_no_effect(self):
        decision = _decision(ROW_STEPS)
        over = {"TRANSMUTE_HOLD": "off", "TRANSMUTE_HOLD_BANDS": "1:inverted",
                "TRANSMUTE_HOLD_MIN_FLOOR": 999, "TRANSMUTE_HOLD_CLICKS": 9,
                "TRANSMUTE_HOLD_CLICKS_MIN_FLOOR": 999}
        with _Env(decision, floor=75, over=over):
            self.assertEqual(th.mode(), "pulse")
            self.assertEqual(th.floor_mode(75), "pulse")
            self.assertEqual(th.floor_mode(85), "off")
            self.assertEqual(th._clicks_n(75), 2)
            self.assertTrue(th._clicks_on(75))
            self.assertIn("+c2", th._clicks_tag(75))
            wait, sent, logs, _host = _step()
            self.assertTrue(any(s[0] == "ptap" and s[1:3] == th.FIRE for s in sent), sent)
            self.assertEqual(th.status(), "pulse:tapping")

    def test_a_step_switches_pulse_with_one_decision(self):
        decision = _decision(ROW_STEPS)
        env = _Env(decision, floor=65)
        with env:
            env.floor = 65
            _wait, sent, logs, _host = _step()
            self.assertEqual(sent, [])
            self.assertIn("the row has no pulse on floor 65", " ".join(logs))
            self.assertEqual(th.status(), "pulse:blocked")
            env.floor = 75
            _wait, sent, logs, _host = _step()
            self.assertTrue(any(s[0] == "ptap" and s[1:3] == th.FIRE for s in sent), sent)
            self.assertEqual(th.status(), "pulse:tapping")
            env.floor = 85
            _wait, sent, logs, _host = _step()
            self.assertEqual(sent, [])
            self.assertIn("the row has no pulse on floor 85", " ".join(logs))

    def test_a_decision_replaced_mid_step_does_not_mix_rows(self):
        first = _decision(ROW_STEPS)
        later = _decision(_row(pulse="off", clicks=0))
        seen = []

        def pick(call):
            seen.append(call)
            return first if call == 1 else later
        with _Env(None, floor=75, decisions=pick):
            host = th._Host()
            host.taps = 1
            host.summary_ts = 0.0
            _wait, sent, logs, host = _step(host=host)
            self.assertEqual(seen[0], 1)                 # the row was read once
            self.assertGreater(seen.__len__(), 1)       # _hand/_slot_bomb still read the decision
            self.assertTrue(any(s[0] == "ptap" and s[1:3] == th.FIRE for s in sent), sent)
            self.assertEqual(th.status(), "pulse:tapping")
            self.assertTrue(any(m.startswith("[TRANSMUTE_HOLD] pulse: 1 Fire tap") for m in logs), logs)
            self.assertFalse(any("the row has no pulse" in m for m in logs), logs)

    def test_the_slot_check_stays_and_refuses_the_transmuter_slot(self):
        decision = _decision(ROW_STEPS)
        with _Env(decision, floor=75, view={"slot": "transmuter"}):
            _wait, sent, logs, _host = _step()
            self.assertEqual(sent, [])
            self.assertIn("auto-fire shows transmuter", " ".join(logs))
        with _Env(decision, floor=75, view={"slot": "exp"}):
            _wait, sent, logs, _host = _step()
            self.assertEqual(sent, [])
            self.assertIn("auto-fire shows exp", " ".join(logs))


class ClickTrialRowTest(unittest.TestCase):
    TIMING = {k: ct.ARMS["B0"][k] for k in ct.ROW_TIMING_KEYS}
    ROW = {"auto": "plenty", "pulse": "transmuter", "extra": {"clicks": 0},
           "drones": "leave",
           "steps": [{"from": 70, "extra": {"clicks": 1}},
                     {"from": 80, "pulse": "off", "extra": {"clicks": 9}}]}

    def _settings(self, keys=None):
        sec = dict(self.TIMING if keys is None else
                   {k: self.TIMING.get(k, ct.ARMS["B0"][k]) for k in keys})
        sec["OTHER"] = 1
        return {SECTION: sec, "web": {}}

    def _combos(self, actuate=True):
        return {"ok": True, "actuate": actuate, "preset": "deep",
                "now": {"row": "target_ore"},
                "rows": [{"id": "star", "value": _row(steps=[])},
                         {"id": "target_ore", "value": self.ROW}]}

    def _fake(self, calls, settings, combos, fail=None, interrupt=None):
        state = {"row_puts": 0}

        def fake(base, path, payload=None, timeout=10.0, method=None):
            calls.append((method, path, payload))
            if path == "/api/config/settings":
                return settings
            if path == "/api/combos":
                return combos
            if path == "/api/state":
                return {"detect_floor": {"current": 76}}
            if path == "/api/arbiter":
                return {"decision": {"bomb": "plenty"}}
            if path == "/api/config/settings/patch":
                return {"ok": True, "apply": "live"}
            if path.startswith("/api/combos/") and method == "PUT":
                state["row_puts"] += 1
                clicks = payload["value"]["extra"]["clicks"]
                if fail is not None and state["row_puts"] == fail:
                    raise RuntimeError("row put failed")
                if interrupt is not None and state["row_puts"] == interrupt:
                    raise KeyboardInterrupt
                return {"ok": True}
            raise AssertionError((method, path))
        return fake

    def _run(self, calls, patch, out):
        with mock.patch.object(ct, "http_json", side_effect=patch):
            with contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()):
                return ct.main(["run", "--arms", "S1", "--minutes", "0", "--out", out,
                                "--base-url", "http://test"])

    def test_actuate_true_puts_the_row_and_restores_it(self):
        calls = []
        with tempfile.TemporaryDirectory() as d:
            code = self._run(calls, self._fake(calls, self._settings(), self._combos()), d)
            self.assertEqual(code, 0)
            patches = [p[SECTION] for m, path, p in calls if path == "/api/config/settings/patch"]
            self.assertEqual(len(patches), 4)
            for p in patches:
                self.assertEqual(set(p), set(ct.ROW_TIMING_KEYS))
            self.assertEqual([p["TRANSMUTE_HOLD_CLICKS_DELAY_MS"] for p in patches],
                             [40, 40, 40, 40])
            puts = [p for m, path, p in calls if m == "PUT" and path == "/api/combos/target_ore"]
            self.assertEqual(len(puts), 4)               # three arms and the restore
            for put, clicks in zip(puts[:3], (0, 2, 5)):
                self.assertEqual(put["preset"], "deep")
                self.assertEqual(put["value"]["extra"]["clicks"], clicks)
                self.assertEqual([st.get("extra", {}).get("clicks")
                                  for st in put["value"]["steps"]], [clicks, clicks])
            self.assertEqual(puts[-1]["value"], self.ROW)   # the original row restored
            restored = json.loads((Path(d) / "restored.json").read_text())
            self.assertEqual(restored["combos"]["row"], "target_ore")
            self.assertEqual(restored["combos"]["preset"], "deep")
            self.assertEqual(restored["combos"]["value"], self.ROW)
            self.assertEqual(restored[SECTION], self.TIMING)

    def test_actuate_false_patches_the_settings_as_before(self):
        calls = []
        saved = {k: self._settings(keys=ct.ARM_KEYS)[SECTION][k] for k in ct.ARM_KEYS}
        with tempfile.TemporaryDirectory() as d:
            code = self._run(calls, self._fake(calls, self._settings(keys=ct.ARM_KEYS),
                                               self._combos(actuate=False)), d)
            self.assertEqual(code, 0)
            patches = [p[SECTION] for m, path, p in calls if path == "/api/config/settings/patch"]
            self.assertEqual(len(patches), 4)
            for p in patches:
                self.assertEqual(set(p), set(ct.ARM_KEYS))
            self.assertEqual([p["TRANSMUTE_HOLD_CLICKS"] for p in patches[:3]], [0, 2, 5])
            self.assertEqual(patches[-1], saved)
            self.assertFalse(any(path.startswith("/api/combos/") for _m, path, _p in calls))
            restored = json.loads((Path(d) / "restored.json").read_text())
            self.assertEqual(restored, {SECTION: saved})

    def test_the_row_is_restored_after_an_error(self):
        calls = []
        with tempfile.TemporaryDirectory() as d:
            code = self._run(calls, self._fake(calls, self._settings(), self._combos(),
                                               fail=2), d)
            self.assertEqual(code, 1)
            puts = [p for m, path, p in calls if m == "PUT" and path == "/api/combos/target_ore"]
            self.assertEqual(puts[-1]["value"], self.ROW)
            self.assertTrue((Path(d) / "restored.json").exists())
            self.assertFalse((Path(d) / "restore.json").exists())

    def test_the_row_is_restored_after_an_interrupt(self):
        calls = []
        with tempfile.TemporaryDirectory() as d:
            code = self._run(calls, self._fake(calls, self._settings(), self._combos(),
                                               interrupt=2), d)
            self.assertEqual(code, 130)
            puts = [p for m, path, p in calls if m == "PUT" and path == "/api/combos/target_ore"]
            self.assertEqual(puts[-1]["value"], self.ROW)
            self.assertTrue((Path(d) / "restored.json").exists())

    def test_row_with_clicks_replaces_base_and_step_clicks(self):
        value = ct.row_with_clicks(self.ROW, 7)
        self.assertEqual(value["extra"]["clicks"], 7)
        self.assertEqual([st["extra"]["clicks"] for st in value["steps"]], [7, 7])
        self.assertEqual(self.ROW["extra"]["clicks"], 0)   # the input is not mutated
        self.assertEqual(self.ROW["steps"][0]["extra"]["clicks"], 1)


if __name__ == "__main__":
    unittest.main()
