"""The auto-fire check actuates the arbiter's decision.

- `floors.manage_autofire` reads the panel, the slot and the floor, asks
  `arbiter.decide` (the combo row of the activity claim), switches the slot to
  the bomb it names and journals that bomb with the reason.
- One `[DECIDE]` line per changed decision (design section 8).
- No bomb decision (no rows, a row that fails, a raised decision) keeps the
  slot exactly as it is and leaves no decision behind for the pulse worker.
- `ReadyTest`: `tools/arbiter_journal.py --ready` still reads the journals
  written during the shadow phases.
"""
from features import floor_view
import os
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

import config.app_state as state
import config.settings as s
from features import arbiter, beliefs, floors
from features import floor_slot
from features.beliefs import Belief
from tests import test_arbiter as ta
from tests.test_autoplay import DATA
from tests.frame_helpers import isolate_temp

HOLD_HAND = {"bomb": "transmuter", "style": "hold"}
_PRESET = object()


def frame(name):
    img = cv2.imread(str(DATA / (name if "/" in name else f"floors/{name}.png")))
    assert img is not None, name
    return img


class _Check:
    """One real `manage_autofire` check with the game I/O faked."""

    def setUp(self):
        isolate_temp(self, "arbiter-cutover-")

    def check(self, img, *, exact=None, guess=None, applied=None, counts=None, last_exp=None,
              last_early=None, last_destruct=None, panel_age=0.0, target_floor=None, wf=None,
              star=False, logs=None, held=False, delve=False, then=None, reset=True,
              rows=_PRESET, force=None):
        """(taps, result, logs, journal record or None) for one check.
        `rows`: the combo rows the check finds (the deep preset's by default;
        None: the rows could not be read).
        `then`: the frame every capture after the first one returns, so a
        switch can be confirmed (the default repeats `img`: never confirmed).
        `reset`: keep the previous check's state (dedupe, remember) as a real
        sequence of checks would."""
        if reset:
            floors.reset_after_prestige()
        floors.S._world1_done = True          # no floor panel read
        floors.S._applied = applied
        floors.S._last_exp_count = last_exp
        floors.S._last_early.clear()
        floors.S._last_early.update(last_early or {})
        floors.S._last_destruct.clear()
        floors.S._last_destruct.update(last_destruct or {})
        floors.S._panel_read_ts = time.time() - panel_age if panel_age else 0.0
        floors.S._delve_live = delve
        floors.S._arbiter_fallback_logged = 0.0     # the "no bomb decision" line is rate limited
        taps = []
        logs = [] if logs is None else logs
        rec = None
        if rows is _PRESET:
            rows = ta.preset_rows()
        rows_belief = None if rows is None else Belief(rows, "test", None)
        with ExitStack() as st, tempfile.TemporaryDirectory() as tmp:
            p = st.enter_context
            p(mock.patch("features.detect_floor.known_floor", return_value=exact))
            p(mock.patch.object(floors, "current_floor", return_value=exact if exact else guess))
            p(mock.patch.object(floor_slot, "_bomb_count", side_effect=lambda _img, name: (counts or {}).get(name)))
            p(mock.patch.object(floor_slot, "vein_count", return_value=(counts or {}).get("veinmorph")))
            p(mock.patch.object(beliefs, "combo_rows_belief", return_value=rows_belief))
            p(mock.patch.object(arbiter, "_combo_error"))
            p(mock.patch("features.drone_pause.fix_toggles"))
            p(mock.patch("features.drone_pause.set_mode"))
            self.settle = p(mock.patch("features.drone_suits.settle",
                                       return_value={"status": "ok", "want": None, "hold_s": 0.0,
                                                     "fails": 0, "why": ""}))
            p(mock.patch("features.drone_pause._last_mode", None))
            p(mock.patch("features.floor_auto._blocked", return_value=""))
            p(mock.patch("features.metrics.record"))
            p(mock.patch.object(arbiter, "_journal_path", return_value=os.path.join(tmp, "d.jsonl")))
            for name, value in (("current_floor", exact), ("current_floor_stale", not exact),
                                ("floor_applied", floor_view.record("star_park") if star else None), ("target_floor", target_floor),
                                ("target_hold", ""),
                                ("floor_hold_until", time.time() + 120 if held else 0.0),
                                ("automation_paused", False),
                                ("workflows", {k: {"enabled": v} for k, v in (wf or {}).items()})):
                p(mock.patch.object(state, name, value, create=True))
            from features.policy import strategy as policy
            policy._invalidate_store()      # the activities come from state.workflows
            frames = [img] if then is None else [img, then]

            def screen():
                return frames.pop(0) if len(frames) > 1 else frames[0]

            result = floors.manage_autofire(screen, lambda x, y: taps.append((x, y)), lambda _s: None,
                                            logs.append, force=force)
            rec = arbiter.shadow_check(None, result, logs.append)
        return taps, result, logs, rec

    def tearDown(self):
        """Every `_Check` test leaves the module's memory as it found it: a
        check writes `last_trace`, `last_decision` and the remembered counts,
        and a later module (test_autoplay reads the remembered bomb) would
        otherwise see them. Shared so a new class cannot forget it."""
        from features.policy import strategy as policy
        policy._invalidate_store()
        floors.reset_after_prestige()
        floors.S.last_trace.clear()
        floors.S.last_decision = None
        floors.S._last_early.clear()
        floors.S._last_destruct.clear()
        floors.S._last_exp_count = None
        floors.S._last_vein = None
        floors.S._panel_read_ts = 0.0
        floors.S._arbiter_fallback_logged = 0.0
        arbiter._latest = None
        arbiter._last_diffs.clear()


EXP_ROWS = ta.rows_with(auto="exp")
EXP_COUNTS = {"exp": 1200, "plenty": 0, "transmuter": 0}


class CutoverTest(_Check, unittest.TestCase):

    def test_the_row_actuates_the_bomb(self):
        """Floor 40, the row names Exp and Exp is in stock: the tap is Exp."""
        taps, result, logs, rec = self.check(frame("autofire_on_plenty"), exact=40, applied="plenty",
                                             counts=EXP_COUNTS, rows=EXP_ROWS)
        self.assertEqual(floors.S.last_decision[0].bomb, "exp")          # the request
        self.assertEqual(floors.S.last_decision[0].combo["row"], "other")
        self.assertIn(floor_slot.AF_BOMBS["exp"], taps)
        # The frame keeps showing Plenty (auto-fire on): the switch cannot be
        # confirmed, so the trace records the slot, not the request, and the
        # journal reports the difference.
        self.assertEqual(floors.S.last_trace.get("autofire"), "plenty")
        self.assertIn(result, ("switch not confirmed", "Auto button not found"))
        self.assertEqual(rec["differs"], ["autofire actuated=plenty decision=exp"])
        self.assertTrue(any(m.startswith("[DECIDE] ") and "| climb floor 40 | exp" in m for m in logs), logs)

    def test_a_slot_that_shows_the_bomb_is_journaled_without_a_difference(self):
        """The journal records the decision the check actuated. The second
        frame already shows Exp on the slot, so the check ends with Exp."""
        _taps, result, _logs, rec = self.check(frame("autofire_on_plenty"), exact=40, applied="plenty",
                                               counts=EXP_COUNTS, rows=EXP_ROWS,
                                               then=frame("autofire_on_exp_spark"))
        self.assertEqual(result, "exp already on auto-fire")
        self.assertEqual(floors.S._applied, "exp")
        self.assertEqual(rec["mode"], "cutover")
        self.assertEqual(rec["decision"]["bomb"], "exp")
        self.assertEqual(rec["decision"]["activity"], "climb")
        self.assertEqual(rec["decision"]["combo"]["row"], "other")
        self.assertNotIn("row_value", rec["decision"]["combo"])   # the rows are journaled once
        self.assertEqual(rec["combo_rows"], EXP_ROWS)
        self.assertEqual(rec["differs"], [])
        for gone in ("legacy_bomb", "legacy_because"):
            self.assertNotIn(gone, rec)

    def test_a_decision_equal_to_the_slot_taps_nothing(self):
        taps, result, _logs, rec = self.check(frame("autofire_on_plenty"), exact=40, applied="plenty",
                                              counts={"exp": 1200, "plenty": 600, "transmuter": 200})
        self.assertEqual(floors.S.last_decision[0].bomb, "plenty")
        self.assertEqual((taps, result), ([], "unchanged"))
        self.assertEqual(floors.S.last_trace.get("autofire"), "plenty")
        self.assertEqual(rec["differs"], [])

    def test_the_check_reads_the_slot_not_the_memory(self):
        """The memory says Exp, the screen shows Plenty: the decision is made
        on the slot, so a row that names Plenty has nothing to switch."""
        taps, result, logs, _rec = self.check(frame("autofire_on_plenty"), exact=40, applied="exp",
                                              counts={"exp": 1200, "plenty": 600, "transmuter": 200})
        self.assertEqual(floors.S.last_trace["slot"], "plenty")
        self.assertEqual(floors.S._applied, "plenty")
        self.assertEqual((taps, result), ([], "unchanged"))
        self.assertTrue(any("following the screen" in m for m in logs), logs)

    def test_one_decide_line_per_changed_decision(self):
        """The design section 8 line, once: a repeated decision adds nothing."""
        logs = []
        self.check(frame("autofire_on_plenty"), exact=40, applied="plenty",
                   counts=EXP_COUNTS, rows=EXP_ROWS, logs=logs)
        lines = [m for m in logs if m.startswith("[DECIDE] ")]
        self.assertEqual(len(lines), 1, logs)
        self.assertEqual(lines[0], "[DECIDE] deep | climb floor 40 | exp (Everything else: Exp Bomb)")
        self.check(frame("autofire_on_plenty"), exact=40, applied="exp",
                   counts=EXP_COUNTS, rows=EXP_ROWS, logs=logs, reset=False)
        self.assertEqual(floors.S.last_decision[0].bomb, "exp")
        self.assertEqual([m for m in logs if m.startswith("[DECIDE] ")], lines)   # nothing added

    def test_a_raised_decision_keeps_the_slot(self):
        """A raised arbiter keeps the applied bomb and logs one line."""
        logs = []
        with mock.patch.object(arbiter, "decide", side_effect=RuntimeError("boom")):
            taps, result, logs, _rec = self.check(frame("autofire_on_plenty"), exact=40, applied="plenty",
                                                  counts={"exp": 1200, "plenty": 600, "transmuter": 200},
                                                  logs=logs)
        self.assertEqual((taps, result), ([], "no bomb decision (slot kept)"))
        self.assertIsNone(floors.S.last_decision)
        self.assertTrue(any(m.startswith("[DECIDE] no bomb decision") for m in logs), logs)

    def assert_slot_kept(self, taps, result, logs, rec, error):
        self.assertEqual((taps, result), ([], "no bomb decision (slot kept)"))
        self.assertIsNone(floors.S.last_decision)
        self.assertEqual(floors.S.last_decision_ts, 0.0)
        self.assertIsNone(floors.check_decision())
        self.assertEqual(floors.S._applied, "plenty")
        self.assertNotIn("autofire", floors.S.last_trace)      # no decision: no slot to compare
        self.assertNotIn("hand", floors.S.last_trace)
        self.assertIn("no combo row decision", floors.S.last_trace["decision_error"])
        lines = [m for m in logs if m.startswith("[DECIDE] ")]
        self.assertEqual(len(lines), 1, logs)
        self.assertIn("no bomb decision, slot kept", lines[0])
        self.assertIn(error, lines[0])
        self.settle.assert_not_called()                      # the suits stay too
        # The journal pass decides for itself and finds nothing either.
        self.assertEqual(rec["mode"], "shadow")
        self.assertIsNone(rec["decision"]["bomb"])
        self.assertEqual(rec["differs"], [])

    def test_no_rows_keep_the_slot_and_clear_the_decision(self):
        """The rows could not be read: the decision's bomb is None. The slot
        keeps Plenty although Exp is in stock, and the previous decision does
        not outlive the check."""
        floors.S.last_decision, floors.S.last_decision_ts = ("previous", {}), 1234.0
        taps, result, logs, rec = self.check(
            frame("autofire_on_plenty"), exact=40, applied="plenty", rows=None, reset=False,
            counts={"exp": 1200, "plenty": 600, "transmuter": 200})
        self.assert_slot_kept(taps, result, logs, rec, "no combo_rows belief")

    def test_an_invalid_row_keeps_the_slot_and_clears_the_decision(self):
        rows = ta.preset_rows()
        rows["other"] = {"auto": "exp"}                      # not a whole row
        floors.S.last_decision, floors.S.last_decision_ts = ("previous", {}), 1234.0
        taps, result, logs, rec = self.check(
            frame("autofire_on_plenty"), exact=40, applied="plenty", rows=rows, reset=False,
            counts={"exp": 1200, "plenty": 600, "transmuter": 200})
        self.assert_slot_kept(taps, result, logs, rec, "KeyError")

    def test_a_forced_bomb_is_actuated_whatever_the_row_says(self):
        """The prestige's forced bomb goes on; no hand, and the suits stay."""
        taps, _result, _logs, _rec = self.check(
            frame("autofire_on_plenty"), exact=40, applied="plenty", force="exp",
            counts={"exp": 1200, "plenty": 600, "transmuter": 600})
        decision = floors.S.last_decision[0]
        self.assertEqual(decision.bomb, "exp")
        self.assertIsNone(decision.hand)
        self.assertIsNone(decision.suit)
        self.assertIsNone(decision.combo["row"])
        self.assertEqual(floors.S.last_trace["forced"], "exp")
        self.assertIn(floor_slot.AF_BOMBS["exp"], taps)
        self.settle.assert_not_called()

    def test_a_forced_bomb_is_actuated_without_readable_rows(self):
        taps, _result, _logs, rec = self.check(
            frame("autofire_on_plenty"), exact=40, applied="plenty", force="exp", rows=None,
            counts={"exp": 1200, "plenty": 600, "transmuter": 600})
        self.assertEqual(floors.S.last_decision[0].bomb, "exp")
        self.assertNotIn("error", floors.S.last_decision[0].combo)
        self.assertIn(floor_slot.AF_BOMBS["exp"], taps)
        self.assertEqual(rec["mode"], "cutover")
        self.settle.assert_not_called()

    def test_the_rows_suits_are_settled_after_the_bomb(self):
        rows = ta.rows_with(drones=["elixir", "void"])
        self.check(frame("autofire_on_plenty"), exact=40, applied="plenty", rows=rows,
                   counts={"exp": 1200, "plenty": 600, "transmuter": 200},
                   wf={"auto_prestige": False})
        self.settle.assert_called_once()
        self.assertEqual(self.settle.call_args.args[4], ("elixir", "void"))
        self.assertEqual(self.settle.call_args.kwargs, {"blocked": ""})
        self.assertEqual(floors.S.last_trace["suit_table"], ("elixir", "void"))
        self.assertEqual(floors.S.last_trace["suit_status"], "ok")

    def test_a_table_error_keeps_the_chain_run_floor_and_pause_off(self):
        """A raised Chain table does not freeze the Chain or the pause mode:
        the fallback reads the strategy's `chain.run_floor`. `always_running`
        wins first (exact or guessed floor); with a run floor the Chain runs
        at or above it and pauses below it on a read floor; without one, or on
        a guess, the Chain is left alone. The pause mode is "off" throughout.
        run_floor {0, 55} x always_running x floor {40, 70} x exact/guessed."""
        from config.user_overrides import save_strategy_section
        from features.policy import chain as chain_policy
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "config"))
            with mock.patch.object(floors.policy, "BASE_DIR", Path(tmp)), \
                    mock.patch.object(chain_policy, "decide", side_effect=RuntimeError("boom")):
                for run_floor in (0, 55):
                    for always in (False, True):
                        fields = {}
                        if run_floor:
                            fields["chain.run_floor"] = run_floor
                        if always:
                            fields["chain.always_running"] = True
                        save_strategy_section(Path(tmp), {"active": "deep",
                                                          "overrides": {"deep": fields}})
                        for floor in (40, 70):
                            for exact in (True, False):
                                where = f"run_floor={run_floor} always={always} floor={floor} exact={exact}"
                                self.check(frame("autofire_on_plenty"),
                                           exact=floor if exact else None,
                                           guess=None if exact else floor,
                                           applied="plenty",
                                           counts={"exp": 1200, "plenty": 600, "transmuter": 200})
                                self.assertIn("table error", floors.S.last_trace.get("table_error", ""), where)
                                if always:
                                    want = "running"
                                elif run_floor and exact:
                                    want = "running" if floor >= run_floor else "paused"
                                else:
                                    want = None
                                self.assertEqual(floors.S.last_trace.get("chain"), want, where)
                                self.assertEqual(floors.S.last_trace.get("drone_table"), "off", where)

    def test_the_setting_is_gone(self):
        from config import registry, validation
        self.assertFalse(hasattr(s, "ARBITER_AUTOFIRE"))
        self.assertEqual([r for r in registry.SETTINGS if r.key == "ARBITER_AUTOFIRE"], [])
        self.assertNotIn("arbiter", validation.SETTINGS)
        self.assertNotIn("arbiter", registry.schema())

    def test_a_check_without_a_decision_leaves_no_stale_timestamp(self):
        """The timestamp gates the pulse worker's hand, so a stale one would
        keep the worker firing on a dead decision."""
        floors.S.last_decision = ("stale", {})
        floors.S.last_decision_ts = 1234.0
        self.assertEqual(floors.manage_autofire(lambda: None, lambda *a: None, lambda *_a: None,
                                                lambda *a: None), "no screenshot")
        self.assertIsNone(floors.S.last_decision)
        self.assertEqual(floors.S.last_decision_ts, 0.0)

    def hidden_mine_check(self, **kw):
        floors.S.last_decision = ("previous", {})
        floors.S.last_decision_ts = 1234.0
        frame_ = np.zeros((1600, 900, 3), np.uint8)
        return floors.manage_autofire(lambda: frame_, lambda *a: None, lambda *_a: None,
                                      lambda *a: None, **kw)

    def test_a_check_with_the_mine_hidden_keeps_the_decision_and_its_age(self):
        """Owner 2026-12-29: a menu over the mine cleared the decision, so the
        transmute pulse stayed off until the next check (~30 s). It stays,
        with its own timestamp, and is not reported as this check's."""
        self.assertEqual(self.hidden_mine_check(), "skip (mine HUD not visible)")
        self.assertEqual((floors.S.last_decision, floors.S.last_decision_ts), (("previous", {}), 1234.0))
        self.assertIsNone(floors.check_decision())
        # the next check that fails for another reason still clears it
        floors.manage_autofire(lambda: None, lambda *a: None, lambda *_a: None, lambda *a: None)
        self.assertEqual((floors.S.last_decision, floors.S.last_decision_ts), (None, 0.0))

    def test_an_error_while_closing_floor_select_clears_the_decision(self):
        with mock.patch.object(floors, "close_floor_select", side_effect=RuntimeError("tap failed")):
            with self.assertRaises(RuntimeError):
                self.hidden_mine_check()
        self.assertEqual((floors.S.last_decision, floors.S.last_decision_ts), (None, 0.0))

    def test_closing_a_floor_select_left_open_keeps_the_decision(self):
        with mock.patch.object(floors, "close_floor_select", return_value=True):
            self.assertEqual(self.hidden_mine_check(), "closed Floor Select left open")
        self.assertEqual((floors.S.last_decision, floors.S.last_decision_ts), (("previous", {}), 1234.0))

    def test_a_forced_check_with_the_mine_hidden_clears_the_decision(self):
        self.assertEqual(self.hidden_mine_check(force="exp"), "skip (mine HUD not visible)")
        self.assertEqual((floors.S.last_decision, floors.S.last_decision_ts), (None, 0.0))

    def test_the_previous_decision_stays_readable_during_a_check(self):
        """A check does not clear the decision at its start (the pulse worker
        would see none for the ~2 s of every check): the previous one stays
        until this check's own replaces it or the check ends without one."""
        floors.S.last_decision = ("previous", {})
        floors.S.last_decision_ts = 1234.0
        seen = []

        def screen():
            seen.append((floors.S.last_decision, floors.S.last_decision_ts))
            return None
        self.assertEqual(floors.manage_autofire(screen, lambda *a: None, lambda *_a: None,
                                                lambda *a: None), "no screenshot")
        self.assertEqual(seen, [(("previous", {}), 1234.0)])     # readable mid-check
        self.assertIsNone(floors.S.last_decision)                  # cleared at the end: none of its own
        self.assertEqual(floors.S.last_decision_ts, 0.0)

    def test_settled_records_only_this_checks_decision(self):
        """With the previous decision kept during a check, `_settled` records
        the actuated slot only when the decision is this check's own."""
        saved = (floors.S._decision_check, floors.S._decision_published, floors.S._applied)
        self.addCleanup(lambda: (setattr(floors.S, "_decision_check", saved[0]),
                                 setattr(floors.S, "_decision_published", saved[1]),
                                 setattr(floors.S, "_applied", saved[2])))
        floors.S.last_decision, floors.S._applied = ("previous", {}), "plenty"
        floors.S._decision_check, floors.S._decision_published = 5, 4      # the previous check's decision
        floors.S.last_trace.clear()
        self.assertEqual(floors._settled("unchanged"), "unchanged")
        self.assertNotIn("autofire", floors.S.last_trace)
        floors.S._decision_published = 5                                 # this check's own
        floors._settled("unchanged")
        self.assertEqual(floors.S.last_trace["autofire"], "plenty")

    def test_the_switch_line_shows_the_bombs_last_read_count(self):
        with mock.patch.dict(floors.S._last_early, {"transmuter": 3478, "plenty": 3412}), \
                mock.patch.dict(floors.S._last_destruct, {"mega": 90}, clear=True), \
                mock.patch.object(floors.S, "_last_exp_count", 700), \
                mock.patch.object(floors.S, "_last_vein", 55):
            self.assertEqual(floors._switch_why("transmuter", 2), "floor 2, charges 3478")
            self.assertEqual(floors._switch_why("plenty", 2), "floor 2, charges 3412")
            self.assertEqual(floors._switch_why("exp", 2), "floor 2, Exp charges 700")
            self.assertEqual(floors._switch_why("mega", 2), "floor 2, charges {'mega': 90}")
            self.assertEqual(floors._switch_why("veinmorph", 2), "floor 2, Veinmorpher charges 55")

    def test_an_exception_in_the_check_clears_the_decision(self):
        floors.S.last_decision = ("previous", {})
        floors.S.last_decision_ts = 1234.0

        def screen():
            raise RuntimeError("capture failed")
        with self.assertRaises(RuntimeError):
            floors.manage_autofire(screen, lambda *a: None, lambda *_a: None, lambda *a: None)
        self.assertIsNone(floors.S.last_decision)
        self.assertEqual(floors.S.last_decision_ts, 0.0)

    def test_the_bomb_counts_are_read_on_every_check(self):
        """The rows decide on fresh stocks: the counts are read whenever the
        bomb panel is open."""
        floors.S._last_early.clear()
        self.check(frame("autofire_on_plenty"), exact=40, applied="plenty",
                   counts={"exp": 1200, "plenty": 600, "transmuter": 200, "mega": 70, "veinmorph": 9})
        self.assertEqual(floors.S._last_early, {"plenty": 600, "transmuter": 200})
        self.assertEqual(floors.S._last_exp_count, 1200)
        self.assertEqual(floors.S._last_destruct.get("mega"), 70)
        self.assertEqual(floors.S._last_vein, 9)
        snap = floors.S.last_decision[1]
        self.assertEqual((snap["bombs.transmuter"].value, snap["bombs.transmuter"].exact), (200, True))


class PulseHandCutoverTest(_Check, unittest.TestCase):
    """Every check that reads the bomb panel publishes the row's decision,
    with the Transmuter hand the pulse worker follows."""

    def test_a_target_floor_check_publishes_a_decision(self):
        _taps, result, logs, _rec = self.check(
            frame("autofire_on_plenty"), exact=44, applied="plenty", target_floor=44,
            counts={"exp": 600, "plenty": 900, "transmuter": 600})
        self.assertIsNotNone(floors.S.last_decision, result)
        self.assertEqual(floors.S.last_trace.get("autofire"), "plenty")
        self.assertEqual(floors.S.last_decision[0].bomb, "plenty")
        self.assertFalse(any("farm pulse" in line for line in logs), logs)

    def test_a_deep_check_carries_the_transmuter_hand(self):
        self.check(frame("autofire_on_plenty"), exact=40, applied="plenty",
                   counts={"exp": 600, "plenty": 900, "transmuter": 600})
        decision = floors.S.last_decision[0]
        self.assertEqual(decision.bomb, "plenty")
        self.assertEqual(decision.hand, HOLD_HAND)
        self.assertEqual(floors.S.last_trace["hand"], HOLD_HAND)
        self.assertTrue(floors.hold_running())

    def test_no_hand_below_the_pulse_start_stock(self):
        self.check(frame("autofire_on_plenty"), exact=40, applied="plenty",
                   counts={"exp": 600, "plenty": 900, "transmuter": 20})
        decision = floors.S.last_decision[0]
        self.assertEqual(decision.bomb, "plenty")
        self.assertIsNone(decision.hand)
        self.assertNotIn("hand", floors.S.last_trace)
        self.assertFalse(floors.hold_running())


class ReadyTest(unittest.TestCase):
    """tools/arbiter_journal.py --ready: the exit-criteria checklist."""

    @staticmethod
    def rec(i, differs=(), because=(), intents=(), floor=40, max_floor=None, target_floor=None,
            stage="exp_autofire", bomb="exp"):
        return {"ts": 1000.0 + i, "time": f"2026-12-05 01:{i // 60:02d}:{i % 60:02d}", "stage": stage,
                "differs": list(differs),
                "decision": {"because": list(because), "bomb": bomb},
                "intents": [{"owner": o} for o in intents],
                "beliefs": {"floor": {"value": floor}, "max_floor": {"value": max_floor},
                            "target_floor": {"value": target_floor}}}

    def test_checklist(self):
        from tools import arbiter_journal as aj
        recs = [self.rec(i) for i in range(10)]
        recs[1] = self.rec(1, intents=["contract"])
        recs[2] = self.rec(2, intents=["grainbow"])
        # a switch that did not take: the slot ended on another bomb
        recs[4] = self.rec(4, differs=["autofire actuated=plenty decision=exp"])
        recs[5] = self.rec(5, differs=["star move legacy='moved to floor 36' arbiter=blocked (contract)"],
                           stage="star_floor")
        out = aj.readiness(recs, (), min_checks=5, max_differences=0.5)
        items = {label: ok for ok, label, _ in out["items"]}
        self.assertEqual(items, {"checks": True, "prestige": False,
                                 "contract jump": True, "target farming": False,
                                 "auto-fire differences": True})
        self.assertNotIn("Grainbow", aj.EVENTS)      # PR 1 of docs/COMBO_ROWS_PLAN.md
        self.assertEqual(aj.journal_events(recs)["contract jump"], 1)   # rec 2's old intent still reads
        self.assertFalse(out["ready"])
        self.assertEqual(len(out["differences"]), 1)
        self.assertEqual(out["other"], {"star move": 1})
        # the missing events from the bot log inside the journal's window
        with tempfile.TemporaryDirectory() as tmp:
            log = os.path.join(tmp, "bot.log")
            with open(log, "w", encoding="utf-8") as fh:
                fh.write("[2026-12-05 00:59:59] [WF] mark_prestige: new run started\n"       # before the window
                         "[2026-12-05 01:00:05] [WF] target_upgrade: farming floor 29 for ['Meteorite']\n")
            out = aj.readiness(recs, [log], min_checks=5, max_differences=0.5)
            self.assertFalse(out["ready"])
            recs.append(self.rec(11, floor=1))                                    # prestige: back on floor 1
            out = aj.readiness(recs, [log], min_checks=5, max_differences=0.5)
            self.assertTrue(out["ready"], out["items"])
            self.assertFalse(aj.readiness(recs, [log], min_checks=50)["ready"])
            self.assertFalse(aj.readiness(recs, [log], min_checks=5, max_differences=0.01)["ready"])
            path = os.path.join(tmp, "d.jsonl")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("\n".join(__import__("json").dumps(r) for r in recs) + "\n")
            with mock.patch("sys.stdout"):
                self.assertEqual(aj.main([path, "--ready", "--log", log, "--min-checks", "5",
                                          "--max-differences", "0.5"]), 0)
                self.assertEqual(aj.main([path, "--ready", "--log", log]), 1)

    def test_new_records_name_their_claims_as_activity_strings(self):
        """Review (CodeRabbit): after the 2026-12-13 cleanup a record carries
        `claims` as activity names and no `intents`, so the checklist must read
        those names or the contract jump, Grainbow and target farming events
        never count (a journal-only readiness check could then never pass)."""
        from tools import arbiter_journal as aj

        def newrec(i, claims=(), **kw):
            rec = self.rec(i, **kw)
            del rec["intents"]
            rec["claims"] = list(claims)
            rec["claim"] = ({"activity": claims[0], "floor": 40} if claims else None)
            return rec

        recs = [newrec(i) for i in range(10)]
        recs[1] = newrec(1, ["delve"])
        recs[2] = newrec(2, ["rainbow"])
        recs[3] = newrec(3, ["target_farm"], target_floor=29)
        self.assertEqual(aj._owners(recs[1]), {"delve"})
        self.assertEqual(aj._owners(recs[2]), {"rainbow"})     # an old record still reads
        self.assertEqual(aj._owners({"claims": [{"activity": "hold"}]}), {"hold"})   # a dict entry still reads
        seen = aj.journal_events(recs)
        self.assertEqual((seen["contract jump"], seen["target farming"]), (1, 1))
        self.assertNotIn("Grainbow", seen)



if __name__ == "__main__":
    unittest.main()
