"""features/auto_resume: a pause ends by itself after AUTO_RESUME_PAUSE_MIN."""
import unittest
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

import config.app_state as state
import config.settings as s
from features import auto_resume


class AutoResumeTests(unittest.TestCase):
    def setUp(self):
        self.saved = (state.automation_paused, getattr(state, "automation_paused_since", 0.0))

    def tearDown(self):
        state.automation_paused, state.automation_paused_since = self.saved
        auto_resume.clear_startup_pause()

    def test_a_saved_startup_pause_holds_auto_resume_until_a_manual_resume(self):
        """A saved workflows_enabled: false pauses at start and stays paused."""
        with patch.object(s, "AUTO_RESUME_PAUSE_MIN", 15, create=True):
            auto_resume.hold_startup_pause()
            state.automation_paused = True
            auto_resume.note_pause(True, now=1000.0)
            self.assertIsNone(auto_resume.due(now=1000.0 + 60 * 60))
            self.assertFalse(auto_resume.pause_command_wants_paused("automation_resume", True))
            self.assertAlmostEqual(auto_resume.due(now=1000.0 + 60 * 60), 60.0)

    def test_startup_pause_setting_wiring(self):
        """bot_app's saved startup pause helper drives the normal pause dispatch."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "config").mkdir()
            path = root / "config/user_settings.json"
            for saved in (False, True):
                path.write_text(json.dumps({"startup_defaults": {"workflows_enabled": saved}}))
                self.assertIs(auto_resume.startup_pause_requested(root), not saved)
        calls = []
        state.automation_paused = False
        auto_resume.note_pause(False)
        def dispatch(cmd):
            calls.append(cmd)
            if cmd == "automation_pause":
                state.automation_paused = True
                auto_resume.note_pause(True, now=1000.0)
        self.assertTrue(auto_resume.apply_startup_pause(True, dispatch))
        self.assertEqual(calls, ["automation_pause"])
        self.assertTrue(state.automation_paused)
        with patch.object(s, "AUTO_RESUME_PAUSE_MIN", 15, create=True):
            self.assertIsNone(auto_resume.due(now=1000.0 + 60 * 60))
        calls.clear()
        auto_resume.clear_startup_pause()
        self.assertFalse(auto_resume.apply_startup_pause(False, dispatch))
        self.assertEqual(calls, [])

    def test_toggle_resume_clears_the_startup_hold(self):
        with patch.object(s, "AUTO_RESUME_PAUSE_MIN", 15, create=True):
            auto_resume.hold_startup_pause()
            state.automation_paused = True
            auto_resume.note_pause(True, now=1000.0)
            self.assertIsNone(auto_resume.due(now=1000.0 + 60 * 60))
            self.assertFalse(auto_resume.pause_command_wants_paused("automation_pause_toggle", True))
            self.assertAlmostEqual(auto_resume.due(now=1000.0 + 60 * 60), 60.0)

    def test_due_after_the_limit_only_while_paused(self):
        with patch.object(s, "AUTO_RESUME_PAUSE_MIN", 15, create=True):
            state.automation_paused = True
            auto_resume.note_pause(True, now=1000.0)
            self.assertIsNone(auto_resume.due(now=1000.0 + 14.9 * 60))
            self.assertAlmostEqual(auto_resume.due(now=1000.0 + 15 * 60), 15.0)
            state.automation_paused = False
            auto_resume.note_pause(False)
            self.assertIsNone(auto_resume.due(now=1000.0 + 60 * 60))

    def test_zero_turns_it_off(self):
        with patch.object(s, "AUTO_RESUME_PAUSE_MIN", 0, create=True):
            state.automation_paused = True
            auto_resume.note_pause(True, now=0.0)
            self.assertIsNone(auto_resume.due(now=10 ** 6))

    def test_an_untracked_pause_starts_the_clock(self):
        with patch.object(s, "AUTO_RESUME_PAUSE_MIN", 15, create=True):
            state.automation_paused = True
            state.automation_paused_since = 0.0
            self.assertIsNone(auto_resume.due(now=5000.0))
            self.assertEqual(state.automation_paused_since, 5000.0)
            self.assertIsNotNone(auto_resume.due(now=5000.0 + 15 * 60))

    def test_registry_default_is_live(self):
        from config import registry
        self.assertEqual(s.AUTO_RESUME_PAUSE_MIN, 15)
        self.assertIn("AUTO_RESUME_PAUSE_MIN", registry.LIVE_KEYS)

class PauseStatusTests(unittest.TestCase):
    """/api/state "pause" (owner 2026-12-12)."""

    def setUp(self):
        self.saved = (state.automation_paused, getattr(state, "automation_paused_since", 0.0))

    def tearDown(self):
        state.automation_paused, state.automation_paused_since = self.saved

    def test_paused_reports_start_and_auto_resume(self):
        state.automation_paused, state.automation_paused_since = True, 1000.0
        with patch.object(s, "AUTO_RESUME_PAUSE_MIN", 15, create=True):
            st = auto_resume.status(now=1300.0)
        self.assertEqual(st, {"paused": True, "since_ts": 1000.0, "paused_s": 300, "auto_resume_min": 15.0,
                              "auto_resume_at_ts": 1900.0, "auto_resume_in_s": 600})

    def test_not_paused_and_auto_resume_off(self):
        state.automation_paused, state.automation_paused_since = False, 0.0
        st = auto_resume.status(now=1300.0)
        self.assertEqual((st["paused"], st["since_ts"], st["auto_resume_at_ts"]), (False, None, None))
        state.automation_paused, state.automation_paused_since = True, 1000.0
        with patch.object(s, "AUTO_RESUME_PAUSE_MIN", 0, create=True):
            st = auto_resume.status(now=1300.0)
        self.assertEqual((st["since_ts"], st["auto_resume_at_ts"], st["auto_resume_in_s"]), (1000.0, None, None))

    def test_status_never_writes(self):
        state.automation_paused, state.automation_paused_since = True, 0.0
        st = auto_resume.status(now=1300.0)
        self.assertIsNone(st["since_ts"])
        self.assertEqual(state.automation_paused_since, 0.0)

    def test_state_dict_carries_it(self):
        from web import state_builder
        state.automation_paused, state.automation_paused_since = True, 1000.0
        d = state_builder.build_state_dict()
        self.assertTrue(d["automation_paused"])
        self.assertEqual(d["pause"]["since_ts"], 1000.0)

    def test_status_has_no_countdown_during_the_startup_hold(self):
        auto_resume.hold_startup_pause()
        state.automation_paused, state.automation_paused_since = True, 1000.0
        with patch.object(s, "AUTO_RESUME_PAUSE_MIN", 15, create=True):
            st = auto_resume.status(now=4600.0)
            self.assertEqual((st["auto_resume_at_ts"], st["auto_resume_in_s"]), (None, None))
            auto_resume.clear_startup_pause()
            st = auto_resume.status(now=4600.0)
        self.assertEqual((st["auto_resume_at_ts"], st["auto_resume_in_s"]), (1900.0, 0))


if __name__ == "__main__":
    unittest.main()
