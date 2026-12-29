"""Phase 3c: the bomb table actuates, the legacy chain runs in reverse shadow.

- `features/policy/autofire.judge` is the decision: `manage_autofire` reads
  the panel, the slot and the floor, asks `arbiter.decide`, switches to the
  bomb it names and journals that bomb with the reason.
- One `[DECIDE]` line per changed decision (design section 8).
- The legacy chain is NOT deleted: `features/policy/legacy_autofire.py` holds
  it as a pure reverse shadow, `manage_autofire` journals `legacy_bomb` next
  to the actuated bomb every check, and deleting it waits for one prestige
  run's journal (coordinator 2026-12-12). `ARBITER_AUTOFIRE` is gone as a
  switch (the table actuates).
- 3b group C1 is decided (owner 2026-12-12): the contract floor switches to
  the most valuable resource bomb in excess, the table's own rule
  (`autofire._contract_row`).
- `ReadyTest` stays: `tools/arbiter_journal.py --ready` still has to read the
  journals written during the shadow phases.
"""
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
from features import arbiter, floors
from features.policy import autofire
from tests.test_autoplay import DATA
from tests.frame_helpers import isolate_temp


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
              resource_min=None, star=False, logs=None, held=False, delve=False, then=None,
              reset=True):
        """(taps, result, logs, journal record or None) for one check.
        `then`: the frame every capture after the first one returns, so a
        switch can be confirmed (the default repeats `img`: never confirmed).
        `reset`: keep the previous check's state (dedupe, remember) as a real
        sequence of checks would."""
        if reset:
            floors.reset_after_prestige()
        floors._world1_done = True          # no floor panel read
        floors._applied = applied
        floors._last_exp_count = last_exp
        floors._last_early.clear()
        floors._last_early.update(last_early or {})
        floors._last_destruct.clear()
        floors._last_destruct.update(last_destruct or {})
        floors._panel_read_ts = time.time() - panel_age if panel_age else 0.0
        floors._delve_live = delve
        taps = []
        logs = [] if logs is None else logs
        rec = None
        with ExitStack() as st, tempfile.TemporaryDirectory() as tmp:
            p = st.enter_context
            p(mock.patch("features.detect_floor.known_floor", return_value=exact))
            p(mock.patch.object(floors, "current_floor", return_value=exact if exact else guess))
            p(mock.patch.object(floors, "_bomb_count", side_effect=lambda _img, name: (counts or {}).get(name)))
            p(mock.patch("features.drone_pause.fix_toggles"))
            p(mock.patch("features.drone_pause.set_mode"))
            p(mock.patch("features.drone_suits.settle",
                        return_value={"status": "shadow", "want": None, "hold_s": 0.0,
                                      "fails": 0, "why": ""}))
            p(mock.patch("features.drone_pause._last_mode", None))
            p(mock.patch("features.catcher.rainbow_lasting", return_value=0.0))
            p(mock.patch("features.catcher.rainbow_burst", return_value=(False, None)))
            p(mock.patch("features.floor_auto._blocked", return_value=""))
            p(mock.patch("features.targets.saving", return_value=""))
            p(mock.patch("features.metrics.record"))
            # These tests are not about the Exp Bomb gate: no Exp Gain reading
            # now holds the pets gate, so release it (the gate has its own tests).
            p(mock.patch("features.econ.released", return_value=True))
            p(mock.patch.object(arbiter, "_journal_path", return_value=os.path.join(tmp, "d.jsonl")))
            for name, value in (("current_floor", exact), ("current_floor_stale", not exact),
                                ("star_floor_active", star), ("target_floor", target_floor),
                                ("target_hold", ""),
                                ("floor_hold_until", time.time() + 120 if held else 0.0),
                                ("smart_craft_trip", False), ("automation_paused", False),
                                ("workflows", {k: {"enabled": v} for k, v in (wf or {}).items()})):
                p(mock.patch.object(state, name, value, create=True))
            from features.policy import strategy as policy
            policy._invalidate_store()      # the activities come from state.workflows
            frames = [img] if then is None else [img, then]

            def screen():
                return frames.pop(0) if len(frames) > 1 else frames[0]

            result = floors.manage_autofire(screen, lambda x, y: taps.append((x, y)), lambda _s: None,
                                            logs.append, resource_min=resource_min)
            rec = arbiter.shadow_check(None, {"resource_min": resource_min}, result, logs.append)
        return taps, result, logs, rec

    def tearDown(self):
        """Every `_Check` test leaves the module's memory as it found it: a
        check writes `last_trace`, `last_decision` and the remembered counts,
        and a later module (test_autoplay reads the remembered bomb) would
        otherwise see them. Shared so a new class cannot forget it."""
        from features.policy import strategy as policy
        policy._invalidate_store()
        floors.reset_after_prestige()
        floors.last_trace.clear()
        floors.last_decision = None
        floors._last_early.clear()
        floors._last_destruct.clear()
        floors._last_exp_count = None
        floors._last_vein = None
        floors._vein_stars = False        # the Veinmorpher-excess latch (a real read latches it)
        floors._panel_read_ts = 0.0
        arbiter._latest = None
        arbiter._last_diffs.clear()


class CutoverTest(_Check, unittest.TestCase):

    def test_the_suit_facts_carry_the_slot_read(self):
        """Audit B5 (plan 11.2): the actuated suit facts and the shadow's
        fact builder share one definition of Plenty in use. Since PR 1 of
        docs/COMBO_ROWS_PLAN.md that is the slot read alone (the farm pulse
        is gone), so a Plenty slot shows in the suit facts."""
        from features.policy import facts as policy_facts
        seen = []
        real = policy_facts.live

        def record(**kw):
            found = real(**kw)
            seen.append(found)
            return found
        with mock.patch.object(floors.s, "BOMB_FARM_PULSE", False, create=True), \
                mock.patch.object(state, "target_veins", "", create=True), \
                mock.patch("features.policy.facts.live", side_effect=record):
            self.check(frame("autofire_on_plenty"), exact=40, applied="plenty",
                       counts={"exp": 1200, "plenty": 600, "transmuter": 200},
                       last_early={"plenty": 600, "transmuter": 200},
                       target_floor=40)
        self.assertEqual(len(seen), 2, seen)             # Chain/drone and suit facts
        self.assertTrue(all(f.plenty_firing for f in seen), seen)

    def test_the_table_actuates_the_bomb(self):
        """Floor 40 and Exp in stock: the table says Exp, the tap is Exp."""
        taps, result, logs, rec = self.check(frame("autofire_on_plenty"), exact=40, applied="plenty",
                                             counts={"exp": 1200, "plenty": 0, "transmuter": 0},
                                             last_early={"plenty": 0, "transmuter": 0})
        self.assertEqual(floors.last_decision[0].bomb, "exp")          # the request
        self.assertIn(floors.AF_BOMBS["exp"], taps)
        # The frame keeps showing Plenty (auto-fire on): the switch cannot be
        # confirmed, so the trace records the slot, not the request
        # (review follow-up 2, F1) and the arbiter reports the difference.
        self.assertEqual(floors.last_trace.get("autofire"), "plenty")
        self.assertIn(result, ("switched to exp", "switch not confirmed", "Auto button not found"))
        # Audit 2026-12-13 (B6): the Chain reverse shadow is gone, so the bomb
        # is the only difference the journal carries (the Chain table's own
        # answer is recorded as `chain_table`).
        self.assertEqual(rec["differs"], ["autofire actuated=plenty decision=exp"])
        self.assertTrue(any(m.startswith("[DECIDE] ") and "| climb floor 40 | exp" in m for m in logs), logs)

    def test_the_decision_is_journaled_next_to_the_legacy_answer(self):
        """The journal records the bomb the table actuated and, beside it, what
        the legacy chain would have done (the reverse shadow)."""
        _taps, _result, _logs, rec = self.check(frame("autofire_on_plenty"), exact=40, applied="plenty",
                                                counts={"exp": 1200, "plenty": 0, "transmuter": 0},
                                                last_early={"plenty": 0, "transmuter": 0},
                                                then=frame("autofire_on_exp_spark"))
        self.assertEqual(rec["mode"], "cutover")
        self.assertEqual(rec["decision"]["bomb"], "exp")
        self.assertEqual(rec["decision"]["activity"], "climb")
        self.assertTrue("legacy_bomb" in rec, rec)
        self.assertIn("legacy_because", rec)
        self.assertEqual(rec["legacy_bomb"], floors.last_trace["legacy_bomb"])
        expected = ([f"autofire table=exp legacy={rec['legacy_bomb']}"]
                    if rec["legacy_bomb"] != "exp" else [])
        self.assertEqual(rec["differs"], expected)

    def test_one_decide_line_per_changed_decision(self):
        """The design section 8 line, once: a repeated decision adds nothing."""
        logs = []
        self.check(frame("autofire_on_plenty"), exact=40, applied="plenty",
                   counts={"exp": 1200, "plenty": 0, "transmuter": 0},
                   last_early={"plenty": 0, "transmuter": 0}, logs=logs)
        lines = [m for m in logs if m.startswith("[DECIDE] ")]
        self.assertEqual(len(lines), 1, logs)
        self.assertEqual(lines[0], "[DECIDE] deep | climb floor 40 | exp "
                                   "(value order: exp available -> exp)")
        self.check(frame("autofire_on_plenty"), exact=40, applied="exp",
                   counts={"exp": 1200, "plenty": 0, "transmuter": 0},
                   last_early={"plenty": 0, "transmuter": 0}, logs=logs, reset=False)
        self.assertEqual(floors.last_decision[0].bomb, "exp")
        self.assertEqual([m for m in logs if m.startswith("[DECIDE] ")], lines)   # nothing added

    def test_a_table_error_keeps_the_slot(self):
        """A raised table keeps the applied bomb and logs one line."""
        logs = []
        with mock.patch.object(arbiter, "decide", side_effect=RuntimeError("boom")):
            taps, result, logs, _rec = self.check(frame("autofire_on_plenty"), exact=40, applied="plenty",
                                                  counts={"exp": 1200, "plenty": 600, "transmuter": 200},
                                             last_early={"plenty": 600, "transmuter": 200}, logs=logs)
        self.assertEqual((taps, result), ([], "no bomb decision (slot kept)"))
        self.assertIsNone(floors.last_decision)
        self.assertTrue(any(m.startswith("[DECIDE] no bomb decision") for m in logs), logs)

    def test_a_table_error_keeps_the_chain_run_floor_and_pause_off(self):
        """Owner review of the cleanup (2026-12-13, P2): the fallback the
        deleted `chain_floor()`/`drones_wanted()` reverse shadows fed stays, so
        a raised Chain table does not freeze the Chain or the pause mode. The
        Chain reads the strategy's `chain.run_floor` (not the retired
        `CHAIN_RUN_FLOOR`), `chain.always_running` wins first (exact or guessed
        floor), and the pause mode is forced off on a read floor, left alone on
        a guess. All 16 rows of base 71ded8d: run_floor {0, 55} x
        always_running x floor {40, 70} x exact/guessed."""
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
                        run_at = run_floor or floors.destruct_floor()
                        self.assertEqual(floors._chain_run_floor(), run_at)
                        for floor in (40, 70):
                            for exact in (True, False):
                                where = f"run_floor={run_floor} always={always} floor={floor} exact={exact}"
                                self.check(frame("autofire_on_plenty"),
                                           exact=floor if exact else None,
                                           guess=None if exact else floor,
                                           applied="plenty",
                                           counts={"exp": 1200, "plenty": 600, "transmuter": 200},
                                           last_early={"plenty": 600, "transmuter": 200})
                                self.assertIn("table error", floors.last_trace.get("table_error", ""), where)
                                want = "running" if (always or (exact and floor >= run_at)) else (
                                    "paused" if exact else None)
                                self.assertEqual(floors.last_trace.get("chain"), want, where)
                                # Grainbow hunting is gone, so the pause mode is
                                # "off" whatever the floor read says (base row).
                                self.assertEqual(floors.last_trace.get("drone_table"), "off", where)

    def test_the_setting_is_gone(self):
        from config import registry, validation
        self.assertFalse(hasattr(s, "ARBITER_AUTOFIRE"))
        self.assertEqual([r for r in registry.SETTINGS if r.key == "ARBITER_AUTOFIRE"], [])
        self.assertNotIn("arbiter", validation.SETTINGS)
        self.assertNotIn("arbiter", registry.schema())

    def test_a_check_without_a_decision_leaves_no_stale_timestamp(self):
        """Review follow-up 1 (M3): the timestamp gates the transmute hold's
        hand, so a stale one would keep the worker firing on a dead decision."""
        floors.last_decision = ("stale", {})
        floors.last_decision_ts = 1234.0
        self.assertEqual(floors.manage_autofire(lambda: None, lambda *a: None, lambda *_a: None,
                                                lambda *a: None), "no screenshot")
        self.assertIsNone(floors.last_decision)
        self.assertEqual(floors.last_decision_ts, 0.0)

    def hidden_mine_check(self, **kw):
        floors.last_decision = ("previous", {})
        floors.last_decision_ts = 1234.0
        frame_ = np.zeros((1600, 900, 3), np.uint8)
        return floors.manage_autofire(lambda: frame_, lambda *a: None, lambda *_a: None,
                                      lambda *a: None, **kw)

    def test_a_check_with_the_mine_hidden_keeps_the_decision_and_its_age(self):
        """Owner 2026-12-29: a menu over the mine cleared the decision, so the
        transmute pulse stayed off until the next check (~30 s). It stays,
        with its own timestamp, and is not reported as this check's."""
        self.assertEqual(self.hidden_mine_check(), "skip (mine HUD not visible)")
        self.assertEqual((floors.last_decision, floors.last_decision_ts), (("previous", {}), 1234.0))
        self.assertIsNone(floors.check_decision())
        # the next check that fails for another reason still clears it
        floors.manage_autofire(lambda: None, lambda *a: None, lambda *_a: None, lambda *a: None)
        self.assertEqual((floors.last_decision, floors.last_decision_ts), (None, 0.0))

    def test_an_error_while_closing_floor_select_clears_the_decision(self):
        with mock.patch.object(floors, "close_floor_select", side_effect=RuntimeError("tap failed")):
            with self.assertRaises(RuntimeError):
                self.hidden_mine_check()
        self.assertEqual((floors.last_decision, floors.last_decision_ts), (None, 0.0))

    def test_closing_a_floor_select_left_open_keeps_the_decision(self):
        with mock.patch.object(floors, "close_floor_select", return_value=True):
            self.assertEqual(self.hidden_mine_check(), "closed Floor Select left open")
        self.assertEqual((floors.last_decision, floors.last_decision_ts), (("previous", {}), 1234.0))

    def test_a_forced_check_with_the_mine_hidden_clears_the_decision(self):
        self.assertEqual(self.hidden_mine_check(force="exp"), "skip (mine HUD not visible)")
        self.assertEqual((floors.last_decision, floors.last_decision_ts), (None, 0.0))

    def test_the_previous_decision_stays_readable_during_a_check(self):
        """2026-12-13 (offset sweep): the check cleared the decision at its
        start, so the inverted hold saw no decision ("names no auto-fire
        slot") for the ~2 s of every check. The previous one now stays
        until this check's own replaces it or the check ends without one."""
        floors.last_decision = ("previous", {})
        floors.last_decision_ts = 1234.0
        seen = []

        def screen():
            seen.append((floors.last_decision, floors.last_decision_ts))
            return None
        self.assertEqual(floors.manage_autofire(screen, lambda *a: None, lambda *_a: None,
                                                lambda *a: None), "no screenshot")
        self.assertEqual(seen, [(("previous", {}), 1234.0)])     # readable mid-check
        self.assertIsNone(floors.last_decision)                  # cleared at the end: none of its own
        self.assertEqual(floors.last_decision_ts, 0.0)

    def test_settled_records_only_this_checks_decision(self):
        """Review PR #24 (P3): with the previous decision kept during a
        check, `_settled` records the actuated slot only when the decision
        is this check's own."""
        saved = (floors._decision_check, floors._decision_published, floors._applied)
        self.addCleanup(lambda: (setattr(floors, "_decision_check", saved[0]),
                                 setattr(floors, "_decision_published", saved[1]),
                                 setattr(floors, "_applied", saved[2])))
        floors.last_decision, floors._applied = ("previous", {}), "plenty"
        floors._decision_check, floors._decision_published = 5, 4      # the previous check's decision
        floors.last_trace.clear()
        self.assertEqual(floors._settled("unchanged"), "unchanged")
        self.assertNotIn("autofire", floors.last_trace)
        floors._decision_published = 5                                 # this check's own
        floors._settled("unchanged")
        self.assertEqual(floors.last_trace["autofire"], "plenty")

    def test_the_switch_line_shows_the_bombs_last_read_count(self):
        """Review PR #24 (P3): counts are read only for an "early" pick; a
        transmuter or plenty switch showed "charges None"."""
        with mock.patch.dict(floors._last_early, {"transmuter": 3478, "plenty": 3412}):
            self.assertEqual(floors._switch_why("transmuter", 2, None), "charges {'transmuter': 3478}")
            self.assertEqual(floors._switch_why("plenty", 2, None), "charges {'plenty': 3412}")
            self.assertEqual(floors._switch_why("plenty", 2, {"plenty": 3412, "transmuter": 3478}),
                             "charges {'plenty': 3412, 'transmuter': 3478}")       # an "early" pick

    def test_an_exception_in_the_check_clears_the_decision(self):
        floors.last_decision = ("previous", {})
        floors.last_decision_ts = 1234.0

        def screen():
            raise RuntimeError("capture failed")
        with self.assertRaises(RuntimeError):
            floors.manage_autofire(screen, lambda *a: None, lambda *_a: None, lambda *a: None)
        self.assertIsNone(floors.last_decision)
        self.assertEqual(floors.last_decision_ts, 0.0)

    def test_the_resource_counts_refresh_without_a_resource_min(self):
        """Review follow-up 2 (F2): "early" compares the two stocks, and the
        table picks it with resource_min None too, so the counts must be read
        whenever resource bombs are enabled."""
        floors._last_early.clear()
        self.check(frame("autofire_on_plenty"), exact=40, applied="plenty",
                   counts={"exp": 1200, "plenty": 600, "transmuter": 200})
        self.assertEqual(floors._last_early.get("plenty"), 600)
        self.assertEqual(floors._last_early.get("transmuter"), 200)

    def test_an_early_pick_with_unreadable_counts_keeps_the_slot(self):
        """Review follow-up 1 (M4): "early" stands for the larger resource
        stock; with both counts unreadable the tie would have put Plenty on."""
        with mock.patch.object(floors, "_decide_bomb", return_value="early"), \
                mock.patch.object(floors, "slot_bomb", return_value=None):   # the slot is unsure
            taps, result, _logs, _rec = self.check(frame("autofire_on_plenty"), exact=40,
                                                   applied="off", counts=None)
        self.assertEqual(result, "resource bomb counts unknown (slot kept)")
        self.assertEqual(taps, [])

    def test_the_off_line_reads_the_journals_reason(self):
        """Review follow-up 1 (m6): the off log read `last_decision`, which the
        check clears at its start; the table's reason lives in `last_trace`."""
        floors.last_trace.update(decision_because="nothing applies: off")
        self.assertEqual(floors.off_reason(40, False, True, ""), "nothing applies: off")
        floors.last_trace.clear()
        floors.last_decision = (mock.Mock(bomb_because="stale"), {})
        self.assertEqual(floors.off_reason(40, True, True, ""), "parked on floor 40")
        self.assertEqual(floors.off_reason(40, False, True, "saving"), "saving")

    def test_the_legacy_chain_is_a_reverse_shadow(self):
        """It decides next to the table and is journaled; nothing actuates it
        (except the open 3b C1 contract-hold case below)."""
        from features.policy import legacy_autofire
        self.assertTrue(callable(legacy_autofire.decide))
        # one home for the rules: the deleted helpers stay deleted
        for name in ("wanted_bomb", "star_park_bomb", "early_swap", "econ_override",
                     "transmute_force_here"):
            self.assertFalse(hasattr(floors, name), name)
        _taps, _result, _logs, rec = self.check(frame("autofire_on_plenty"), exact=40, applied="plenty",
                                                counts={"exp": 1200, "plenty": 600, "transmuter": 200},
                                                last_early={"plenty": 600, "transmuter": 200})
        self.assertIsNotNone(rec["legacy_bomb"])
        self.assertIn(rec["legacy_bomb"], ("exp", "plenty", "transmuter", "off", "pulse"))

    def test_the_contract_floor_switches_to_the_resource_bomb_in_excess(self):
        """Owner 2026-12-12, 3b group C1 (docs/ARCH_PHASE3B_DIFFERENCES.md
        section 7): during a contract hold the table switches to the most
        valuable resource bomb in excess - the legacy deep pick - instead of
        keeping the applied Plenty."""
        taps, _result, logs, rec = self.check(
            frame("autofire_on_plenty"), exact=59, applied="plenty",
            counts={"exp": 600, "plenty": 618, "transmuter": 2789},
            last_early={"plenty": 618, "transmuter": 2789}, resource_min=1050, held=True, delve=True,
            wf={"contracts_delve": True})
        self.assertEqual(floors.last_decision[0].bomb, "transmuter")
        self.assertEqual(floors.last_trace.get("legacy_bomb"), "transmuter")   # the shadow agrees
        self.assertTrue(any("in excess" in line for line in logs), logs)
        self.assertIn(floors.AF_BOMBS["transmuter"], taps)
        self.assertNotIn("c1_table", floors.last_trace)
        # No Transmuter slot fixture: the screen keeps showing Plenty, so the
        # switch is not confirmed and the trace says so (review follow-up 2,
        # F1); the arbiter reports it.
        self.assertEqual(floors.last_trace.get("autofire"), "plenty")
        self.assertIn("autofire actuated=plenty decision=transmuter", rec["differs"])


class GrainbowGoneCutoverTest(_Check, unittest.TestCase):
    """PR 1 of docs/COMBO_ROWS_PLAN.md: the farm pulse (which returned before
    the bomb table) and Grainbow hunting are gone, so every check that reads
    the bomb panel now publishes the table's decision."""

    def test_a_target_floor_check_publishes_a_decision(self):
        _taps, result, logs, _rec = self.check(
            frame("autofire_on_plenty"), exact=44, applied="plenty", target_floor=44,
            counts={"exp": 600, "plenty": 900, "transmuter": 600},
            last_early={"plenty": 900, "transmuter": 600})
        self.assertIsNotNone(floors.last_decision, result)
        self.assertNotEqual(floors.last_trace.get("autofire"), "pulse")
        self.assertIn(floors.last_decision[0].bomb, ("plenty", "transmuter", "exp", "off", "early"))
        self.assertFalse(any("farm pulse" in line for line in logs), logs)

    def test_a_deep_check_carries_the_transmuter_hand(self):
        """The plan's trap: the pulse ran only while `hunting` is False, and
        the fact had to read False, never None. The hunting fact is gone; the
        hand the hold worker follows still comes from this check."""
        with mock.patch.object(floors.s, "TRANSMUTE_HOLD", "transmute+pulse", create=True), \
                mock.patch.object(floors.s, "TRANSMUTE_HOLD_BANDS", "1:pulse", create=True):
            _taps, _result, _logs, _rec = self.check(
                frame("autofire_on_plenty"), exact=40, applied="plenty",
                counts={"exp": 600, "plenty": 900, "transmuter": 600},
                last_early={"plenty": 900, "transmuter": 600})
        decision = floors.last_decision[0]
        self.assertEqual(decision.bomb, "plenty")
        self.assertEqual(decision.hand, {"bomb": "transmuter", "style": "hold"})


class DeepResourceBombsCutoverTest(_Check, unittest.TestCase):
    """Live `5bd9c50` mirrored on both sides: `manage_autofire` actuates the
    table and journals the legacy chain's answer, and the two must agree for
    each DEEP_RESOURCE_BOMBS value - below and above EXP_MIN_FLOOR, in the Exp
    limit's fallback, and with an excess Veinmorpher against Plenty."""

    def both(self, choice, *, exp_min_floor=0, exp_buff=False, vein=None, **kw):
        """(the table's resolved bomb, the shadow's resolved bomb) for one
        real check with this setting. "early" is a category: both sides are
        resolved by the shadow's own `actuated` rule, as the journal does."""
        from features.policy import legacy_autofire
        pads = [mock.patch.object(floors.s, "DEEP_RESOURCE_BOMBS", choice, create=True),
                mock.patch.object(floors.s, "EXP_MIN_FLOOR", exp_min_floor, create=True)]
        if exp_buff:
            pads.append(mock.patch.object(floors, "exp_buff_active", return_value=True))
        if vein is not None:
            pads.append(mock.patch.object(floors, "vein_count", return_value=vein))
        for pad in pads:
            pad.start()
        try:
            self.check(frame("autofire_on_plenty"), **kw)
        finally:
            for pad in reversed(pads):
                pad.stop()
        early = kw.get("last_early") or {}
        applied = kw.get("applied")
        table = legacy_autofire.actuated(legacy_autofire.Obs(early=early, applied=applied),
                                         floors.last_decision[0].bomb)
        return table, floors.last_trace.get("legacy_bomb")

    def test_below_the_exp_min_floor_the_two_agree(self):
        counts = {"exp": 2900, "plenty": 800, "transmuter": 2900, "veinmorph": 0}
        for choice, want in (("transmuter+plenty", "transmuter"),
                             ("plenty+transmuter", "transmuter"),
                             ("plenty", "plenty")):
            table, shadow = self.both(choice, exp_min_floor=60, exact=59, applied="off",
                                      counts=counts, last_early={"plenty": 800, "transmuter": 2900})
            self.assertEqual((table, shadow), (want, want), choice)

    def test_above_the_exp_min_floor_the_two_agree(self):
        """With Exp in the order it ranks after the resource bombs: the
        Transmuter in excess wins over it, and under `plenty` the available
        Plenty wins over an Exp in excess (owner 2026-12-20: no excess rank
        for Exp)."""
        counts = {"exp": 2900, "plenty": 800, "transmuter": 2900, "veinmorph": 0}
        for choice, want in (("transmuter+plenty", "transmuter"),
                             ("plenty+transmuter", "transmuter"),
                             ("plenty", "plenty")):
            table, shadow = self.both(choice, exp_min_floor=30, exact=59, applied="off",
                                      counts=counts, last_early={"plenty": 800, "transmuter": 2900})
            self.assertEqual((table, shadow), (want, want), choice)

    def test_the_exp_limit_fallback_agrees(self):
        """The 3x buff row picks Exp below the limit; the substitute is Plenty
        under `plenty` and the larger stock otherwise."""
        counts = {"exp": 2900, "plenty": 800, "transmuter": 2900, "veinmorph": 0}
        for choice, want in (("plenty", "plenty"), ("transmuter+plenty", "transmuter"),
                             ("plenty+transmuter", "transmuter")):
            table, shadow = self.both(choice, exp_min_floor=60, exp_buff=True, exact=59,
                                      applied="off", counts=counts,
                                      last_early={"plenty": 800, "transmuter": 2900})
            self.assertEqual((table, shadow), (want, want), choice)

    def test_an_excess_veinmorpher_against_plenty_agrees(self):
        counts = {"exp": 0, "plenty": 2900, "transmuter": 2900, "veinmorph": 0}
        for choice in ("transmuter+plenty", "plenty+transmuter", "plenty"):
            table, shadow = self.both(choice, exact=40, applied="plenty", counts=counts,
                                      vein=2100,
                                      last_early={"plenty": 2900, "transmuter": 2900})
            self.assertEqual((table, shadow), ("veinmorph", "veinmorph"), choice)

    def test_plenty_only_never_actuates_the_transmuter(self):
        """The owner's live setting (`DEEP_RESOURCE_BOMBS plenty`): the
        Transmuter in excess does not take the slot, and the shadow agrees."""
        counts = {"exp": 0, "plenty": 300, "transmuter": 2900, "veinmorph": 0}
        table, shadow = self.both("plenty", exact=40, applied="plenty", counts=counts,
                                  last_early={"plenty": 300, "transmuter": 2900})
        self.assertEqual((table, shadow), ("plenty", "plenty"))
        table, shadow = self.both("transmuter+plenty", exact=40, applied="plenty", counts=counts,
                                  last_early={"plenty": 300, "transmuter": 2900})
        self.assertEqual((table, shadow), ("transmuter", "transmuter"))


class ReadyTest(unittest.TestCase):
    """tools/arbiter_journal.py --ready: the exit-criteria checklist."""

    @staticmethod
    def rec(i, differs=(), because=(), intents=(), floor=40, max_floor=None, target_floor=None,
            stage="exp_autofire", legacy_bomb="exp", bomb="exp"):
        return {"ts": 1000.0 + i, "time": f"2026-12-05 01:{i // 60:02d}:{i % 60:02d}", "stage": stage,
                "differs": list(differs), "legacy_bomb": legacy_bomb,
                "decision": {"because": list(because), "bomb": bomb},
                "intents": [{"owner": o} for o in intents],
                "beliefs": {"floor": {"value": floor}, "max_floor": {"value": max_floor},
                            "target_floor": {"value": target_floor}}}

    def test_checklist(self):
        from tools import arbiter_journal as aj
        recs = [self.rec(i) for i in range(10)]
        recs[1] = self.rec(1, intents=["contract"])
        recs[2] = self.rec(2, intents=["grainbow"])
        recs[3] = self.rec(3, differs=["autofire legacy=infinity arbiter=mega"],
                           because=["hysteresis seeded from the slot: mega is firing (memory: empty)"])
        recs[4] = self.rec(4, differs=["autofire legacy=exp arbiter=early"])          # unexplained
        recs[5] = self.rec(5, differs=["star move legacy='moved to floor 36' arbiter=blocked (contract)"],
                           stage="star_floor")
        out = aj.readiness(recs, (), min_checks=5, max_unexplained=0.5)
        items = {label: ok for ok, label, _ in out["items"]}
        self.assertEqual(items, {"checks": True, "reverse shadow": True, "prestige": False,
                                 "contract jump": True, "target farming": False,
                                 "unexplained auto-fire differences": True})
        self.assertNotIn("Grainbow", aj.EVENTS)      # PR 1 of docs/COMBO_ROWS_PLAN.md
        self.assertEqual(aj.journal_events(recs)["contract jump"], 1)   # rec 2's old intent still reads
        self.assertFalse(out["ready"])
        self.assertEqual(len(out["unexplained"]), 1)
        self.assertEqual(sum(out["explained"].values()), 1)
        self.assertEqual(out["other"], {"star move": 1})
        # the missing events from the bot log inside the journal's window
        with tempfile.TemporaryDirectory() as tmp:
            log = os.path.join(tmp, "bot.log")
            with open(log, "w", encoding="utf-8") as fh:
                fh.write("[2026-12-05 00:59:59] [WF] mark_prestige: new run started\n"       # before the window
                         "[2026-12-05 01:00:05] [WF] target_upgrade: farming floor 29 for ['Meteorite']\n")
            out = aj.readiness(recs, [log], min_checks=5, max_unexplained=0.5)
            self.assertFalse(out["ready"])
            recs.append(self.rec(11, floor=1))                                    # prestige: back on floor 1
            out = aj.readiness(recs, [log], min_checks=5, max_unexplained=0.5)
            self.assertTrue(out["ready"], out["items"])
            self.assertFalse(aj.readiness(recs, [log], min_checks=50)["ready"])
            self.assertFalse(aj.readiness(recs, [log], min_checks=5, max_unexplained=0.01)["ready"])
            path = os.path.join(tmp, "d.jsonl")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("\n".join(__import__("json").dumps(r) for r in recs) + "\n")
            with mock.patch("sys.stdout"):
                self.assertEqual(aj.main([path, "--ready", "--log", log, "--min-checks", "5",
                                          "--max-unexplained", "0.5"]), 0)
                self.assertEqual(aj.main([path, "--ready", "--log", log]), 1)

    def test_old_journal_explained_from_beliefs(self):
        from tools import arbiter_journal as aj
        rec = self.rec(0, differs=["autofire legacy=infinity arbiter=mega"])
        rec["beliefs"]["applied"] = {"value": "mega", "source": "auto-fire slot (screen)", "exact": True}
        rec["beliefs"]["applied_memory"] = {"value": None}
        self.assertEqual(aj.explain(rec, rec["differs"][0]), aj.EXPLANATIONS[0][1])
        rec["beliefs"]["applied_memory"] = {"value": "mega"}
        self.assertIsNone(aj.explain(rec, rec["differs"][0]))
        rec["beliefs"]["bombs.exp"] = {"value": 1200, "exact": False}
        self.assertEqual(aj.explain(rec, rec["differs"][0]), aj.EXPLANATIONS[1][1])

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

    def test_slot_first_legacy_no_longer_excuses_slot_and_guess_classes(self):
        """After fix/legacy-guess-slot legacy reads the slot first: a slot vs
        memory or guessed-floor difference is unexplained again (a bug);
        stale counts still explain one."""
        from tools import arbiter_journal as aj
        for because in (["hysteresis seeded from the slot: mega is firing (memory: empty)"],
                        ["owner rule: mega on a guessed floor refused, keep founders"]):
            rec = self.rec(0, differs=["autofire legacy=infinity arbiter=mega"], because=because)
            rec["beliefs"]["applied"] = {"value": "mega", "source": "auto-fire slot (screen)", "exact": True}
            rec["beliefs"]["applied_memory"] = {"value": None}
            self.assertIsNotNone(aj.explain(rec, rec["differs"][0]))
            rec["legacy"] = {"slot_first": True}
            self.assertIsNone(aj.explain(rec, rec["differs"][0]), because)
        rec["decision"]["because"] = ["bomb counts exp too old: unknown"]
        self.assertEqual(aj.explain(rec, rec["differs"][0]), aj.EXPLANATIONS[1][1])

    def test_contract_hold_explains_only_the_expected_pair_with_the_facts(self):
        """F6: the hold reason must not excuse an unrelated mismatch."""
        from tools import arbiter_journal as aj
        because = ["contract floor hold with Deep Delve: the resource bomb keeps the slot "
                   "(early plenty)"]
        rec = self.rec(0, differs=["autofire legacy=exp arbiter=plenty"], because=because)
        self.assertIsNone(aj.explain(rec, rec["differs"][0]))        # no hold fact
        rec["beliefs"]["delve_live"] = {"value": True}
        self.assertEqual(aj.explain(rec, rec["differs"][0]), aj.EXPLANATIONS[6][1])
        self.assertIsNone(aj.explain(rec, "autofire legacy=exp arbiter=off"))
        self.assertIsNone(aj.explain(rec, "drone state shows mega"))
        del rec["beliefs"]["delve_live"]
        rec["beliefs"]["floor_hold_until"] = {"value": 2000.0}      # ts is 1000
        self.assertEqual(aj.explain(rec, rec["differs"][0]), aj.EXPLANATIONS[6][1])
        rec["beliefs"]["floor_hold_until"] = {"value": 500.0}       # hold expired
        self.assertIsNone(aj.explain(rec, rec["differs"][0]))





class ExpMinFloorGuessTest(_Check, unittest.TestCase):
    """Owner 2026-12-12 (EXP_MIN_FLOOR 60): a guessed floor counts too (live
    `2988c5c`; 68ce27a passed the cleared floor, so a guess never blocked).
    The table's guard 7 reads `facts.floor`, which is the exact floor else the
    guess, so both live and the table block here."""

    def check_guess(self, guess):
        with mock.patch.object(floors, "exp_buff_active", return_value=True), \
                mock.patch.object(floors.s, "EXP_MIN_FLOOR", 60, create=True):
            return self.check(frame("autofire_on_exp_spark"), guess=guess, applied="exp",
                              counts={"exp": 2500, "plenty": 2900, "transmuter": 2000})

    def test_guessed_30_replaces_exp(self):
        taps, result, logs, _rec = self.check_guess(30)
        self.assertEqual(floors.last_decision[0].bomb, "early")
        self.assertIn("guard 7 (Exp floor): no Exp Bomb below floor 60 (floor 30)",
                      floors.last_decision[0].bomb_because)
        self.assertTrue(taps, (result, logs))

    def test_guessed_64_keeps_exp(self):
        taps, result, _logs, _rec = self.check_guess(64)
        self.assertEqual(floors.last_decision[0].bomb, "exp")
        self.assertEqual((taps, result), ([], "unchanged"))

    def test_exp_buff_below_the_floor_leaves_the_choice(self):
        """2026-12-12 23:36 live: the 3x Experience buff's Exp, blocked below
        EXP_MIN_FLOOR, fell back to "off" on star floor 46 for 11 min, so live
        skips the buff row there. The table and the reverse shadow do too."""
        with mock.patch.object(floors.s, "EXP_MIN_FLOOR", 1000, create=True), \
                mock.patch.object(floors, "_parked_floor", 46), \
                mock.patch.object(floors, "exp_buff_autofire", return_value=True), \
                mock.patch.object(floors, "exp_buff_active", return_value=True):
            self.check(frame("autofire_on_exp_spark"), exact=46, applied="plenty", star=True,
                       last_exp=3200, last_early={"plenty": 3200, "transmuter": 3200},
                       counts={"exp": 3200, "plenty": 3200, "transmuter": 3200})
        # live's `last_trace["autofire"]` is the open slot in 3c, so the check
        # reads the decision: the table kept the value row (not Exp, not off)
        # and the reverse shadow agrees with it
        self.assertNotIn(floors.last_decision[0].bomb, ("exp", "off"))
        self.assertEqual(floors.last_trace["legacy_bomb"], floors.last_decision[0].bomb)

    def test_blocked_helper(self):
        with mock.patch.object(floors.s, "EXP_MIN_FLOOR", 60, create=True):
            self.assertTrue(floors.exp_floor_blocked(46))
            self.assertFalse(floors.exp_floor_blocked(60))
            self.assertFalse(floors.exp_floor_blocked(None))
        with mock.patch.object(floors.s, "EXP_MIN_FLOOR", 0, create=True):
            self.assertFalse(floors.exp_floor_blocked(2))


if __name__ == "__main__":
    unittest.main()
