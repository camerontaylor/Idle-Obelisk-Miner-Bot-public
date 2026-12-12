"""Prestige hold (owner 2026-12-11, features/prestige_hold.py): a due prestige
waits while the 3x Experience buff or a star buff shows, or while the XP bar is
past PRESTIGE_HOLD_XP_FRACTION of the level, up to PRESTIGE_HOLD_MAX_MIN per run."""
import unittest
from pathlib import Path
from unittest import mock

import cv2

import config.app_state as state
import config.settings as s
from features import floors, prestige_hold as ph, run_tracker, workflows

HUD = Path(__file__).resolve().parent / "data" / "hud"
T0 = 1_000_000.0


def need(level):
    return 250.0 * (1.2 ** level - 1)


def reading(frac, level=165, ts=T0):
    """An HUD reading `frac` of the way through `level` (cumulative XP)."""
    hi = need(level)
    lo = hi / 1.2
    return ts, level, lo + frac * (hi - lo), hi


class XpRuleTest(unittest.TestCase):
    def test_level_fraction_reads_cumulative_xp(self):
        self.assertAlmostEqual(run_tracker.level_fraction(*reading(0.7)[2:]), 0.7, places=3)
        # the coordinator's example "2.55e15/2.90e15": cumulative, so ~28% through the level, not 88%
        self.assertAlmostEqual(run_tracker.level_fraction(2.55e15, 2.90e15), 0.276, places=2)
        self.assertIsNone(run_tracker.level_fraction(1.0e15, 2.90e15))     # misread
        self.assertIsNone(run_tracker.level_fraction(2.0e15, 0))

    def test_above_below_unknown(self):
        self.assertEqual(ph.xp_reason(T0 + 30, reading(0.8), threshold=0.5), "XP bar 80% to level 166")
        self.assertEqual(ph.xp_reason(T0 + 30, reading(0.4), threshold=0.5), "")
        self.assertEqual(ph.xp_reason(T0 + 30, None, threshold=0.5), "")
        self.assertEqual(ph.xp_reason(T0 + ph.XP_FRESH_S + 1, reading(0.8), threshold=0.5), "")   # stale
        self.assertEqual(ph.xp_reason(T0 + 30, reading(0.8), threshold=0.0), "")                  # off
        # a fresher HUD level says the level-up already landed
        self.assertEqual(ph.xp_reason(T0 + 30, reading(0.8), level=166, level_ts=T0 + 20, threshold=0.5), "")
        self.assertNotEqual(ph.xp_reason(T0 + 30, reading(0.8), level=165, level_ts=T0 + 20, threshold=0.5), "")


class HoldTest(unittest.TestCase):
    def setUp(self):
        ph.reset()
        self.buffs, self.xp, self.run = [], "", 5000.0
        self.logs = []
        self.patches = [
            mock.patch.object(s, "PRESTIGE_HOLD_MAX_MIN", 8, create=True),
            mock.patch.object(ph, "buff_reasons",
                              side_effect=lambda now, screen=None, capture=True:
                              (list(self.buffs), "test")),
            mock.patch.object(ph, "xp_reason", side_effect=lambda now, **k: self.xp),
            mock.patch.object(run_tracker, "run_start_ts", side_effect=lambda: self.run),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def check(self, t, hard=False):
        return ph.check(now=T0 + t, hard=hard, log=self.logs.append)[0]

    def test_holds_while_a_buff_shows_and_logs_once(self):
        self.buffs = ["3x Experience buff"]
        self.assertTrue(self.check(0))
        self.assertTrue(self.check(60))
        self.assertEqual(len(self.logs), 1)
        self.assertIn("3x Experience buff", self.logs[0])
        self.buffs = []
        self.assertFalse(self.check(120))
        self.assertIn("hold over after 2.0 min", self.logs[-1])

    def test_star_buff_and_xp_hold_too(self):
        self.buffs = ["star buff"]
        self.assertTrue(self.check(0))
        self.buffs, self.xp = [], "XP bar 70% to level 166"
        self.assertTrue(self.check(60))
        self.assertIn("XP bar 70%", self.logs[-1])       # a new reason is logged
        self.xp = ""
        self.assertFalse(self.check(90))

    def test_cap_per_run_then_prestige_anyway(self):
        self.buffs = ["3x Experience buff"]
        for k in range(9):                               # 0 .. 8 min
            held = self.check(60 * k)
        self.assertFalse(held)                           # 8 min used
        self.assertTrue(any("cap reached" in m for m in self.logs))
        self.assertFalse(self.check(600))
        self.xp = "XP bar 90% to level 166"              # the XP rule shares the cap
        self.assertFalse(self.check(660))

    def test_clock_counts_only_held_time(self):
        self.buffs = ["star buff"]
        self.check(0)
        self.check(120)                                  # 2 min
        ph.not_due(T0 + 150)                             # not due any more: hold ends (+0.5 min)
        self.check(1000)                                 # gap not counted
        self.assertAlmostEqual(ph._hold["held_s"], 150.0)

    def test_new_run_resets_the_clock(self):
        self.buffs = ["3x Experience buff"]
        for k in range(9):
            self.check(60 * k)
        self.assertFalse(self.check(600))                # capped
        self.run = 9000.0                                # prestige / manual prestige: a new run
        self.assertTrue(self.check(700))
        ph.reset()                                       # mark_prestige / reset_features
        self.assertEqual(ph._hold["held_s"], 0.0)

    def test_no_hold_at_the_max_level_or_when_off(self):
        self.buffs = ["3x Experience buff"]
        self.assertFalse(self.check(0, hard=True))
        with mock.patch.object(s, "PRESTIGE_HOLD_MAX_MIN", 0, create=True):
            self.assertFalse(self.check(10))


class BuffSourceTest(unittest.TestCase):
    def setUp(self):
        self.patches = [mock.patch.object(state, "buff_frame_ts", 0.0, create=True),
                        mock.patch.object(state, "exp_buff_seen_ts", 0.0, create=True),
                        mock.patch.object(state, "star_buff_seen_ts", 0.0, create=True)]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def test_fresh_stream_frame_needs_no_capture(self):
        state.buff_frame_ts, state.exp_buff_seen_ts = T0 - 2, T0 - 2
        shot = mock.Mock()
        reasons, source = ph.buff_reasons(T0, screen=shot)
        shot.assert_not_called()
        self.assertEqual((reasons, source), (["3x Experience buff"], "star stream frame"))

    def test_screenshot_when_the_stream_is_stale(self):
        img = cv2.imread(str(HUD / "exp_3x_buff_floor58.png"))
        with mock.patch.object(floors, "on_mine", return_value=True):
            reasons, source = ph.buff_reasons(T0, screen=lambda: img)
        self.assertEqual(source, "screenshot")
        self.assertIn("3x Experience buff", reasons)

    def test_failed_capture_never_uses_an_old_frame(self):
        state.buff_frame_ts, state.exp_buff_seen_ts = T0 - 60, T0 - 60      # old, and the buff was on
        reasons, source = ph.buff_reasons(T0, screen=lambda: None)
        self.assertEqual(reasons, [])
        self.assertIn("capture failed", source)


class PrestigeCheckStepTest(unittest.TestCase):
    """The hold inside the auto_prestige prestige_check step."""

    def test_due_target_is_held_and_max_level_is_not(self):
        step = {"type": "prestige_check", "rule": "xp", "min_run_s": 600}
        snap = {"best_level": 164, "stall_s": 30.0, "run_s": 4000.0}
        calls = []

        def fake_check(hard=False, **_k):
            calls.append(hard)
            return (not hard), "held: 3x Experience buff (0.0/8 min this run)"

        def due(level):
            workflows._last_click_template_missed = False
            with mock.patch.object(run_tracker, "snapshot", return_value=dict(snap, best_level=level)):
                workflows._step_prestige_check(step, {})
            return not workflows._last_click_template_missed

        with mock.patch.object(workflows, "_log_step"), mock.patch.object(workflows, "_note_hit"), \
                mock.patch.object(workflows, "_saved_target_enabled", return_value=""), \
                mock.patch.object(workflows, "_exp_stock", return_value=10), \
                mock.patch.object(workflows.s, "PRESTIGE_TARGET_LEVEL", 162, create=True), \
                mock.patch.object(workflows.s, "PRESTIGE_MAX_LEVEL", 170, create=True), \
                mock.patch.object(ph, "check", side_effect=fake_check), \
                mock.patch.object(ph, "not_due") as nd:
            self.assertFalse(due(164))                   # due (Exp out), held by the buff
            self.assertTrue(due(170))                    # PRESTIGE_MAX_LEVEL: hard, never held
            self.assertEqual(calls, [False, True])
            self.assertFalse(due(150))                   # not due: no hold check
            nd.assert_called()


if __name__ == "__main__":
    unittest.main()
